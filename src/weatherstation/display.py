"""Indoor Rainbow HAT display (Pi Zero 2 W).

Subscribes to the station's MQTT topic and cycles readings on the 4-character
display. The 7 LEDs show outdoor temperature as a colour.

Buttons: A pins the current reading, B toggles °F/°C, C cycles brightness
(normal, dim, off), or at night wakes the display for a minute. The buzzer
sounds for high gusts or frost outside quiet hours.

Settings (brightness, the night schedule, alerts, units) come from the web
settings page via display_settings.json, read live: no restart needed. By
default the display turns off in quiet hours and dims for an hour before. Data older than STALE_SECONDS (at least 15 minutes for a Lite node)
shows "OLD" and a red LED.

Forecast (from <topic>/forecast): a "FCST" page shows what's coming in the
next 12 hours (RAIN, SNOW, MIX, ICE, STRM, DRY, or the barometer's FAIR/CHNG),
then the chance of precipitation. A new NWS warning plays a two-tone alarm
(even in quiet hours if it's Extreme), shows "WARN" and turns the last LED red
until the warning ends.
"""
from __future__ import annotations

import json
import logging
import math
import os
import signal
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

from .config import ConfigError, DisplayConfig
from .display_settings import (LED_LEVELS, TEXT_LEVELS, SettingsStore, in_quiet_hours,
                               level_index, scheduled_level)

log = logging.getLogger("weather-display")

LITE_STALE_SECONDS = 900
MANUAL_LEVELS = ("normal", "dim", "off")   # what button C steps through in the daytime
# Accepted range for each field; anything else is dropped as invalid.
LIMITS = {
    "temp_c": (-80, 70), "humidity": (0, 100), "pressure_sl_hpa": (800, 1100),
    "wind_ms": (0, 120), "gust_ms": (0, 120),
    "cpu_temp_c": (-40, 120),     # only sent by a full station (its Pi)
    "battery_v": (0, 6),          # only sent by a Lite node
    "battery_pct": (0, 100),
}


def sanitize(payload: bytes) -> dict | None:
    """Parse and range-check an MQTT message. Returns None if unusable."""
    if len(payload) > 4096:
        return None
    try:
        raw = json.loads(payload)
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(raw, dict):
        return None
    out = {}
    for key, (lo, hi) in LIMITS.items():
        v = raw.get(key)
        if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and lo <= v <= hi:
            out[key] = float(v)
        else:
            out[key] = None
    if out["temp_c"] is None:
        return None
    return out


PRECIP_TYPES = ("snow", "mix", "rain", "ice", "storm")
SEVERITIES = ("Extreme", "Severe", "Moderate", "Minor", "Unknown")
WORDS = {"snow": "SNOW", "mix": "MIX", "rain": "RAIN", "ice": "ICE", "storm": "STRM"}


def _clean_text(v, limit: int) -> str | None:
    if not isinstance(v, str):
        return None
    return "".join(ch for ch in v if ch.isprintable())[:limit]


def sanitize_forecast(payload: bytes) -> dict | None:
    """Parse and check the forecast summary. Returns None if unusable."""
    if len(payload) > 4096:
        return None
    try:
        raw = json.loads(payload)
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(raw, dict):
        return None
    out: dict = {"local": None, "next12": None, "alerts": []}
    loc = raw.get("local")
    if isinstance(loc, dict) and loc.get("precip") in (0, 1, 2, 3):
        out["local"] = {"precip": loc["precip"],
                        "type": loc.get("type") if loc.get("type") in PRECIP_TYPES else None,
                        "text": _clean_text(loc.get("text"), 40) or ""}
    nx = raw.get("next12")
    if isinstance(nx, dict):
        pop = nx.get("pop")
        out["next12"] = {
            "pop": int(pop) if isinstance(pop, (int, float)) and not isinstance(pop, bool) and 0 <= pop <= 100 else None,
            "type": nx.get("type") if nx.get("type") in PRECIP_TYPES else None,
        }
    alerts = raw.get("alerts")
    for a in alerts[:5] if isinstance(alerts, list) else []:
        if not isinstance(a, dict) or not isinstance(a.get("id"), str) or not a["id"].isalnum() or len(a["id"]) > 16:
            continue
        out["alerts"].append({"id": a["id"], "event": _clean_text(a.get("event"), 60) or "Alert",
                              "severity": a.get("severity") if a.get("severity") in SEVERITIES else "Unknown",
                              "warning": a.get("warning") is True})
    return out


def forecast_word(fc: dict | None) -> str | None:
    """Four-letter summary of the next 12 hours."""
    if not fc:
        return None
    nx = fc.get("next12")
    if nx and nx.get("pop") is not None:
        if nx["pop"] < 30:
            return "DRY"
        return WORDS.get(nx.get("type") or "", "RAIN")
    loc = fc.get("local")
    if loc:
        if loc["precip"] == 0:
            return "FAIR"
        if loc["precip"] == 1:
            return "CHNG"
        return WORDS.get(loc.get("type") or "", "RAIN")
    return None


def c_to_f(c: float) -> float:
    return c * 9 / 5 + 32


def ms_to_mph(ms: float) -> float:
    return ms * 2.23694


def fmt_num(v: float | None) -> str:
    """Up to 4 digits plus one decimal point (decimal points don't use a cell)."""
    if v is None:
        return "----"
    if abs(v) < 100:
        return f"{v:.1f}"
    return f"{v:.0f}"[:4]


def is_lite(d: dict) -> bool:
    """A Lite node has no anemometer and no Pi to report on. (Not the battery: on USB
    power the node leaves its battery reading out.)"""
    return (d.get("cpu_temp_c") is None and d.get("wind_ms") is None and d.get("gust_ms") is None)


def pages(d: dict, fahrenheit: bool, inside_c: float | None, fc: dict | None = None):
    """(label, text, numeric) tuples sized for the 4-character display."""
    t = c_to_f(d["temp_c"]) if fahrenheit else d["temp_c"]
    unit = "F" if fahrenheit else "C"
    conv = ms_to_mph if fahrenheit else (lambda x: x)
    wind = conv(d["wind_ms"]) if d["wind_ms"] is not None else None
    gust = conv(d["gust_ms"]) if d["gust_ms"] is not None else None
    out = [("TEMP", f"{t:.0f}{unit}"[-4:], False)]
    if d["humidity"] is not None:
        out.append(("HUM", f"{d['humidity']:.0f}H", False))
    lite = is_lite(d)
    if not lite:
        out.append(("WIND", fmt_num(wind), True))
        out.append(("GUST", fmt_num(gust), True))
    if d["pressure_sl_hpa"] is not None:
        out.append(("PRES", f"{d['pressure_sl_hpa']:.0f}", False))
    if lite and d.get("battery_v") is not None:
        pct = d.get("battery_pct")
        out.append(("BATT", f"{pct:.0f}%"[-4:] if pct is not None else f"{d['battery_v']:.1f}V", False))
    if inside_c is not None:
        it = c_to_f(inside_c) if fahrenheit else inside_c
        out.append(("IN T", f"{it:.0f}{unit}"[-4:], False))
    word = forecast_word(fc)
    if word:
        out.append(("FCST", word, False))
        nx = (fc or {}).get("next12") or {}
        if nx.get("pop") is not None:
            out.append(("PCPN", f"{nx['pop']}%", False))
    if fc and any(a["warning"] for a in fc["alerts"]):
        out.insert(0, ("ALRT", "WARN", False))
    return out


def temp_colour(temp_f: float):
    """Blue below 20°F, through green, to red above 90°F."""
    x = max(0.0, min(1.0, (temp_f - 20) / 70))
    if x < 0.5:
        return 0, int(255 * x * 2), int(255 * (1 - x * 2))
    return int(255 * (x - 0.5) * 2), int(255 * (1 - (x - 0.5) * 2)), 0


def current_level(settings, now: datetime, manual: int, wake_until: float, t: float) -> str:
    """'normal', 'dim' or 'off'. A button-C wake beats the schedule; the schedule
    beats the daytime manual choice."""
    if t < wake_until:
        return "normal"
    sched = scheduled_level(settings, now)
    if sched != "normal":
        return sched
    return MANUAL_LEVELS[manual]


class Display:
    def __init__(self, cfg: DisplayConfig, store: SettingsStore):
        import rainbowhat as rh  # needs I2C + GPIO; imported only on the device
        self.rh = rh
        self.cfg = cfg
        self.store = store
        self.settings = store.load()
        self.lock = threading.Lock()
        self.data: dict | None = None
        self.rx = 0.0
        self.page = 0
        self.pinned = False
        self.units = self.settings.units
        self.fahrenheit = self.units == "imperial"
        self.bright = 0           # daytime manual level (index into MANUAL_LEVELS)
        self.wake_until = 0.0
        self.text_level: int | None = None
        self.last_alert = 0.0
        self.forecast: dict | None = None
        self.warned: set[str] = set()

        rh.touch.A.press()(self._press_a)
        rh.touch.B.press()(self._press_b)
        rh.touch.C.press()(self._press_c)

    # Button handlers run on RPi.GPIO's callback thread.
    def _press_a(self, *_):
        with self.lock:
            self.pinned = not self.pinned

    def _press_b(self, *_):
        with self.lock:
            self.fahrenheit = not self.fahrenheit

    def _press_c(self, *_):
        with self.lock:
            s = self.settings
            if scheduled_level(s, datetime.now()) != "normal":
                self.wake_until = time.time() + s.wake_seconds   # night: wake for a while
            else:
                self.bright = (self.bright + 1) % len(MANUAL_LEVELS)

    # MQTT callbacks run on paho's network thread.
    def on_connect(self, client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            log.warning("MQTT connect refused: %s", reason_code)
            return
        client.subscribe([(self.cfg.mqtt.topic, 1), (f"{self.cfg.mqtt.topic}/forecast", 1)])

    def on_message(self, client, userdata, msg):
        if msg.topic.endswith("/forecast"):
            fc = sanitize_forecast(msg.payload)
            if fc is None:
                log.warning("ignored invalid forecast message")
                return
            with self.lock:
                self.forecast = fc
            self._maybe_warn(fc)
            return
        d = sanitize(msg.payload)
        if d is None:
            log.warning("ignored invalid message on %s", msg.topic)
            return
        with self.lock:
            self.data = d
            self.rx = time.time()
        self._maybe_alert(d)

    def _maybe_alert(self, d: dict):
        s = self.settings
        if not s.buzzer or in_quiet_hours(datetime.now().hour, s.quiet_start, s.quiet_end):
            return
        with self.lock:
            if time.time() - self.last_alert < 1800:
                return
            gust_mph = ms_to_mph(d["gust_ms"]) if d["gust_ms"] is not None else 0
            if gust_mph < s.gust_alert_mph and c_to_f(d["temp_c"]) > s.frost_alert_f:
                return
            self.last_alert = time.time()
        for _ in range(3):
            self.rh.buzzer.midi_note(84, 0.15)
            time.sleep(0.3)

    def _maybe_warn(self, fc: dict):
        """Two-tone alarm once per new NWS warning."""
        new = [a for a in fc["alerts"] if a["warning"] and a["id"] not in self.warned]
        with self.lock:
            self.warned = {a["id"] for a in fc["alerts"]} | {a["id"] for a in new}
        if not new:
            return
        log.info("new weather warning: %s", ", ".join(a["event"] for a in new))
        s = self.settings
        quiet = in_quiet_hours(datetime.now().hour, s.quiet_start, s.quiet_end)
        extreme = any(a["severity"] == "Extreme" for a in new)
        if (not s.buzzer and not extreme) or (quiet and not extreme):
            return
        for _ in range(3):
            self.rh.buzzer.midi_note(88, 0.25)
            time.sleep(0.3)
            self.rh.buzzer.midi_note(81, 0.25)
            time.sleep(0.3)

    def set_text_level(self, level: int):
        if level == self.text_level:
            return
        try:
            self.rh.display.set_brightness(level)
        except (AttributeError, OSError) as e:
            log.debug("couldn't set the display brightness: %s", e)
        self.text_level = level

    def show(self, text: str, numeric: bool = False):
        disp = self.rh.display
        disp.clear()
        if numeric:
            disp.print_number_str(text)  # renders "." as a decimal point
        else:
            disp.print_str(text[:4])
        disp.show()

    def leds(self, d, stale: bool, bright: float, warning: bool = False):
        rb = self.rh.rainbow
        if bright == 0:
            rb.clear()
        elif d is None or stale:
            rb.clear()
            rb.set_pixel(3, 255, 0, 0, brightness=bright)
        else:
            r, g, b = temp_colour(c_to_f(d["temp_c"]))
            rb.set_all(r, g, b, brightness=bright)
            if warning:  # last LED blinks red while an NWS warning is active
                on = int(time.time()) % 2 == 0
                rb.set_pixel(0, 255 if on else 0, 0, 0, brightness=max(bright, 0.05))
        rb.show()

    def run(self):
        rh = self.rh
        self.show("WAIT")
        while True:
            s = self.store.load()
            with self.lock:
                if s.units != self.units:      # units changed on the settings page
                    self.units, self.fahrenheit = s.units, s.units == "imperial"
                self.settings = s
                level = current_level(s, datetime.now(), self.bright, self.wake_until, time.time())
                d = self.data
                limit = self.cfg.stale_seconds
                if d is not None and is_lite(d):
                    limit = max(limit, LITE_STALE_SECONDS)   # Lite node reports every ~5 min
                stale = d is not None and time.time() - self.rx > limit
                fahrenheit, pinned = self.fahrenheit, self.pinned
                fc = self.forecast
            idx = level_index(s, level)
            bright = LED_LEVELS[idx]
            self.set_text_level(TEXT_LEVELS[idx])
            warning = bool(fc and any(a["warning"] for a in fc["alerts"]))
            self.leds(d, stale, bright, warning)
            if bright == 0:
                rh.display.clear()
                rh.display.show()
                time.sleep(1)
                continue
            if d is None:
                self.show("WAIT")
                time.sleep(1)
                continue
            if stale:
                self.show("OLD")
                time.sleep(2)
            try:
                inside = rh.weather.temperature()
            except OSError:
                inside = None
            ps = pages(d, fahrenheit, inside, fc)
            with self.lock:
                label, text, numeric = ps[self.page % len(ps)]
            if not pinned:
                self.show(label)
                time.sleep(1)
            self.show(text, numeric)
            time.sleep(s.page_seconds)
            if not pinned:
                with self.lock:
                    self.page += 1

    def close(self):
        self.rh.display.clear()
        self.rh.display.show()
        self.rh.rainbow.clear()
        self.rh.rainbow.show()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    try:
        cfg = DisplayConfig.from_env()
    except ConfigError as e:
        log.error("configuration error: %s", e)
        raise SystemExit(2)

    from .mqttutil import make_client
    disp = Display(cfg, SettingsStore(Path(os.environ.get("STATE_DIR", "/var/lib/weather"))))
    client = make_client(cfg.mqtt, "display")
    client.on_connect = disp.on_connect
    client.on_message = disp.on_message
    client.connect_async(cfg.mqtt.host, cfg.mqtt.port, keepalive=60)
    client.loop_start()
    # systemd stops services with SIGTERM; exit cleanly so the display is cleared.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    try:
        disp.run()
    except KeyboardInterrupt:
        pass
    finally:
        client.loop_stop()
        disp.close()


if __name__ == "__main__":
    main()
