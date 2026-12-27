"""Make the indoor-screen images in docs/images from made-up readings.

    pip install -r requirements/dev.txt pillow playwright && python -m playwright install chromium
    python tools/screen_previews.py          # or: CHROME=/usr/bin/google-chrome python ...

Writes docs/images/screens/{inky-what,waveshare-213,oled,lcd,kiosk}.png (what each screen shows,
drawn by the same code the display uses) and docs/images/display-settings.png, location.png and updates.png (the
settings page of a display-only Pi). A fictional town; nothing from a real station.
The DejaVu fonts (fonts-dejavu-core) make the e-paper/OLED/LCD pictures match a Pi.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
OUT = ROOT / "docs" / "images"
SCREENS = OUT / "screens"
VERSION = (ROOT / "VERSION").read_text().strip()
USER, PASSWORD = "admin", "correct horse battery"
import datetime as _dt
AFTERNOON = _dt.datetime.now().replace(hour=14, minute=29, second=0, microsecond=0)
READING = {"temp_c": 3.3, "humidity": 71.0, "pressure_sl_hpa": 1012.5, "wind_ms": 4.2, "gust_ms": 8.9,
           "cpu_temp_c": 41.0, "battery_v": None, "battery_pct": None}
FORECAST = {"next12": {"pop": 70, "type": "snow"}, "alerts": []}


def frame(**kw):
    from weatherstation.display_settings import DisplaySettings
    f = {"settings": DisplaySettings(place="Springfield, Illinois, US"), "level": "normal", "idx": 3, "fahrenheit": True,
         "pinned": False, "reading": dict(READING), "forecast": FORECAST, "stale": False, "source": "station",
         "first": False, "not_usual": False, "updated": AFTERNOON.timestamp(), "warning": None}
    f.update(kw)
    return f


def framed(img, pad, bezel, scale=1):
    """The picture on a plain bezel, as it looks fitted."""
    from PIL import Image
    if scale != 1:
        img = img.resize((img.width * scale, img.height * scale), Image.NEAREST)
    out = Image.new("RGB", (img.width + 2 * pad, img.height + 2 * pad), bezel)
    out.paste(img.convert("RGB"), (pad, pad))
    return out


def panels_previews():
    from weatherstation import panels
    v = panels.view(frame())
    inky = panels.render_large(v, 400, 300, panels.Palette("bwr"))
    framed(inky, 18, (34, 36, 40)).save(SCREENS / "inky-what.png")
    ws = panels.render_large(v, 250, 122, panels.Palette("bw"))
    framed(ws, 10, (34, 36, 40), 2).save(SCREENS / "waveshare-213.png")
    pages = panels.small_pages(v, ("temp", "humidity", "wind", "pressure", "precip"))
    from PIL import Image
    tiles = [framed(panels.render_small(v, p, 128, 64, panels.Palette("mono")), 6, (20, 22, 26), 3)
             for p in pages[:3]]
    strip = Image.new("RGB", (sum(t.width for t in tiles) + 24 * (len(tiles) - 1), tiles[0].height), (255, 255, 255))
    x = 0
    for t in tiles:
        strip.paste(t, (x, 0))
        x += t.width + 24
    strip.save(SCREENS / "oled.png")
    warn = panels.view(frame(forecast={"next12": {"pop": 90, "type": "snow"},
                                       "alerts": [{"event": "Winter Storm Warning", "warning": True}]}))
    lcd = panels.render_large(warn, 320, 240, panels.Palette("rgb"))
    framed(lcd, 14, (30, 30, 34), 2).save(SCREENS / "lcd.png")


def serve(state, port, cert, key):
    import datetime as dt
    from weatherstation import web
    from weatherstation.auth import AuthStore

    class Afternoon(dt.datetime):        # a daytime clock, so the page shows the normal level
        @classmethod
        def now(cls, tz=None):
            return dt.datetime.now(tz).replace(hour=14, minute=30)
    web.datetime = Afternoon
    from weatherstation.config import WebConfig
    from weatherstation.web import create_app
    AuthStore(state).set(USER, PASSWORD)
    cfg = WebConfig(db_path=state / "missing.db", state_dir=state, units="imperial", session_hours=12,
                    station_name="Living room display", display_mode="only")
    app = create_app(cfg, testing=True)
    threading.Thread(target=lambda: app.run(host="127.0.0.1", port=port, ssl_context=(str(cert), str(key))),
                     daemon=True).start()


def main() -> None:
    from playwright.sync_api import sync_playwright
    from weatherstation import panels
    from weatherstation.display_settings import SettingsStore
    SCREENS.mkdir(parents=True, exist_ok=True)
    panels_previews()

    tmp = Path(tempfile.mkdtemp())
    cert, key = tmp / "c.pem", tmp / "k.pem"
    subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1",
                    "-nodes", "-days", "1", "-subj", "/CN=localhost", "-keyout", key, "-out", cert],
                   check=True, capture_output=True)
    state = tmp / "state"
    state.mkdir()
    _, errors = SettingsStore(state).save({"fallback": "open-meteo", "latitude": "39.7817",
                                           "longitude": "-89.6501", "place": "Springfield, Illinois, US"})
    assert not errors, errors
    status = {"ts": time.time() + 3600, "source": "station", "display_type": "rainbowhat", "screen_error": "",
              "view": panels.view(frame()),
              "station": {"connected": True, "host": "weather-station.local", "error": ""},
              "backup": {"provider": "Open-Meteo", "place": "Springfield, Illinois, US", "updated": None, "error": ""},
              "backup_active": False}
    status["station"]["last_message"] = int(time.time()) - 40
    now = int(time.time())
    status["pico_ota"] = {
        "installed_version": VERSION, "station_version": VERSION, "staged_version": VERSION, "last_seen": now - 40,
        "update_pending": False, "rssi": -58, "update": {
            "state": "done", "version": VERSION, "previous": "2.0.12", "time": now - 340, "files": [], "log": [
                [now - 1300, f"Firmware {VERSION} is staged on the station. The Pico has 2.0.12."],
                [now - 700, "The Pico checked in and was offered this version."],
                [now - 700, "The Pico started downloading."],
                *[[now - 698 + 3 * i, f"Sent {n}"] for i, n in enumerate(("main.py", "webui.py", "ota.py", "bme688.py",
                                                                           "bme280.py", "mqtt_lite.py"))],
                [now - 683, "All files sent. The Pico checks them, then restarts on the new firmware."],
                [now - 340, f"The Pico restarted and is running {VERSION}: the update worked."]]}}
    updates = tmp / "updates"
    updates.mkdir()
    os.environ["UPDATE_STATUS_DIR"] = str(updates)
    (updates / "status.json").write_text(json.dumps({"state": "done", "version": VERSION, "time": now - 2000,
                                                     "message": f"Updated to {VERSION}."}))
    (updates / "update.log").write_text("".join(
        time.strftime("%Y-%m-%d %H:%M:%S ", time.localtime(now - 2000 - back)) + text + "\n" for back, text in (
            (700, f"Updating 2.0.12 -> {VERSION}"), (690, "Checksum OK. Running install.sh --upgrade"),
            (20, "weather-display: active"), (20, "weather-web: active"), (0, f"SUCCESS: updated to {VERSION}."))))
    (state / "update-check.json").write_text(json.dumps({"version": VERSION, "notes": "", "checked": now - 7200}))
    (state / "display_status.json").write_text(json.dumps(status))
    os.environ["DISPLAY_TYPE"] = "rainbowhat"
    os.environ.setdefault("MQTT_HOST", "")
    serve(state, 8771, cert, key)
    time.sleep(2)

    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=os.environ.get("CHROME") or None)
        ctx = b.new_context(ignore_https_errors=True, viewport={"width": 1280, "height": 720})
        pg = ctx.new_page()
        pg.clock.set_fixed_time(AFTERNOON + _dt.timedelta(minutes=1))
        pg.goto("https://127.0.0.1:8771/kiosk")
        pg.wait_for_function("!document.getElementById('k').classList.contains('wait')")
        pg.wait_for_timeout(500)
        pg.screenshot(path=str(SCREENS / "kiosk.png"))

        ctx = b.new_context(ignore_https_errors=True, viewport={"width": 1100, "height": 900})
        pg = ctx.new_page()
        pg.goto("https://127.0.0.1:8771/login")
        pg.fill("input[name=username]", USER)
        pg.fill("input[name=password]", PASSWORD)
        pg.click("button[type=submit]")
        pg.wait_for_load_state()
        pg.goto("https://127.0.0.1:8771/display")
        pg.evaluate("document.querySelectorAll('.savebar').forEach(e => { e.style.position = 'static'; })")
        pg.wait_for_timeout(800)
        pg.screenshot(path=str(OUT / "display-settings.png"), full_page=True)
        pg.goto("https://127.0.0.1:8771/settings/location")
        pg.wait_for_timeout(800)
        pg.screenshot(path=str(OUT / "location.png"), full_page=True)
        pg.goto("https://127.0.0.1:8771/settings/updates")
        pg.wait_for_timeout(800)
        pg.screenshot(path=str(OUT / "updates.png"), full_page=True)
        b.close()
    shutil.rmtree(tmp, ignore_errors=True)
    print("wrote", ", ".join(str(f.relative_to(OUT)) for f in sorted(SCREENS.glob("*.png"))), "display-settings.png")


if __name__ == "__main__":
    main()
