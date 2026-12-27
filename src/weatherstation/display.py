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

Station connection: the MQTT settings can be changed on the web page
(display_connection.py); the display reconnects by itself when they change.

Backup source: if the station sends nothing for the "use backup after" time, the
display shows Open-Meteo or NWS readings for the location set on the web page
(fallback.py). A "SRC WEB" page and a magenta left LED mean you're seeing backup
data. Station readings take over again as soon as they arrive. With "backup first"
the online source is shown normally (no SRC page) and the station is the
fallback; then the magenta LED means you're seeing station data. The display writes
what it's doing to display_status.json for the settings page.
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

from . import sdnotify
from .config import ConfigError, DisplayConfig
from .display_connection import ConnectionStore
from .location import LocationStore, LocationSync
from .vane import compass
from .display_settings import (
    LED_LEVELS,
    PAGES,
    TEXT_LEVELS,
    SettingsStore,
    in_quiet_hours,
    level_index,
    scheduled_level,
)

log = logging.getLogger("weather-display")

LITE_STALE_SECONDS = 900
STATUS_FILE = "display_status.json"
RUN_DIR = "/run/weather-display"   # in memory; weather-display.service makes it


def status_file(state_dir: Path) -> Path:
    """Where the settings page finds the display's status. It's rewritten every 10 s, so
    it lives in memory (/run) rather than wearing out the SD card; without that folder
    (not run by systemd) it's in the state folder."""
    live = Path(os.environ.get("DISPLAY_RUN_DIR", RUN_DIR)) / STATUS_FILE
    return live if live.parent.is_dir() else Path(state_dir) / STATUS_FILE


BACKUP_EVERY = 600         # seconds between backup-source fetches
BACKUP_RETRY = 120         # after a failed fetch
INDOOR_EVERY = 60          # seconds between indoor (BMP280) readings
BACKUP_MAX_AGE = 3600      # backup readings older than this aren't shown
BACKUP_FIRST_MAX_AGE = 1500  # ...or this, when the backup is the main source
STATION_FORECAST_AGE = 2 * 3600
MANUAL_LEVELS = ("normal", "dim", "off")   # what button C steps through in the daytime
# Accepted range for each field; anything else is dropped as invalid.
LIMITS = {
    "temp_c": (-80, 70), "humidity": (0, 100), "pressure_sl_hpa": (800, 1100),
    "wind_ms": (0, 120), "gust_ms": (0, 120),
    "cpu_temp_c": (-40, 120),     # only sent by a full station (its Pi)
    "battery_v": (0, 6),          # only sent by a Lite node
    "battery_pct": (0, 100),
    "wind_dir_deg": (0, 360),     # only with a wind vane fitted
}
CALM_MPH = 1.0                # below this the wind LEDs show calm
MPH_PER_LED = 5.0             # wind LEDs: one per 5 mph, all 7 from 31 mph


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


def taken_at(msg, now: float) -> float:
    """When a message's reading was taken. On connecting, the broker hands over the last
    one it kept, which can be hours old: that counts from its own time stamp, so an old
    reading isn't shown as the weather now. Live messages count from now."""
    if not getattr(msg, "retain", False):
        return now
    try:
        ts = json.loads(msg.payload).get("ts")
    except (ValueError, AttributeError):
        return now
    ok = isinstance(ts, (int, float)) and not isinstance(ts, bool) and 0 < ts < now
    return float(ts) if ok else now


def whole(v: float) -> str:
    """A whole number as text, without "-0"."""
    out = f"{v:.0f}"
    return "0" if out == "-0" else out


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


PAGE_IDS = {"TEMP": "temp", "HUM": "humidity", "WIND": "wind", "GUST": "gust", "PRES": "pressure",
            "BATT": "battery", "IN T": "inside", "FCST": "forecast", "PCPN": "precip", "DIR": "dir"}


def pages(d: dict, fahrenheit: bool, inside_c: float | None, fc: dict | None = None,
          show=tuple(PAGES), backup: bool = False, direction: float | None = None):
    """(label, text, numeric) tuples sized for the 4-character display, limited to
    the readings in `show`. An NWS warning and backup data get a page of their own."""
    t = c_to_f(d["temp_c"]) if fahrenheit else d["temp_c"]
    unit = "F" if fahrenheit else "C"
    conv = ms_to_mph if fahrenheit else (lambda x: x)
    wind = conv(d["wind_ms"]) if d["wind_ms"] is not None else None
    gust = conv(d["gust_ms"]) if d["gust_ms"] is not None else None
    out = [("TEMP", f"{whole(t)}{unit}"[-4:], False)]
    if d["humidity"] is not None:
        out.append(("HUM", f"{d['humidity']:.0f}H", False))
    lite = is_lite(d)
    if not lite:
        out.append(("WIND", fmt_num(wind), True))
        out.append(("GUST", fmt_num(gust), True))
        if direction is not None:
            out.append(("DIR", compass(direction), False))
    if d["pressure_sl_hpa"] is not None:
        out.append(("PRES", f"{d['pressure_sl_hpa']:.0f}", False))
    if lite and d.get("battery_v") is not None:
        pct = d.get("battery_pct")
        out.append(("BATT", f"{pct:.0f}%"[-4:] if pct is not None else f"{d['battery_v']:.1f}V", False))
    if inside_c is not None:
        it = c_to_f(inside_c) if fahrenheit else inside_c
        out.append(("IN T", f"{whole(it)}{unit}"[-4:], False))
    word = forecast_word(fc)
    if word:
        out.append(("FCST", word, False))
        nx = (fc or {}).get("next12") or {}
        if nx.get("pop") is not None:
            out.append(("PCPN", f"{nx['pop']}%", False))
    out = [p for p in out if PAGE_IDS[p[0]] in show] or out[:1]
    if backup:
        out.insert(0, ("SRC", "WEB", False))
    if fc and any(a["warning"] for a in fc["alerts"]):
        out.insert(0, ("ALRT", "WARN", False))
    return out


def quiet_for(now: float, station_rx: float, started: float) -> float:
    """Seconds since the station last sent a reading (or since start, if never)."""
    return now - (station_rx or started)


def needs_backup(s, now: float, station_rx: float, started: float) -> bool:
    """Whether to fetch from the backup source now."""
    if s.fallback == "off" or s.latitude is None or s.longitude is None:
        return False
    return s.backup_first or quiet_for(now, station_rx, started) > s.fallback_after * 60


def needs_direction(s, station: dict | None) -> bool:
    """Whether to fetch the backup source just for the wind direction: the DIR page
    is on and the station (with an anemometer) has no wind vane."""
    if s.fallback == "off" or s.latitude is None or s.longitude is None or "dir" not in s.pages:
        return False
    return station is not None and not is_lite(station) and station.get("wind_dir_deg") is None


def choose_source(s, now: float, station_rx: float, started: float, backup_rx: float) -> str:
    """'station', 'backup' or 'wait' (nothing to show yet)."""
    # As the main source, stop trusting it after a couple of missed fetches.
    max_age = BACKUP_FIRST_MAX_AGE if s.backup_first else BACKUP_MAX_AGE
    backup_ok = s.fallback != "off" and backup_rx and now - backup_rx <= max_age
    if s.backup_first and backup_ok:
        return "backup"
    if station_rx and (s.backup_first or not needs_backup(s, now, station_rx, started)):
        return "station"
    if backup_ok:
        return "backup"
    return "station" if station_rx else "wait"


def temp_colour(temp_f: float):
    """Blue below 20°F, through green, to red above 90°F."""
    x = max(0.0, min(1.0, (temp_f - 20) / 70))
    if x < 0.5:
        return 0, int(255 * x * 2), int(255 * (1 - x * 2))
    return int(255 * (x - 0.5) * 2), int(255 * (1 - (x - 0.5) * 2)), 0


def _scale(rgb, k: float):
    return tuple(int(c * k) for c in rgb)


def speed_colour(i: int):
    """Green at the first wind LED, through yellow, to red at the seventh."""
    x = i / 6
    if x < 0.5:
        return int(255 * x * 2), 255, 0
    return 255, int(255 * (1 - (x - 0.5) * 2)), 0


def speed_leds(ms: float) -> list:
    """Wind LEDs, listed left to right: one lit per 5 mph from the left, coloured
    green to red by position; calm is one dim green LED."""
    mph = ms_to_mph(ms)
    if mph < CALM_MPH:
        return [(0, 60, 0)] + [(0, 0, 0)] * 6
    lit = max(1, min(7, math.ceil(mph / MPH_PER_LED)))
    return [speed_colour(i) if i < lit else (0, 0, 0) for i in range(7)]


NORTHERLY = (0, 140, 255)     # wind from the northern half: blue
SOUTHERLY = (255, 110, 0)     # from the southern half: orange


def compass_leds(deg: float) -> list:
    """Direction the wind comes from, listed left to right as on a map with north
    up: west on the left, east on the right, one LED per 30 degrees. Blue for a
    northerly wind (NW-N-NE), orange for a southerly one (SW-S-SE)."""
    deg %= 360
    northerly = deg <= 90 or deg >= 270
    east = deg if deg <= 180 else deg - 360          # -180..180, east positive
    across = east if northerly else 180 - deg
    # across: -90 (west) .. 90 (east), measured from N (northerly) or S (southerly)
    across = max(-90.0, min(90.0, across))
    pos = 3 + round(across / 30)                      # 0 = left/west .. 6 = right/east
    colour = NORTHERLY if northerly else SOUTHERLY
    out = [(0, 0, 0)] * 7
    for i in (pos - 1, pos + 1):
        if 0 <= i < 7:
            out[i] = _scale(colour, 0.12)
    out[pos] = colour
    return out


def led_pattern(label: str, d: dict, fahrenheit: bool = True, inside_c: float | None = None,
                direction: float | None = None, backup: bool = False) -> list:
    """The 7 LED colours, left to right, for the page on the display: wind speed on
    WIND and GUST, wind direction on DIR, the indoor temperature on IN T, and the
    outdoor temperature everywhere else (with the leftmost LED magenta when the
    readings aren't from the usual source)."""
    if label == "WIND" and d.get("wind_ms") is not None:
        return speed_leds(d["wind_ms"])
    if label == "GUST" and d.get("gust_ms") is not None:
        return speed_leds(d["gust_ms"])
    if label == "DIR" and direction is not None:
        return compass_leds(direction)
    temp = inside_c if label == "IN T" and inside_c is not None else d["temp_c"]
    out = [temp_colour(c_to_f(temp))] * 7
    if backup:   # magenta never appears in the temperature colours
        out[0] = (255, 0, 255)
    return out


def current_level(settings, now: datetime, manual: int, wake_until: float, t: float) -> str:
    """'normal', 'dim' or 'off'. A button-C wake beats the schedule; the schedule
    beats the daytime manual choice."""
    if t < wake_until:
        return "normal"
    sched = scheduled_level(settings, now)
    if sched != "normal":
        return sched
    return MANUAL_LEVELS[manual]


class CommandByteBus:
    """Wraps the I2C bus the Rainbow HAT's 4-digit display uses. Its driver sends each
    command (oscillator on, blink, brightness) as a zero-length block write, which the
    I2C driver on newer kernels (Raspberry Pi OS Trixie) refuses with "[Errno 22]
    Invalid argument", so the display never started. A one-byte write puts the same
    bytes on the wire (address, then command), so those go out that way instead."""

    def __init__(self, bus):
        self._bus = bus

    def write_i2c_block_data(self, addr, cmd, data):
        if not data:
            return self._bus.write_byte(addr, cmd)
        return self._bus.write_i2c_block_data(addr, cmd, data)

    def __getattr__(self, name):
        return getattr(self._bus, name)


def fix_display_bus(rh) -> None:
    dev = getattr(getattr(rh, "display", None), "_device", None)
    if dev is not None and not isinstance(dev, CommandByteBus):
        rh.display._device = CommandByteBus(dev)


class Feed:
    """The readings side of every display: the station's MQTT messages, the backup
    source, which of them to show, and the NWS warning and gust/frost alarms. The
    screens (Rainbow HAT here, the others in panels.py) subclass it and draw."""

    def __init__(self, cfg: DisplayConfig, store: SettingsStore):
        self.cfg = cfg
        self.store = store
        self.topic = ""
        self.started = time.time()
        self.backup: dict | None = None      # reading from the backup source
        self.backup_fc: dict | None = None
        self.backup_rx = 0.0
        self.fc_rx = 0.0
        self.source = "wait"
        self.settings = store.load()
        self.lock = threading.Lock()
        self.data: dict | None = None
        self.rx = 0.0
        self.indoor: dict | None = None      # {"ts", "temp_c", "pressure_hpa"}, corrected
        self.page = 0
        self.pinned = False
        self.units = self.settings.units
        self.fahrenheit = self.units == "imperial"
        self.bright = 0           # daytime manual level (index into MANUAL_LEVELS)
        self.wake_until = 0.0
        self.last_alert = 0.0
        self.forecast: dict | None = None
        self.pico_ota: dict | None = None
        self.warned: dict[str, float] = {}   # warning id -> when first seen

    def beep(self, kind: str) -> None:
        """Sound an alarm: 'alert' (gust or frost) or 'warning' (NWS). Screens without
        a buzzer leave this alone; the warning still shows on screen."""

    def read_indoor(self) -> dict | None:
        """The screen's own temperature/pressure sensor, raw: {"temp_c", "pressure_hpa"}.
        Only the Rainbow HAT has one (a BMP280)."""
        return None

    def indoor_temp(self, now: float | None = None) -> float | None:
        """Current corrected indoor temperature, or None."""
        now = time.time() if now is None else now
        i = self.indoor
        return i["temp_c"] if i and i["temp_c"] is not None and now - i["ts"] <= 300 else None

    # Button actions shared by the screens that have buttons.
    def toggle_pin(self):
        with self.lock:
            self.pinned = not self.pinned

    def toggle_units(self):
        with self.lock:
            self.fahrenheit = not self.fahrenheit

    def wake_or_dim(self):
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
        client.subscribe([(self.topic, 1), (f"{self.topic}/forecast", 1),
                          (f"{self.topic}/pico-ota/status", 1)])

    def on_message(self, client, userdata, msg):
        if msg.topic == f"{self.topic}/pico-ota/status":
            from .pico_ota import sanitize_status
            status = sanitize_status(msg.payload)
            if status is None:
                log.warning("ignored invalid Pico firmware status")
                return
            with self.lock:
                self.pico_ota = status
            return
        if msg.topic.endswith("/forecast"):
            fc = sanitize_forecast(msg.payload)
            if fc is None:
                log.warning("ignored invalid forecast message")
                return
            now = time.time()
            when = taken_at(msg, now)
            with self.lock:
                self.forecast = fc
                self.fc_rx = when
            if now - when <= STATION_FORECAST_AGE:
                self._maybe_warn(fc)
            return
        d = sanitize(msg.payload)
        if d is None:
            log.warning("ignored invalid message on %s", msg.topic)
            return
        now = time.time()
        when = taken_at(msg, now)
        with self.lock:
            self.data = d
            self.rx = max(self.rx, when)
        if now - when <= LITE_STALE_SECONDS:
            self._maybe_alert(d)

    def _maybe_alert(self, d: dict):
        s = self.settings
        if not s.buzzer or in_quiet_hours(datetime.now(), s.quiet_start, s.quiet_end):
            return
        with self.lock:
            if time.time() - self.last_alert < 1800:
                return
            gust_mph = ms_to_mph(d["gust_ms"]) if d["gust_ms"] is not None else 0
            if gust_mph < s.gust_alert_mph and c_to_f(d["temp_c"]) > s.frost_alert_f:
                return
            self.last_alert = time.time()
        self.beep("alert")

    def _maybe_warn(self, fc: dict):
        """Alarm once per new NWS warning."""
        now = time.time()
        with self.lock:
            # Remember warnings for 2 days, so a switch between the station and the
            # backup source (which may not list the same alerts) doesn't sound one again.
            self.warned = {k: t for k, t in self.warned.items() if now - t < 2 * 86400}
            new = [a for a in fc["alerts"] if a["warning"] and a["id"] not in self.warned]
            for a in fc["alerts"]:
                self.warned.setdefault(a["id"], now)
        if not new:
            return
        log.info("new weather warning: %s", ", ".join(a["event"] for a in new))
        s = self.settings
        quiet = in_quiet_hours(datetime.now(), s.quiet_start, s.quiet_end)
        extreme = any(a["severity"] == "Extreme" for a in new)
        if (not s.buzzer and not extreme) or (quiet and not extreme):
            return
        self.beep("warning")

    def set_backup(self, reading: dict, fc: dict):
        """New data from the backup source (called by the Supervisor thread)."""
        with self.lock:
            self.backup, self.backup_fc, self.backup_rx = reading, fc, time.time()
            use_fc = time.time() - self.fc_rx > STATION_FORECAST_AGE
        if self.source == "backup":
            self._maybe_alert(reading)
            if use_fc:
                self._maybe_warn(fc)

    def wind_direction(self, d: dict | None, now: float | None = None) -> float | None:
        """Where the wind is from: the station's vane, else the backup source's
        reading when that is under an hour old."""
        if d is None:
            return None
        if d.get("wind_dir_deg") is not None:
            return d["wind_dir_deg"]
        now = time.time() if now is None else now
        with self.lock:
            b, rx = self.backup, self.backup_rx
        if b and rx and now - rx <= BACKUP_MAX_AGE:
            return b.get("wind_dir_deg")
        return None

    def snapshot(self, s, now: float):
        """What to show right now: (reading, forecast, stale, source)."""
        with self.lock:
            src = choose_source(s, now, self.rx, self.started, self.backup_rx)
            self.source = src
            if src == "backup":
                d = self.backup
                fresh_fc = self.forecast if now - self.fc_rx <= STATION_FORECAST_AGE else None
                return d, fresh_fc or self.backup_fc, False, src
            d = self.data
            limit = s.stale_minutes * 60
            if d is not None and is_lite(d):
                limit = max(limit, LITE_STALE_SECONDS)   # Lite node reports every ~5 min
            stale = d is not None and now - self.rx > limit
            return d, self.forecast, stale, src

    def tick(self, now: float | None = None):
        """Reload the settings and work out everything a screen needs this moment."""
        now = time.time() if now is None else now
        s = self.store.load()
        with self.lock:
            if s.units != self.units:      # units changed on the settings page
                self.units, self.fahrenheit = s.units, s.units == "imperial"
            self.settings = s
            level = current_level(s, datetime.now(), self.bright, self.wake_until, now)
            fahrenheit, pinned = self.fahrenheit, self.pinned
        d, fc, stale, src = self.snapshot(s, now)
        # Backup first only counts when there is a backup source to use.
        first = s.backup_first and s.fallback != "off" and s.latitude is not None
        return dict(settings=s, level=level, idx=level_index(s, level), fahrenheit=fahrenheit,
                    pinned=pinned, reading=d, forecast=fc, stale=stale, source=src,
                    direction=self.wind_direction(d, now) if "dir" in s.pages else None,
                    first=first, not_usual=(src == "backup") != first and d is not None,
                    updated=(self.backup_rx if src == "backup" else self.rx) or None,
                    warning=bool(fc and any(a["warning"] for a in fc["alerts"])))

    def run(self):
        raise NotImplementedError

    def close(self):
        pass


class Display(Feed):
    """The Pimoroni Rainbow HAT: 4-character display, 7 LEDs, buzzer, A/B/C pads."""

    def __init__(self, cfg: DisplayConfig, store: SettingsStore, rh=None):
        if rh is None:
            import rainbowhat as rh  # needs I2C + GPIO; imported only on the device
            fix_display_bus(rh)
        super().__init__(cfg, store)
        self.rh = rh
        self.text_level: int | None = None
        self.buttons = self._setup_buttons(rh)
        self.leds_ok = True

    def _setup_buttons(self, rh) -> bool:
        """Wire up the A/B/C touch pads. If the GPIO library can't watch the pins
        (RPi.GPIO on a newer kernel: "Failed to add edge detection"), carry on without
        the buttons rather than crash: the readings matter more. rpi-lgpio fixes it."""
        try:
            rh.touch.A.press()(self._press_a)
            rh.touch.B.press()(self._press_b)
            rh.touch.C.press()(self._press_c)
            return True
        except (RuntimeError, OSError) as e:
            log.error("touch pads disabled: %s. The GPIO library can't watch the pins on this "
                      "kernel; install python3-rpi-lgpio (sudo ./install.sh --upgrade does).", e)
            return False

    # Button handlers run on RPi.GPIO's callback thread.
    def _press_a(self, *_):
        self.toggle_pin()

    def _press_b(self, *_):
        self.toggle_units()

    def _press_c(self, *_):
        self.wake_or_dim()

    def read_indoor(self) -> dict | None:
        """The HAT's BMP280. Its library reads the result a byte at a time, so a reading
        can now and then mix two measurements: take the middle of three."""
        from .indoor import median3
        temps, pressures = [], []
        for _ in range(3):
            try:
                temps.append(self.rh.weather.temperature())
                pressures.append(self.rh.weather.pressure())
            except (OSError, ValueError):
                temps.append(None)
                pressures.append(None)
            time.sleep(0.05)
        t, p = median3(temps), median3(pressures)
        return None if t is None and p is None else {"temp_c": t, "pressure_hpa": p}

    def beep(self, kind: str) -> None:
        notes = ((84, 0.15),) if kind == "alert" else ((88, 0.25), (81, 0.25))
        for _ in range(3):
            for note, secs in notes:
                self.rh.buzzer.midi_note(note, secs)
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

    def leds(self, pattern: list | None, bright: float, warning: bool = False):
        """Set the 7 LEDs to `pattern` (left to right; None = no reading). If they
        can't be driven, say why once and carry on without them: the readings
        matter more than the LEDs."""
        if not getattr(self, "leds_ok", True):
            return
        try:
            self._leds(pattern, bright, warning)
        except Exception as e:   # noqa: BLE001 - lgpio.error isn't an OSError
            self.leds_ok = False
            self._forget_led_exit()
            spi = os.path.exists("/dev/spidev0.0")
            log.error("can't drive the Rainbow HAT's LEDs (%s); carrying on without them.%s", e,
                      " SPI is on, and its driver holds GPIO 8, 10 and 11, which the LEDs use:"
                      " turn it off with 'sudo raspi-config nonint do_spi 1' and reboot"
                      " (sudo ./install.sh --upgrade does this)." if spi else "")

    def _forget_led_exit(self):
        """The LED library blanks the LEDs when Python exits; with the pins unusable that
        only prints another traceback, so drop it."""
        import atexit
        mod = sys.modules.get("rainbowhat.apa102")
        if mod is not None and hasattr(mod, "_exit"):
            atexit.unregister(mod._exit)

    def _leds(self, pattern: list | None, bright: float, warning: bool):
        rb = self.rh.rainbow
        rb.clear()
        if bright == 0:
            pass
        elif pattern is None:          # no reading, or an old one: middle LED red
            rb.set_pixel(3, 255, 0, 0, brightness=bright)
        else:
            for i, (r, g, b) in enumerate(pattern):   # pixel 6 is the leftmost
                rb.set_pixel(6 - i, r, g, b, brightness=bright)
            if warning:  # rightmost LED blinks red while an NWS warning is active
                on = int(time.time()) % 2 == 0
                rb.set_pixel(0, 255 if on else 0, 0, 0, brightness=max(bright, LED_LEVELS[1]))
        rb.show()

    def hold(self, seconds: float, pattern: list | None = None, bright: float = 0, warning: bool = False):
        """Leave the page up for `seconds`, blinking the warning LED meanwhile. (Drawn once
        a page, it could stay on, or off, for minutes: the pages take whole seconds.)"""
        for _ in range(max(1, round(seconds * 2))):
            if warning and pattern is not None:
                self.leds(pattern, bright, True)
            time.sleep(0.5)

    def run(self):
        """Show the pages for ever. The display can miss a write now and then (a bad
        contact, electrical noise): carry on, and only give up if it keeps happening."""
        errors = 0
        while True:
            try:
                self.show("WAIT")
                while True:
                    self.cycle()
                    errors = 0
            except OSError as e:
                errors += 1
                if errors >= 10:
                    raise
                log.warning("the HAT's display didn't answer (%s); trying again", e)
                time.sleep(3)

    def cycle(self):
        """One page: work out what to show, show it, wait."""
        rh = self.rh
        sdnotify.alive()
        f = self.tick()
        s, d, fc, stale = f["settings"], f["reading"], f["forecast"], f["stale"]
        bright = LED_LEVELS[f["idx"]]
        self.set_text_level(TEXT_LEVELS[f["idx"]])
        if d is None or stale or bright == 0:
            self.leds(None, bright, f["warning"])
        if bright == 0:
            rh.display.clear()
            rh.display.show()
            time.sleep(1)
            return
        if d is None:
            self.show("WAIT")
            time.sleep(1)
            return
        if stale:
            self.show("OLD")
            time.sleep(2)
        inside = self.indoor_temp() if "inside" in s.pages else None
        backup_page = f["source"] == "backup" and not f["first"]
        ps = pages(d, f["fahrenheit"], inside, fc, s.pages, backup_page, f["direction"])
        with self.lock:
            label, text, numeric = ps[self.page % len(ps)]
        pattern = None
        if not stale:   # the LEDs follow the page: speed, direction or temperature
            pattern = led_pattern(label, d, f["fahrenheit"], inside, f["direction"], f["not_usual"])
            self.leds(pattern, bright, f["warning"])
        if not f["pinned"]:
            self.show(label)
            self.hold(1, pattern, bright, f["warning"])
        self.show(text, numeric)
        self.hold(s.page_seconds, pattern, bright, f["warning"])
        if not f["pinned"]:
            with self.lock:
                self.page += 1

    def close(self):
        """Blank the display and LEDs on the way out. Never raises: an error here
        would hide whatever made the program stop."""
        parts = (self.rh.display, self.rh.rainbow) if getattr(self, "leds_ok", True) else (self.rh.display,)
        for part in parts:
            try:
                part.clear()
                part.show()
            except Exception as e:   # noqa: BLE001
                log.warning("couldn't blank the HAT on exit: %s", e)


class Supervisor(threading.Thread):
    """Keeps the MQTT link matching the saved connection settings, fetches the
    backup source when the station is quiet, and writes display_status.json."""

    def __init__(self, disp: Feed, conn: ConnectionStore, state_dir: Path):
        super().__init__(name="supervisor", daemon=True)
        self.disp, self.conn = disp, conn
        self.status_path = status_file(state_dir)
        self.client = None
        self.version = None
        self.link = {"host": "", "topic": "", "connected": False, "error": "", "since": None}
        self.bk = {"provider": "", "place": "", "updated": None, "error": "", "next": 0.0, "key": None}
        self.cache: dict = {}
        self.location = LocationStore(state_dir)
        self.sync: LocationSync | None = None
        self.indoor_next = 0.0
        self.indoor_sent: float | None = None
        self.gen = 0          # bumped on each reconnect; callbacks from older clients are ignored
        self.stop = threading.Event()

    # ---- MQTT link -----------------------------------------------------------------
    def _on_connect(self, client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            self.link.update(connected=False, error=f"the station refused the login ({reason_code})")
        else:
            self.link.update(connected=True, error="", since=time.time())
            if self.sync is not None:
                self.sync.on_connect(client)
        self.disp.on_connect(client, userdata, flags, reason_code, properties)

    def _on_message(self, client, userdata, msg):
        if self.sync is not None and msg.topic == self.sync.topic:
            self.sync.on_message(bytes(msg.payload))
        else:
            self.disp.on_message(client, userdata, msg)

    def _share_location(self):
        if self.sync is not None and self.client is not None:
            self.sync.tick(self.client)

    def _on_disconnect(self, client, userdata, flags, reason_code, properties):
        self.link["connected"] = False
        if reason_code.is_failure and not self.link["error"]:
            self.link["error"] = f"disconnected ({reason_code})"

    def _on_connect_fail(self, client, userdata):
        self.link.update(connected=False, error="can't reach the station (check the host, port and TLS)")

    def stop_link(self):
        if self.client is not None:
            try:
                self.client.disconnect()
                self.client.loop_stop()
            except Exception as e:
                log.debug("stopping the MQTT client: %s", e)
            self.client = None

    def check_link(self):
        version = self.conn.version()
        if version == self.version:
            return
        self.version = version
        self.stop_link()
        cfg = self.conn.load()
        self.disp.topic = cfg.topic
        self.sync = LocationSync(self.location, cfg.topic)
        self.link = {"host": cfg.host, "topic": cfg.topic, "connected": False, "error": "", "since": None}
        if not cfg.enabled:
            self.link["error"] = "no station set"
            return
        log.info("connecting to the station at %s:%d (topic %s)", cfg.host, cfg.port, cfg.topic)
        self.gen += 1
        gen = self.gen

        try:
            from .mqttutil import make_client, safe

            def current(fn):
                return safe(lambda *a: fn(*a) if gen == self.gen else None)

            client = make_client(cfg, "display")
            client.on_connect = current(self._on_connect)
            client.on_disconnect = current(self._on_disconnect)
            client.on_connect_fail = current(self._on_connect_fail)
            client.on_message = current(self._on_message)
            client.connect_async(cfg.host, cfg.port, keepalive=60)
            client.loop_start()
            self.client = client
        except Exception as e:
            log.warning("can't start the MQTT connection: %s", e)
            self.link["error"] = f"can't start the connection: {str(e)[:120]}"

    # ---- backup source -------------------------------------------------------------
    def check_backup(self, now: float):
        from . import fallback
        d, s = self.disp, self.disp.store.load()
        key = (s.fallback, s.latitude, s.longitude)
        if key != self.bk["key"]:          # source or location changed: fetch afresh
            self.bk.update(key=key, next=0.0, error="", updated=None)
            with d.lock:
                d.backup_rx = 0.0
        self.bk["provider"], self.bk["place"] = fallback.NAMES.get(s.fallback, ""), s.place
        if s.fallback != "off" and (s.latitude is None or s.longitude is None):
            self.bk["error"] = "set a location to use it"
            return
        if now < self.bk["next"]:
            return
        if not needs_backup(s, now, d.rx, d.started) and not needs_direction(s, d.data):
            return
        try:
            reading, fc = fallback.fetch(s.fallback, s.latitude, s.longitude, self.cache)
            d.set_backup(reading, fc)
            self.bk.update(updated=now, error="", next=now + BACKUP_EVERY)
            log.info("backup readings from %s", self.bk["provider"])
        except (fallback.BackupError, OSError, ValueError) as e:
            self.bk.update(error=str(e)[:160], next=now + BACKUP_RETRY)
            log.warning("backup source %s: %s", self.bk["provider"], e)
        except Exception:      # a reply of an unexpected shape; without a wait it would ask every 3 s
            self.bk.update(error="sent a reply that couldn't be read", next=now + BACKUP_RETRY)
            log.exception("backup source %s", self.bk["provider"])

    # ---- indoor sensor (Rainbow HAT BMP280) ------------------------------------------
    def check_indoor(self, now: float):
        """Once a minute: read the screen's own sensor, correct the temperature, keep it
        for the inside page, and send it to the station to be logged."""
        if now < self.indoor_next:
            return
        self.indoor_next = now + INDOOR_EVERY
        d = self.disp
        raw = d.read_indoor()
        if raw is None:
            return
        s = d.store.load()
        t, p = raw.get("temp_c"), raw.get("pressure_hpa")
        reading = {"temp_c": None if t is None else round(t + s.indoor_offset_c, 2),
                   "pressure_hpa": None if p is None else round(p, 2)}
        d.indoor = {"ts": now, **reading, "raw_temp_c": None if t is None else round(t, 2)}
        if s.indoor_send and self.client is not None and self.link["connected"] and d.topic:
            self.client.publish(f"{d.topic}/indoor", json.dumps(reading), qos=1, retain=True)
            self.indoor_sent = now

    def write_status(self, now: float):
        from .auth import _write_private
        d = self.disp
        try:
            from .panels import view
            from .fallback import NAMES
            shown = view(d.tick(now), NAMES.get(d.settings.fallback, ""))
        except Exception as e:   # noqa: BLE001 - the status matters more than the view
            log.debug("couldn't build the view: %s", e)
            shown = None
        ind = getattr(d, "indoor", None)
        with d.lock:
            feed = getattr(d, "pico_ota", None)
            pico_ota = feed.copy() if feed else None
        status = {"ts": int(now), "source": d.source, "view": shown,
                  "display_type": d.cfg.display_type,
                  "screen_error": getattr(d, "screen_error", "") or "",
                  "station": {**self.link, "last_message": int(d.rx) if d.rx else None},
                  "backup": {k: self.bk[k] for k in ("provider", "place", "updated", "error")},
                  "backup_active": d.source == "backup",
                  "pico_ota": pico_ota,
                  "indoor": ({**ind, "sent": int(self.indoor_sent) if self.indoor_sent else None}
                             if ind else None)}
        try:
            _write_private(self.status_path, json.dumps(status).encode())
        except OSError as e:
            log.debug("couldn't write %s: %s", self.status_path, e)

    def run(self):
        last_status = 0.0
        while not self.stop.is_set():
            now = time.time()
            # Each job on its own: an error in one must not stop the others (above
            # all the status file, which is how the settings page knows we're alive).
            for job in (self.check_link, self._share_location, lambda: self.check_backup(now), lambda: self.check_indoor(now)):
                try:
                    job()
                except Exception:
                    log.exception("supervisor error")
            if now - last_status >= 10:
                try:
                    self.write_status(now)
                    last_status = now
                except Exception:
                    log.exception("couldn't write the status file")
            self.stop.wait(3)
        self.stop_link()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    try:
        cfg = DisplayConfig.from_env()
    except ConfigError as e:
        log.error("configuration error: %s", e)
        raise SystemExit(2)

    state_dir = Path(os.environ.get("STATE_DIR", "/var/lib/weather"))
    from .panels import make_display
    log.info("display type: %s", cfg.display_type)
    disp = make_display(cfg, SettingsStore(state_dir))
    # Only a display-only Pi has connection settings on its web page; a Lite station's
    # own display always uses the installer's (the broker on this Pi).
    display_only = os.environ.get("ROLE", "station").strip() == "display"
    sup = Supervisor(disp, ConnectionStore(state_dir, overrides=display_only), state_dir)
    sup.start()
    # systemd stops services with SIGTERM; exit cleanly so the display is cleared.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    try:
        disp.run()
    except KeyboardInterrupt:
        pass
    finally:
        sup.stop.set()
        sup.stop_link()
        disp.close()


if __name__ == "__main__":
    main()
