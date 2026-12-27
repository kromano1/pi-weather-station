"""Secured web dashboard (Flask, served by gunicorn over HTTPS).

Security measures:
- Single admin login; scrypt password hash; constant-time checks.
- Lockout after 5 failed logins per address for 15 minutes.
- Session cookie: __Host- prefix, Secure, HttpOnly, SameSite=Strict, expiry.
- Session invalidated when the password changes.
- CSRF token on every form POST.
- Strict Content-Security-Policy; all scripts/styles are local files.
- Database opened read-only; all SQL parameterised.
- Optional Prometheus /metrics needs a bearer token (compared in constant time).
- Appearance settings are whitelisted before they are saved or rendered.
"""
from __future__ import annotations

import csv
import functools
import hmac
import io
import json
import logging
import os
import secrets
import sqlite3
import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path

from flask import (
    Flask,
    Response,
    abort,
    flash,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

from .. import __version__, db, display_settings, fallback, forecast, location, ui_prefs, updates
from ..auth import AuthStore, LoginLimiter, load_or_create_secret, validate_password
from ..config import WebConfig, read_credential
from ..display_connection import ConnectionStore
from ..exports.common import StatusFile
from ..display import status_file

log = logging.getLogger("weather-web")

CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
       "connect-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'")


METRICS = {
    "temp_c": ("weather_temperature_celsius", "Outdoor air temperature."),
    "humidity": ("weather_humidity_percent", "Relative humidity."),
    "pressure_hpa": ("weather_pressure_station_hpa", "Pressure at the station."),
    "pressure_sl_hpa": ("weather_pressure_sea_level_hpa", "Pressure reduced to sea level."),
    "wind_ms": ("weather_wind_speed_mps", "Average wind speed over the interval."),
    "gust_ms": ("weather_wind_gust_mps", "Highest wind sample in the interval."),
    "wind_dir_deg": ("weather_wind_direction_degrees", "Direction the wind comes from (with a wind vane)."),
    "gas_ohms": ("weather_gas_resistance_ohms", "BME688 gas resistance (higher is cleaner air)."),
    "cpu_temp_c": ("weather_cpu_temperature_celsius", "Raspberry Pi CPU temperature."),
    "throttled": ("weather_throttled_flags", "Raspberry Pi get_throttled flags."),
    "battery_v": ("weather_battery_volts", "Lite node battery voltage."),
    "battery_pct": ("weather_battery_percent", "Lite node battery charge estimate."),
}


def create_app(cfg: WebConfig | None = None, testing: bool = False) -> Flask:
    cfg = cfg or WebConfig.from_env()
    if not logging.getLogger().handlers:  # under gunicorn: log to stderr -> journald
        logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    app = Flask(__name__)
    app.config.update(
        SECRET_KEY=load_or_create_secret(cfg.state_dir),
        SESSION_COOKIE_NAME="__Host-weather",
        SESSION_COOKIE_SECURE=True,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Strict",
        PERMANENT_SESSION_LIFETIME=timedelta(hours=cfg.session_hours),
        MAX_CONTENT_LENGTH=16 * 1024,
        TESTING=testing,
    )
    auth = AuthStore(cfg.state_dir)
    limiter = LoginLimiter()
    prefs = ui_prefs.PrefsStore(cfg.state_dir, cfg.units)
    dstore = display_settings.SettingsStore(cfg.state_dir) if cfg.display_mode != "off" else None
    # The MQTT connection is only editable on a display-only Pi (a Lite station's own
    # display talks to the broker on the same Pi).
    cstore = ConnectionStore(cfg.state_dir) if cfg.display_mode == "only" else None
    pico_ota_store = None
    lite_station = os.environ.get("SENSOR_SOURCE", "local").strip() == "lite" and cfg.display_mode != "only"
    if lite_station:   # with or without a Display page
        from ..pico_ota import SETTINGS as PICO_SETTINGS
        app.jinja_env.globals["pico_settings"] = PICO_SETTINGS
        from ..pico_ota import PicoOTAStore
        firmware_dir = Path(os.environ.get("PICO_FIRMWARE_DIR", "/opt/weather/installer/firmware/pico"))
        pico_ota_store = PicoOTAStore(firmware_dir, cfg.state_dir)
    # On a display-only Pi there's no database: only these pages exist.
    DISPLAY_ONLY_PAGES = {"login", "login_post", "logout", "dashboard", "display_page", "display_save",
                          "display_reset", "display_status_part", "display_connection",
                          "display_connection_reset", "display_pico_ota_upload", "display_pico_ota_confirm",
                          "kiosk", "kiosk_data", "account", "change_password", "settings", "location_page",
                          "location_save", "location_lookup", "location_pick", "updates_page",
                          "updates_status", "updates_log", "updates_check", "updates_install",
                          "healthz", "static"}
    metrics_token = read_credential("metrics_token") if os.environ.get("METRICS_ENABLED") == "1" else ""
    if metrics_token and len(metrics_token) < 16:
        log.error("metrics token is too short; /metrics disabled")
        metrics_token = ""

    # ---- helpers -----------------------------------------------------------
    def csrf_token() -> str:
        if "csrf" not in session:
            session["csrf"] = secrets.token_urlsafe(32)
        return session["csrf"]

    app.jinja_env.globals["csrf_token"] = csrf_token
    app.jinja_env.globals["version"] = __version__
    app.jinja_env.globals["display_mode"] = cfg.display_mode

    # Settings: one item in the menu, with these pages as its tabs.
    SETTINGS_TABS = [("display_page", "Display", "moon")] if dstore is not None else []
    if cfg.display_mode != "only":
        SETTINGS_TABS.append(("customize", "Customize", "sliders"))
        if lite_station:
            SETTINGS_TABS.append(("pico_page", "Pico", "chip"))
        SETTINGS_TABS.append(("exports", "Exports", "share"))
    SETTINGS_TABS += [("location_page", "Location", "globe"), ("updates_page", "Updates", "download"), ("account", "Account", "user")]
    # Pages shown again by a form that wasn't saved belong to their tab too.
    TAB_OF = {name: name for name, _label, _icon in SETTINGS_TABS}
    TAB_OF.update({name: "display_page" for name in (
        "display_save", "display_connection")})
    TAB_OF.update({name: "location_page" for name in ("location_save", "location_lookup", "location_pick")})

    updater = updates.Updater(cfg.state_dir)
    checker = updates.Checker(cfg.state_dir, auto=not testing and os.environ.get("UPDATE_CHECK", "1").strip() != "0")

    def update_available() -> bool:
        return bool(checker.latest and updater.offers(checker.latest["version"]))

    @app.context_processor
    def inject_ui():
        ui = prefs.load()
        return {"ui": ui, "station_name": ui["title"] or cfg.station_name,
                "settings_tabs": SETTINGS_TABS, "settings_tab": TAB_OF.get(request.endpoint or ""),
                "update_available": update_available()}

    @app.before_request
    def daily_update_check():
        checker.daily()

    @app.template_filter("clock")
    def clock_text(ts):
        """A log line's time, as in the software update log."""
        try:
            return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S")
        except (OSError, OverflowError, ValueError, TypeError):
            return "?"

    @app.template_filter("ago")
    def ago(ts):
        if not isinstance(ts, (int, float)):
            return "never"
        secs = int(time.time() - ts)
        if secs < 90:
            return f"{max(secs, 0)} s ago"
        if secs < 5400:
            return f"{secs // 60} min ago"
        if secs < 172800:
            return f"{secs // 3600} h ago"
        return f"{secs // 86400} days ago"

    def check_csrf() -> None:
        sent = request.form.get("csrf", "")
        # as bytes: compare_digest refuses text that isn't ASCII
        if not sent or not hmac.compare_digest(sent.encode(), session.get("csrf", "").encode()):
            abort(400, "Invalid or missing form token. Reload the page and try again.")

    def logged_in() -> bool:
        return (session.get("user") is not None
                and hmac.compare_digest(session.get("fp", ""), auth.fingerprint()))

    def login_required(view):
        @functools.wraps(view)
        def wrapped(*a, **kw):
            if not logged_in():
                session.clear()
                if request.path.startswith("/api/"):
                    return jsonify(error="authentication required"), 401
                return redirect(url_for("login"))
            return view(*a, **kw)
        return wrapped

    def get_db() -> sqlite3.Connection:
        if "db" not in g:
            g.db = db.connect(cfg.db_path, readonly=True)
        return g.db

    @app.teardown_appcontext
    def close_db(_exc):
        conn = g.pop("db", None)
        if conn is not None:
            conn.close()

    @app.before_request
    def display_only_pages():
        if cfg.display_mode == "only" and request.endpoint not in DISPLAY_ONLY_PAGES:
            abort(404)

    @app.after_request
    def security_headers(resp: Response):
        h = resp.headers
        h["Content-Security-Policy"] = CSP
        h["X-Content-Type-Options"] = "nosniff"
        h["X-Frame-Options"] = "DENY"
        h["Referrer-Policy"] = "no-referrer"
        h["Cross-Origin-Opener-Policy"] = "same-origin"
        h["Cross-Origin-Resource-Policy"] = "same-origin"
        h["Permissions-Policy"] = "camera=(), microphone=(), geolocation=(), interest-cohort=()"
        if not request.path.startswith("/static/"):
            h["Cache-Control"] = "no-store"
        return resp

    # ---- pages -------------------------------------------------------------
    @app.get("/login")
    def login():
        if logged_in():
            return redirect(url_for("dashboard"))
        return render_template("login.html", configured=auth.configured())

    @app.post("/login")
    def login_post():
        addr = request.remote_addr or "?"
        if limiter.locked(addr):
            log.warning("login refused for locked-out address %s", addr)
            return render_template("login.html", configured=True,
                                   error="Too many failed attempts. Try again in 15 minutes."), 429
        check_csrf()
        user = request.form.get("username", "")[:64]
        pw = request.form.get("password", "")[:512]
        if auth.verify(user, pw):
            limiter.success(addr)
            session.clear()  # new session on login
            session.permanent = True
            session["user"] = user
            session["fp"] = auth.fingerprint()
            session["csrf"] = secrets.token_urlsafe(32)
            log.info("login ok for %s from %s", user, addr)
            return redirect(url_for("dashboard"))
        limiter.fail(addr)
        log.warning("login failed from %s", addr)
        return render_template("login.html", configured=auth.configured(),
                               error="Wrong username or password."), 401

    @app.post("/logout")
    def logout():
        check_csrf()
        session.clear()
        return redirect(url_for("login"))

    @app.get("/")
    @login_required
    def dashboard():
        if cfg.display_mode == "only":
            return redirect(url_for("display_page"))
        return render_template("dashboard.html", ranges=list(db.RANGES))

    # ---- Rainbow HAT display settings ---------------------------------------
    def display_status() -> dict:
        st = StatusFile.read(status_file(cfg.state_dir))
        ts = st.get("ts")
        st["running"] = isinstance(ts, (int, float)) and time.time() - ts < 60
        for key in ("station", "backup"):
            if not isinstance(st.get(key), dict):
                st[key] = {}
        if not isinstance(st.get("pico_ota"), dict):
            st["pico_ota"] = None
        return st

    def pico_ota_view(fallback=None) -> dict | None:
        """The Pico's firmware status (from this station's store, or the one a remote
        station publishes), with a readable last-seen time."""
        pico_ota = pico_ota_store.status() if pico_ota_store else fallback
        if pico_ota and isinstance(pico_ota.get("last_seen"), (int, float)):
            try:
                pico_ota["last_seen_at"] = datetime.fromtimestamp(
                    pico_ota["last_seen"]).astimezone().strftime("%Y-%m-%d %H:%M:%S %Z")
            except (OSError, OverflowError, ValueError):
                log.warning("Pico firmware status has an invalid last-seen timestamp")
        return pico_ota

    def pico_back():
        """The Pico firmware card."""
        return url_for("updates_page") + "#pico-firmware"

    def display_view(s, form_errors=(), conn_errors=(), status=200):
        st = display_status()
        now = datetime.now()
        level = display_settings.scheduled_level(s, now)
        metric = s.units == "metric"
        gust = round(s.gust_alert_mph / 2.23694, 1) if metric else s.gust_alert_mph
        frost = round((s.frost_alert_f - 32) * 5 / 9, 1) if metric else s.frost_alert_f
        offset = s.indoor_offset_c if metric else round(s.indoor_offset_c * 9 / 5, 1)
        return render_template("display.html", s=s, errors=set(form_errors), now_level=level,
                               gust=f"{gust:g}", frost=f"{frost:g}", indoor_offset=f"{offset:g}",
                               levels=display_settings.LEVEL_NAMES,
                               page_names=display_settings.PAGES,
                               only=cfg.display_mode == "only", st=st,
                               conn=cstore.settings() if cstore else {},
                               conn_overridden=bool(cstore and cstore.overridden()),
                               conn_errors=set(conn_errors),
                               dtype=os.environ.get("DISPLAY_TYPE", "rainbowhat")), status

    @app.get("/display")
    @login_required
    def display_page():
        if dstore is None:
            abort(404)
        return display_view(dstore.load())

    SETTING_FIELDS = ("units", "brightness", "dim_brightness", "quiet_start", "quiet_end", "night_mode",
                      "dim_before", "wake_seconds", "page_seconds", "gust_alert_mph", "frost_alert_f",
                      "indoor_offset_c",
                      "stale_minutes", "fallback", "fallback_after")

    def form_changes(f) -> dict:
        """Settings from the main display form (only the fields it sent)."""
        changes = {k: f.get(k, "") for k in SETTING_FIELDS if k in f}
        if "alert_units" in f:
            changes["buzzer"] = "buzzer" in f
        if "pages_shown" in f:
            changes["pages"] = f.getlist("pages")
        if "backup_shown" in f:
            changes["backup_first"] = "backup_first" in f
        if "indoor_shown" in f:
            changes["indoor_send"] = "indoor_send" in f
            # entered in the display's units (a difference: °F = °C x 9/5), stored in °C
            try:
                if f.get("indoor_units") == "imperial":
                    changes["indoor_offset_c"] = round(float(changes["indoor_offset_c"]) * 5 / 9, 2)
            except (KeyError, ValueError):
                pass   # reported by validate() below
        # Alerts are entered in the display's units; stored as mph / °F.
        try:
            if f.get("alert_units") == "metric":
                changes["gust_alert_mph"] = round(float(changes["gust_alert_mph"]) * 2.23694, 1)
                changes["frost_alert_f"] = round(float(changes["frost_alert_f"]) * 9 / 5 + 32, 1)
        except (KeyError, ValueError):
            pass   # reported by validate() below
        return changes

    def save_display(changes: dict, ok_message: str):
        s, errors = dstore.save(changes)
        if errors:
            flash("Check the highlighted settings: nothing was saved.", "error")
            return display_view(s, errors, status=400)
        log.info("display settings changed by %s", session["user"])
        flash(ok_message, "ok")
        return redirect(url_for("display_page"))

    @app.post("/display")
    @login_required
    def display_save():
        if dstore is None:
            abort(404)
        check_csrf()
        return save_display(form_changes(request.form), "Saved. The display picks this up within a few seconds.")

    def stage_pico_firmware(stage):
        if pico_ota_store is None:
            abort(404)
        check_csrf()
        from ..pico_ota import PicoOTAError
        try:
            version = stage()
        except PicoOTAError as e:
            flash(str(e), "error")
        except OSError:
            log.exception("couldn't stage Pico firmware")
            flash("Couldn't stage the Pico firmware; see the station log for details.", "error")
        else:
            log.info("Pico firmware %s staged by %s", version, session["user"])
            flash("Firmware %s staged. The Pico will download it at its next eligible check-in." % version,
                  "ok")
        return redirect(pico_back())

    @app.post("/display/pico-setup")
    @login_required
    def display_pico_setup():
        """pico-setup.json: everything the Pico needs, for its own Upload page. A POST
        (with the form token) so a link elsewhere can't fetch the password."""
        if not lite_station:
            abort(404)
        check_csrf()
        from .. import lite_setup
        back = url_for("pico_page")
        try:
            setup = lite_setup.build(request.host)
        except lite_setup.LiteSetupError as e:
            flash(f"Couldn't make the Pico setup file: {e}.", "error")
            return redirect(back)
        log.info("Pico setup file downloaded by %s", session["user"])
        return Response(lite_setup.dumps(setup), mimetype="application/json",
                        headers={"Content-Disposition": f'attachment; filename="{lite_setup.FILENAME}"'})

    @app.post("/display/pico-settings")
    @login_required
    def display_pico_settings():
        """Settings for the Pico, which it fetches with its firmware check. Blank = keep."""
        if pico_ota_store is None:
            abort(404)
        check_csrf()
        from ..pico_ota import SETTINGS, PicoOTAError
        settings = {}
        for key, (kind, _lo, _hi, _label) in SETTINGS.items():
            raw = request.form.get(key, "").strip()
            if raw == "":
                continue
            settings[key] = raw == "1" if kind == "bool" else raw
        try:
            if not settings:
                raise PicoOTAError("Fill in at least one setting to send.")
            pico_ota_store.stage_settings(settings)
        except PicoOTAError as e:
            flash(str(e), "error")
        except OSError:
            log.exception("couldn't save the Pico settings")
            flash("Couldn't save the Pico settings; see the station log for details.", "error")
        else:
            log.info("Pico settings staged by %s: %s", session["user"], ", ".join(sorted(settings)))
            flash("Saved. The Pico picks these up at its next reading (on USB power or 20 % battery).", "ok")
        return redirect(url_for("pico_page") + "#pico-settings")

    @app.post("/display/pico-ota/local")
    @login_required
    def display_pico_ota_local():
        if pico_ota_store is None:
            abort(404)
        return stage_pico_firmware(pico_ota_store.stage_local)

    @app.post("/display/pico-ota/upload")
    @login_required
    def display_pico_ota_upload():
        remote_station = cfg.display_mode == "only" and cstore is not None
        if pico_ota_store is None and not remote_station:
            abort(404)
        from ..pico_ota import (
            MAX_BUNDLE_BYTES,
            PicoOTAConfigConfirmation,
            PicoOTAError,
            bundle_contains_config,
            upload_to_station,
        )
        request.max_content_length = 3 * 1024 * 1024
        check_csrf()
        old_token = session.pop("pico_ota_pending_upload", None)
        discard_pending_pico_upload(old_token)
        upload = request.files.get("firmware")
        if upload is None or not upload.filename:
            flash("Choose a firmware ZIP to upload.", "error")
            return redirect(pico_back())

        def persist_for_confirmation(raw):
            token = secrets.token_hex(16)
            from ..auth import _write_private
            _write_private(cfg.state_dir / "pico-ota-pending" / (token + ".zip"), raw)
            session["pico_ota_pending_upload"] = token

        raw = upload.stream.read(MAX_BUNDLE_BYTES + 1)
        try:
            if bundle_contains_config(raw):
                persist_for_confirmation(raw)
                flash("This ZIP contains config.py. Nothing was staged; review and confirm below to overwrite the Pico's settings.",
                      "error")
                return redirect(pico_back())
            version = (upload_to_station(cstore.load(), raw) if remote_station
                       else pico_ota_store.stage_upload(raw))
        except PicoOTAConfigConfirmation:
            persist_for_confirmation(raw)
            flash("This ZIP contains config.py. Nothing was staged; review and confirm below to overwrite the Pico's settings.",
                  "error")
        except PicoOTAError as e:
            flash(str(e), "error")
        except OSError:
            log.exception("couldn't upload or stage Pico firmware")
            flash("Couldn't upload the Pico firmware; see the log for details.", "error")
        else:
            action = "uploaded and staged" if remote_station else "staged"
            log.info("Pico firmware %s %s by %s", version, action, session["user"])
            flash("Firmware %s staged. The Pico will download it at its next eligible check-in." % version,
                  "ok")
        return redirect(pico_back())

    def discard_pending_pico_upload(token):
        if not isinstance(token, str) or len(token) != 32 \
                or any(char not in "0123456789abcdef" for char in token):
            return
        path = cfg.state_dir / "pico-ota-pending" / (token + ".zip")
        try:
            path.unlink()
        except FileNotFoundError:
            pass

    def load_pending_pico_upload(token):
        from ..pico_ota import PicoOTAError
        if (not isinstance(token, str) or len(token) != 32
                or any(char not in "0123456789abcdef" for char in token)):
            raise PicoOTAError("The firmware confirmation has expired. Upload the ZIP again.")
        path = cfg.state_dir / "pico-ota-pending" / (token + ".zip")
        try:
            if time.time() - path.stat().st_mtime > 15 * 60:
                discard_pending_pico_upload(token)
                raise PicoOTAError("The firmware confirmation expired. Upload the ZIP again.")
            return path.read_bytes()
        except OSError as e:
            raise PicoOTAError("The pending firmware ZIP is no longer available. Upload it again.") from e

    @app.post("/display/pico-ota/confirm")
    @login_required
    def display_pico_ota_confirm():
        remote_station = cfg.display_mode == "only" and cstore is not None
        if pico_ota_store is None and not remote_station:
            abort(404)
        check_csrf()
        token = request.form.get("token", "")
        if token != session.get("pico_ota_pending_upload"):
            abort(400, "Invalid or expired firmware confirmation.")
        if request.form.get("confirm") != "overwrite":
            session.pop("pico_ota_pending_upload", None)
            discard_pending_pico_upload(token)
            flash("Upload cancelled; the Pico's config.py was not changed.", "ok")
            return redirect(pico_back())

        from ..pico_ota import PicoOTAError, upload_to_station
        try:
            raw = load_pending_pico_upload(token)
            version = (upload_to_station(cstore.load(), raw, allow_config=True) if remote_station
                       else pico_ota_store.stage_upload(raw, allow_config=True))
        except PicoOTAError as e:
            flash(str(e), "error")
        except OSError:
            log.exception("couldn't upload or stage Pico firmware with config.py")
            flash("Couldn't upload the Pico firmware; see the log for details.", "error")
        else:
            session.pop("pico_ota_pending_upload", None)
            discard_pending_pico_upload(token)
            action = "uploaded and staged" if remote_station else "staged"
            log.info("Pico firmware %s %s with config.py by %s", version, action, session["user"])
            flash("Firmware %s staged, including config.py. The Pico will download it at its next eligible check-in." %
                  version, "ok")
        return redirect(pico_back())

    def on_this_pi() -> bool:
        """True for the browser running on this Pi itself (the touchscreen kiosk). The web
        service is reached directly (no proxy in front), so remote_addr is the peer."""
        return request.remote_addr in ("127.0.0.1", "::1")

    def kiosk_allowed() -> bool:
        return dstore is not None and (on_this_pi() or logged_in())

    @app.get("/kiosk")
    def kiosk():
        """Full-screen readings for a touchscreen or HDMI monitor on this Pi. Opens
        without a login from the Pi itself; from anywhere else it needs the login."""
        if dstore is None:
            abort(404)
        if not kiosk_allowed():
            return redirect(url_for("login"))
        return render_template("kiosk.html")

    @app.get("/kiosk.json")
    def kiosk_data():
        if not kiosk_allowed():
            return jsonify(error="authentication required"), 401
        st = display_status()
        v = st.get("view") if isinstance(st.get("view"), dict) else None
        return jsonify(running=st["running"], view=v)

    @app.get("/display/status")
    @login_required
    def display_status_part():
        if dstore is None:
            abort(404)
        return render_template("_display_status.html", s=dstore.load(), st=display_status())

    @app.post("/display/connection")
    @login_required
    def display_connection():
        if cstore is None or dstore is None:
            abort(404)
        check_csrf()
        f = request.form
        raw = {k: f.get(k, "") for k in ("host", "port", "username", "topic", "ca")}
        raw["tls"] = "tls" in f
        if not raw["ca"]:
            raw.pop("ca")
        messages = cstore.save(raw, f.get("ca_pem", ""), f.get("password", ""))
        if messages:
            for m in messages:
                flash(m, "error")
            _, names = cstore.validate(raw)
            if any("certificate" in m.lower() for m in messages):
                names.append("ca_pem")
            return display_view(dstore.load(), conn_errors=names, status=400)
        log.info("display connection changed by %s", session["user"])
        flash("Saved. The display reconnects within a few seconds; the status above shows how it went.", "ok")
        return redirect(url_for("display_page"))

    @app.post("/display/connection/reset")
    @login_required
    def display_connection_reset():
        if cstore is None:
            abort(404)
        check_csrf()
        cstore.reset()
        flash("Connection settings reset to the installer's.", "ok")
        return redirect(url_for("display_page"))

    @app.post("/display/reset")
    @login_required
    def display_reset():
        if dstore is None:
            abort(404)
        check_csrf()
        dstore.reset()
        flash("Display settings reset to the installer's values.", "ok")
        return redirect(url_for("display_page"))

    @app.get("/customize")
    @login_required
    def customize():
        ui = prefs.load()
        alerts = {
            "frost": ui_prefs.display_alert(ui["frost_alert_c"], "temp", ui["units"]),
            "heat": ui_prefs.display_alert(ui["heat_alert_c"], "temp", ui["units"]),
            "gust": ui_prefs.display_alert(ui["gust_alert_ms"], "wind", ui["units"]),
        }
        return render_template("customize.html", alerts=alerts, cards=ui_prefs.CARDS,
                               charts=ui_prefs.CHARTS, choices=ui_prefs.CHOICES,
                               refresh_options=ui_prefs.REFRESH, default_name=cfg.station_name)

    @app.post("/customize")
    @login_required
    def customize_save():
        check_csrf()
        new, errors = ui_prefs.from_form(request.form, cfg.units)
        if errors:
            for err in errors:
                flash(err, "error")
            return redirect(url_for("customize"))
        prefs.save(new)
        log.info("dashboard settings changed by %s", session["user"])
        flash("Saved.", "ok")
        return redirect(url_for("customize"))

    @app.post("/customize/reset")
    @login_required
    def customize_reset():
        check_csrf()
        prefs.reset()
        flash("Settings reset to the defaults.", "ok")
        return redirect(url_for("customize"))

    @app.get("/exports")
    @login_required
    def exports():
        up = StatusFile.read(cfg.state_dir / "exports-status.json")
        nas = StatusFile.read(cfg.state_dir / "nas-status.json")
        targets = dict(up.get("targets", {}))
        targets.update(nas.get("targets", {}))
        return render_template("exports.html", targets=targets,
                               config_errors=up.get("config_errors", {}),
                               metrics_on=bool(metrics_token), ranges=list(db.RANGES))

    @app.get("/settings")
    @login_required
    def settings():
        return redirect(url_for(SETTINGS_TABS[0][0]))

    # ---- location: one for the forecast and the display's backup weather, on every Pi
    place_store = location.LocationStore(cfg.state_dir)

    def location_view(form=None, results=None, query="", lookup_error="", status=200):
        loc = place_store.load()
        shown = {"lat": "" if loc.lat is None else loc.lat,
                 "lon": "" if loc.lon is None else loc.lon, "place": loc.place}
        return render_template("location.html", loc=loc, from_web=place_store.saved().known,
                               installer=place_store.installer, form=form or shown, bad=form is not None,
                               results=results, query=query, lookup_error=lookup_error,
                               only=cfg.display_mode == "only", has_display=dstore is not None), status

    def store_location(lat, lon, place):
        place_store.save(lat, lon, place)
        log.info("location changed by %s", session["user"])       # not where: logs get shared
        flash(f"Location set{f' to {place}' if place else ''}. The forecast and the indoor display "
              "switch to it within a minute or two.", "ok")
        return redirect(url_for("location_page"))

    @app.get("/settings/location")
    @login_required
    def location_page():
        return location_view()

    @app.post("/settings/location")
    @login_required
    def location_save():
        check_csrf()
        f = {k: request.form.get(k, "").strip()[:60] for k in ("lat", "lon", "place")}
        if request.form.get("clear"):
            place_store.save(None, None)
            flash("The web page's location was removed. The installer's is used again, if there is one.", "ok")
            return redirect(url_for("location_page"))
        new = location.clean({"lat": f["lat"] or "x", "lon": f["lon"] or "x", "place": f["place"], "set": 1})
        if new is None:
            flash("Enter a latitude from -90 to 90 and a longitude from -180 to 180: nothing was saved.", "error")
            return location_view(form=f, status=400)
        now = place_store.load()
        moved = (new.lat, new.lon) != (now.lat, now.lon)
        # New coordinates with the old name still in the box: the name is of the old place.
        return store_location(new.lat, new.lon, "" if moved and new.place == now.place else new.place)

    @app.post("/settings/location/lookup")
    @login_required
    def location_lookup():
        check_csrf()
        query = " ".join(request.form.get("q", "").split())[:60]
        results, error = [], ""
        try:
            results = fallback.geocode(query)
        except (fallback.BackupError, OSError) as e:
            log.warning("place lookup failed: %s", e)
            error = ("The lookup service couldn't be reached. Check this Pi's internet connection, "
                     "or type the coordinates.")
        return location_view(results=results, query=query, lookup_error=error)

    @app.post("/settings/location/pick")
    @login_required
    def location_pick():
        """'Use this' on a lookup result."""
        check_csrf()
        lat, lon, place = (request.form.get("pick", "").split("|", 2) + ["", "", ""])[:3]
        new = location.clean({"lat": lat or "x", "lon": lon or "x", "place": place, "set": 1})
        if new is None:
            flash("That location couldn't be used.", "error")
            return location_view(status=400)
        return store_location(new.lat, new.lon, new.place)

    @app.get("/account")
    @login_required
    def account():
        return render_template("account.html", user=session["user"])

    @app.get("/settings/pico")
    @login_required
    def pico_page():
        if not lite_station:
            abort(404)
        return render_template("pico.html", pico_ota=pico_ota_view())

    # ---- updates: this Pi's software (installed by weather-update.service) and the Pico's firmware
    def updates_view() -> dict:
        only = cfg.display_mode == "only"
        return {"installed": __version__, "latest": checker.latest, "checked": checker.checked,
                "auto_check": checker.auto, "newer": update_available(), "upd": updater.status(),
                "upd_log": updater.log_tail(), "upd_pending": updater.pending(), "upd_busy": updater.busy(),
                "only": only, "pico": lite_station or only,
                "pico_ota": pico_ota_view(display_status().get("pico_ota") if only else None)}

    @app.get("/settings/updates")
    @login_required
    def updates_page():
        return render_template("updates.html", pending_pico_upload=session.get("pico_ota_pending_upload"),
                               **updates_view())

    @app.get("/settings/updates/status/<part>")
    @login_required
    def updates_status(part):
        if part not in ("software", "pico"):
            abort(404)
        return render_template(f"_update_{part}.html", **updates_view())

    @app.get("/settings/updates/log")
    @login_required
    def updates_log():
        return Response(updater.full_log(), mimetype="text/plain",
                        headers={"Content-Disposition": 'attachment; filename="weather-update-log.txt"'})

    @app.post("/settings/updates/check")
    @login_required
    def updates_check():
        check_csrf()
        try:
            latest = checker.check()
        except OSError as e:
            flash(f"Couldn't check for updates: {e}.", "error")
            return redirect(url_for("updates_page"))
        if updater.offers(latest["version"]):
            flash(f"Version {latest['version']} is available.", "ok")
        else:
            flash(f"You're up to date ({__version__} is the latest release).", "ok")
        return redirect(url_for("updates_page"))

    @app.post("/settings/updates/install")
    @login_required
    def updates_install():
        check_csrf()
        version = request.form.get("version", "")
        latest = checker.latest
        # Only the release just checked (and shown) can be installed.
        if not latest or version != latest["version"]:
            flash("Check for updates first.", "error")
            return redirect(url_for("updates_page"))
        try:
            updater.request(version)
        except ValueError as e:
            flash(f"Can't start the update: {e}.", "error")
            return redirect(url_for("updates_page"))
        log.info("update to %s requested from the web page", version)
        flash(f"Updating to {version}. The progress and the result show below.", "ok")
        return redirect(url_for("updates_page"))

    @app.post("/account/password")
    @login_required
    def change_password():
        check_csrf()
        current = request.form.get("current", "")
        new = request.form.get("new", "")
        if not auth.verify(session["user"], current):
            flash("Current password is wrong.", "error")
            return redirect(url_for("account"))
        err = validate_password(new)
        if err or new != request.form.get("confirm", ""):
            flash(err or "New passwords don't match.", "error")
            return redirect(url_for("account"))
        auth.set(session["user"], new)
        user = session["user"]
        session.clear()
        session.permanent = True
        session.update(user=user, fp=auth.fingerprint(), csrf=secrets.token_urlsafe(32))
        flash("Password changed. Other sessions have been signed out.", "ok")
        return redirect(url_for("account"))

    # ---- API ---------------------------------------------------------------
    @app.get("/api/latest")
    @login_required
    def api_latest():
        conn = get_db()
        cur = db.latest(conn)
        if cur is None:
            return jsonify(latest=None)
        now = int(time.time())
        midnight = int(datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
        trend = db.pressure_trend_3h(conn, cur)
        inside = db.latest_indoor(conn, max_age=900, now=now)
        if inside:
            inside["age_seconds"] = now - inside["ts"]
        node = None
        if pico_ota_store is not None:   # a Lite station: how its Pico is doing
            st = pico_ota_store.status()
            seen = st.get("last_seen")
            node = {"firmware": st.get("installed_version"), "rssi": st.get("rssi"),
                    "seen_seconds": now - seen if isinstance(seen, int) else None,
                    "update_pending": st.get("update_pending", False),
                    "sensor_silent": st.get("sensor_silent", False)}
        return jsonify(latest=cur, today=db.summary_since(conn, midnight),
                       pressure_trend_3h=trend, age_seconds=now - cur["ts"], indoor=inside, node=node)

    @app.get("/api/forecast")
    @login_required
    def api_forecast():
        conn = get_db()
        cur = db.latest(conn)
        local = forecast.local_outlook(cur, db.pressure_trend_3h(conn, cur)) if cur else None
        nws = StatusFile.read(cfg.state_dir / "forecast.json")
        if not nws.get("enabled"):
            nws = {"enabled": False, "note": nws.get("note", "")}
        return jsonify(local=local, nws=nws, now=int(time.time()))

    def _range_arg() -> str:
        r = request.args.get("range", "24h")
        if r not in db.RANGES:
            abort(400, "unknown range")
        return r

    @app.get("/api/history")
    @login_required
    def api_history():
        return jsonify(db.history(get_db(), _range_arg()))

    def export_chunks(since: int, start: str, line, end: str, sep: str = ""):
        """An export, sent as it's read: a year of one-minute readings as one JSON text
        would take over 600 MB of memory, more than a small Pi has. The query runs before
        this returns, so a missing database still gives an error page."""
        conn = db.connect(cfg.db_path, readonly=True)
        try:
            rows = db.export_rows(conn, since)
        except sqlite3.Error:
            conn.close()
            raise

        def chunks():
            try:
                yield start
                first = True
                while batch := rows.fetchmany(500):
                    text = sep.join(line(row) for row in batch)
                    yield text if first else sep + text
                    first = False
                yield end
            finally:
                conn.close()
        return chunks()

    def csv_line(values) -> str:
        buf = io.StringIO()
        csv.writer(buf).writerow(values)
        return buf.getvalue()

    @app.get("/api/export.csv")
    @login_required
    def api_export():
        r = _range_arg()
        since = int(time.time()) - db.RANGES[r][0]
        body = export_chunks(since, csv_line(("ts", "iso_time") + db.FIELDS), lambda row: csv_line(
            (row["ts"], datetime.fromtimestamp(row["ts"]).isoformat()) + tuple(row[f] for f in db.FIELDS)), "")
        return Response(body, mimetype="text/csv",
                        headers={"Content-Disposition": f'attachment; filename="weather-{r}.csv"'})

    @app.get("/api/export.json")
    @login_required
    def api_export_json():
        r = _range_arg()
        since = int(time.time()) - db.RANGES[r][0]
        head = json.dumps({"station": cfg.station_name, "range": r}, separators=(",", ":"))[:-1]
        body = export_chunks(since, head + ',"readings":[',
                             lambda row: json.dumps(dict(row), separators=(",", ":")), "]}", sep=",")
        return Response(body, mimetype="application/json",
                        headers={"Content-Disposition": f'attachment; filename="weather-{r}.json"'})

    @app.get("/api/backup.db")
    @login_required
    def api_backup():
        fd, tmp = tempfile.mkstemp(dir=cfg.state_dir, prefix=".backup-", suffix=".db")
        os.close(fd)
        try:
            db.snapshot(get_db(), Path(tmp))
            f = open(tmp, "rb")
        finally:
            os.unlink(tmp)      # the open file stays readable until it has been sent

        def chunks():
            with f:
                while data := f.read(256 * 1024):
                    yield data
        name = f"weather-{datetime.now():%Y%m%d-%H%M}.db"
        log.info("database backup downloaded by %s", session["user"])
        return Response(chunks(), mimetype="application/vnd.sqlite3",
                        headers={"Content-Disposition": f'attachment; filename="{name}"'})

    @app.get("/metrics")
    def metrics():
        if not metrics_token:
            abort(404)
        sent = request.headers.get("Authorization", "")
        if not hmac.compare_digest(sent.encode(), f"Bearer {metrics_token}".encode()):
            return Response("unauthorized\n", 401, {"WWW-Authenticate": 'Bearer realm="metrics"',
                                                     "Content-Type": "text/plain"})
        cur = db.latest(get_db())
        lines = [f'weather_info{{version="{__version__}"}} 1']
        if cur is not None:
            lines.append(f"weather_last_reading_timestamp_seconds {cur['ts']}")
            for field, (metric, help_text) in METRICS.items():
                v = cur.get(field)
                if isinstance(v, (int, float)):
                    lines += [f"# HELP {metric} {help_text}", f"# TYPE {metric} gauge", f"{metric} {v}"]
        return Response("\n".join(lines) + "\n", mimetype="text/plain; version=0.0.4")

    @app.get("/healthz")
    def healthz():
        return "ok", 200, {"Content-Type": "text/plain"}

    @app.errorhandler(400)
    @app.errorhandler(404)
    @app.errorhandler(405)
    @app.errorhandler(413)
    def client_error(e):
        if request.path.startswith("/api/"):
            return jsonify(error=e.name), e.code
        return render_template("error.html", code=e.code, message=e.description), e.code

    @app.errorhandler(sqlite3.OperationalError)
    def db_error(e):
        log.error("database error: %s", e)
        return jsonify(error="no data yet"), 503

    return app
