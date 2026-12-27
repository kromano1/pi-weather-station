"""Rainbow HAT display settings, edited on the web page and read live by the display.

Stored as JSON in STATE_DIR (display_settings.json, owner-only). Anything not saved
yet falls back to the installer's values in /etc/weather/weather.conf, so the quiet
hours you already set stay in force until you change them on the page.

Night schedule: during quiet hours the display does NIGHT_MODE (off, dim, or
normal), and for DIM_BEFORE minutes before quiet hours start it's dimmed. Button C
wakes it at normal brightness for WAKE_SECONDS.

Readings: PAGES picks which readings the display cycles through. Data older than
STALE_MINUTES shows "OLD". Backup source: when the station has sent nothing for
FALLBACK_AFTER minutes, the display shows readings for LATITUDE/LONGITUDE from
Open-Meteo (free, worldwide) or the US National Weather Service instead. With
BACKUP_FIRST it's the other way round: the online source is shown normally and the
station only when the online source can't be reached.

Indoor sensor (Rainbow HAT only): the HAT's BMP280 is read once a minute, corrected
by INDOOR_OFFSET_C (it sits just above the Pi Zero and reads warm), shown on the
"inside" page and, with INDOOR_SEND, sent to the station to be logged.
"""
from __future__ import annotations

import json
import logging
import os
import tempfile
from dataclasses import asdict, dataclass, replace
from datetime import datetime
from pathlib import Path

from .config import clock
from .location import LocationStore

log = logging.getLogger("weather-display")

FILENAME = "display_settings.json"
NIGHT_MODES = ("off", "dim", "normal")
# Text (HT16K33, 0-15) and LED brightness for each of the 5 levels.
TEXT_LEVELS = (0, 1, 4, 8, 15)
# The APA102 LEDs have 32 brightness steps (0-31); the Rainbow HAT library turns a 0-1
# value into a step with int(31 * value), dropping the fraction. So each level is a
# whole step (+0.5 so rounding can't drop it a step), doubling each time:
# lowest 1, low 2, medium 4, high 8. (The old 0.02 came out as step 0: off.)
LED_STEPS = (0, 1, 2, 4, 8)
LED_LEVELS = tuple(0.0 if n == 0 else (n + 0.5) / 31 for n in LED_STEPS)
LEVEL_NAMES = ("off", "lowest", "low", "medium", "high")
# Readings the display can show, in display order.
PAGES = {
    "temp": "Temperature", "humidity": "Humidity", "wind": "Wind", "gust": "Gusts",
    "pressure": "Pressure", "battery": "Lite node battery", "inside": "Indoor temperature (HAT sensor)",
    "forecast": "Forecast word (RAIN, SNOW, DRY...)", "precip": "Chance of precipitation",
    "dir": "Wind direction (wind vane, or online)",
}
NEW_PAGES = ("dir",)   # added after settings files without "pages_known" were written
FALLBACKS = ("off", "open-meteo", "nws")


@dataclass(frozen=True)
class DisplaySettings:
    units: str = "imperial"           # imperial / metric
    brightness: int = 3               # 1-4, daytime level (index into TEXT_LEVELS)
    dim_brightness: int = 1           # 1-4, used for "dim"
    quiet_start: str = "22:00"        # time of day; files from before 2.0.14 have a whole hour
    quiet_end: str = "07:00"          # (same as start = no quiet hours)
    night_mode: str = "off"           # during quiet hours: off / dim / normal
    dim_before: int = 60              # minutes dimmed before quiet hours (0-240)
    wake_seconds: int = 60            # button C wakes it for this long (10-600)
    page_seconds: int = 4             # seconds per reading (2-15)
    buzzer: bool = True               # gust/frost beeps and NWS warning alarms
    gust_alert_mph: float = 40.0
    frost_alert_f: float = 32.0
    pages: tuple = tuple(PAGES)       # readings to show
    pages_known: tuple = tuple(PAGES)  # readings offered when these settings were saved:
                                      # newer ones start shown, so a new page appears
    stale_minutes: int = 5            # older data shows "OLD"
    fallback: str = "open-meteo"      # backup source when the station is quiet
    fallback_after: int = 10          # minutes without station data before using it
    backup_first: bool = False        # show the backup source normally; the station only if it fails
    latitude: float | None = None     # backup source location
    longitude: float | None = None
    place: str = ""                   # name shown for that location
    indoor_send: bool = True          # send the HAT's BMP280 readings to the station
    indoor_offset_c: float = 0.0      # added to the BMP280's temperature (it reads warm)


# name: (type, min, max) for numbers; tuple of choices for strings
_RULES = {
    "units": ("imperial", "metric"),
    "brightness": (int, 1, 4),
    "dim_brightness": (int, 1, 4),
    "quiet_start": ("clock",),
    "quiet_end": ("clock",),
    "night_mode": NIGHT_MODES,
    "dim_before": (int, 0, 240),
    "wake_seconds": (int, 10, 600),
    "page_seconds": (int, 2, 15),
    "buzzer": (bool,),
    "gust_alert_mph": (float, 1.0, 200.0),
    "frost_alert_f": (float, -60.0, 60.0),
    "pages": ("pages",),
    "pages_known": ("pages",),
    "stale_minutes": (int, 1, 1440),
    "fallback": FALLBACKS,
    "fallback_after": (int, 1, 1440),
    "backup_first": (bool,),
    "latitude": ("optional", -90.0, 90.0),
    "longitude": ("optional", -180.0, 180.0),
    "place": ("text", 60),
    "indoor_send": (bool,),
    "indoor_offset_c": (float, float("-inf"), float("inf")),   # any finite number
}


def clean_text(v, limit: int) -> str:
    if not isinstance(v, str):
        raise ValueError
    text = " ".join("".join(ch for ch in v if ch.isprintable()).split())
    if len(text) > limit:
        raise ValueError
    return text


def validate(raw: dict) -> tuple[dict, list[str]]:
    """Whitelist and range-check a dict of settings. Returns (clean, errors)."""
    clean, errors = {}, []
    for name, rule in _RULES.items():
        if name not in raw:
            continue
        v = raw[name]
        try:
            if rule == ("pages",):
                if not isinstance(v, (list, tuple)) or not all(isinstance(x, str) for x in v):
                    raise ValueError
                clean[name] = tuple(k for k in PAGES if k in v)
                if not clean[name]:
                    del clean[name]
                    raise ValueError   # at least one reading
            elif rule[0] == "text":
                clean[name] = clean_text(v, rule[1])
            elif rule[0] == "optional" and (v is None or (isinstance(v, str) and not v.strip())):
                clean[name] = None
            elif rule == ("clock",):
                clean[name] = clock(v)
            elif rule == (bool,):
                if isinstance(v, str):
                    v = v.lower() in ("1", "true", "on", "yes")
                clean[name] = bool(v)
            elif isinstance(rule[0], str) and rule[0] != "optional":
                v = str(v).strip().lower()
                if v not in rule:
                    raise ValueError
                clean[name] = v
            else:
                typ, lo, hi = rule
                typ = float if typ == "optional" else typ
                if isinstance(v, bool):
                    raise ValueError
                f = float(v)
                if f != f or f in (float("inf"), float("-inf")):
                    raise ValueError
                if typ is int and f != int(f):
                    raise ValueError
                n = int(f) if typ is int else f
                if not lo <= n <= hi:
                    raise ValueError
                clean[name] = round(n, 4) if rule[0] == "optional" else n
        except (TypeError, ValueError):
            errors.append(name)
    return clean, errors


def defaults_from_env(env=os.environ) -> DisplaySettings:
    """The installer's values (weather.conf); invalid or missing ones use the defaults."""
    raw = {
        "units": env.get("UNITS"), "quiet_start": env.get("QUIET_START"),
        "quiet_end": env.get("QUIET_END"), "gust_alert_mph": env.get("GUST_ALERT_MPH"),
        "frost_alert_f": env.get("FROST_ALERT_F"),
        "latitude": env.get("STATION_LAT"), "longitude": env.get("STATION_LON"),
    }
    try:
        raw["stale_minutes"] = max(1, round(int(env.get("STALE_SECONDS", "300")) / 60))
    except ValueError:
        pass
    clean, _ = validate({k: v for k, v in raw.items() if v not in (None, "")})
    return replace(DisplaySettings(), **clean)


class SettingsStore:
    def __init__(self, state_dir: Path, defaults: DisplaySettings | None = None):
        self.path = Path(state_dir) / FILENAME
        self.defaults = defaults or defaults_from_env()
        self._mtime: float | None = None
        self._cached = self.defaults
        self.location = LocationStore(state_dir)

    def load(self) -> DisplaySettings:
        """Current settings, with the shared location (Settings > Location)."""
        loc = self.location.load()       # first: it takes over one saved with these settings
        return replace(self._load(), latitude=loc.lat, longitude=loc.lon, place=loc.place)

    def _load(self) -> DisplaySettings:
        """The file; read again only when it has changed."""
        try:
            mtime = self.path.stat().st_mtime
        except FileNotFoundError:
            self._mtime, self._cached = None, self.defaults
            return self._cached
        if mtime != self._mtime:
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
                clean, errors = validate(raw if isinstance(raw, dict) else {})
                if errors:
                    log.warning("ignored invalid display settings: %s", ", ".join(errors))
                known = clean.get("pages_known") or tuple(k for k in PAGES if k not in NEW_PAGES)
                if "pages" in clean:       # pages added since: on, in their place
                    clean["pages"] = tuple(k for k in PAGES if k in clean["pages"] or k not in known)
                clean["pages_known"] = tuple(PAGES)
                self._cached = replace(self.defaults, **clean)
            except (OSError, ValueError) as e:
                log.warning("couldn't read %s: %s", self.path, e)
                self._cached = self.defaults
            self._mtime = mtime
        return self._cached

    def save(self, changes: dict) -> tuple[DisplaySettings, list[str]]:
        """Validate and save. Nothing is saved if any field is invalid."""
        clean, errors = validate(changes)
        if errors:
            return self.load(), errors
        now = self.load()
        new = replace(now, **clean)
        if (new.latitude, new.longitude, new.place) != (now.latitude, now.longitude, now.place):
            self.location.save(new.latitude, new.longitude, new.place)
        # Kept in one place only: a copy here could later be taken for a setting.
        saved = {k: v for k, v in asdict(new).items() if k not in ("latitude", "longitude", "place")}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=f".{FILENAME}.")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(saved, f, indent=1)
            os.chmod(tmp, 0o600)
            os.replace(tmp, self.path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
        return self.load(), []

    def reset(self) -> DisplaySettings:
        try:
            self.path.unlink()
        except FileNotFoundError:
            pass
        return self.load()


def minutes(t) -> int:
    """Minutes since midnight for a datetime, "HH:MM" or a whole hour."""
    if isinstance(t, datetime):
        return t.hour * 60 + t.minute
    h, m = clock(t).split(":")
    return int(h) * 60 + int(m)


def in_quiet_hours(now, start, end) -> bool:
    now, start, end = minutes(now), minutes(start), minutes(end)
    if start == end:
        return False
    if start > end:
        return now >= start or now < end
    return start <= now < end


def scheduled_level(s: DisplaySettings, now: datetime) -> str:
    """'normal', 'dim' or 'off' for this moment, from the night schedule."""
    if in_quiet_hours(now, s.quiet_start, s.quiet_end):
        return s.night_mode
    if s.dim_before and minutes(s.quiet_start) != minutes(s.quiet_end):
        until = (minutes(s.quiet_start) - minutes(now)) % (24 * 60)
        if 0 < until <= s.dim_before:
            return "dim"
    return "normal"


def level_index(s: DisplaySettings, level: str) -> int:
    """Index into TEXT_LEVELS / LED_LEVELS for 'normal', 'dim' or 'off'."""
    return {"normal": s.brightness, "dim": min(s.dim_brightness, s.brightness), "off": 0}[level]
