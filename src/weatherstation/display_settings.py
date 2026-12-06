"""Rainbow HAT display settings, edited on the web page and read live by the display.

Stored as JSON in STATE_DIR (display_settings.json, owner-only). Anything not saved
yet falls back to the installer's values in /etc/weather/weather.conf, so the quiet
hours you already set stay in force until you change them on the page.

Night schedule: during quiet hours the display does NIGHT_MODE (off, dim, or
normal), and for DIM_BEFORE minutes before quiet hours start it's dimmed. Button C
wakes it at normal brightness for WAKE_SECONDS.
"""
from __future__ import annotations

import json
import logging
import os
import tempfile
from dataclasses import asdict, dataclass, replace
from datetime import datetime
from pathlib import Path

log = logging.getLogger("weather-display")

FILENAME = "display_settings.json"
NIGHT_MODES = ("off", "dim", "normal")
# Text (HT16K33, 0-15) and LED (APA102, 0-1) brightness for each of the 5 levels.
TEXT_LEVELS = (0, 1, 4, 8, 15)
LED_LEVELS = (0.0, 0.02, 0.05, 0.1, 0.2)
LEVEL_NAMES = ("off", "lowest", "low", "medium", "high")


@dataclass(frozen=True)
class DisplaySettings:
    units: str = "imperial"           # imperial / metric
    brightness: int = 3               # 1-4, daytime level (index into TEXT_LEVELS)
    dim_brightness: int = 1           # 1-4, used for "dim"
    quiet_start: int = 22             # hour 0-23
    quiet_end: int = 7                # hour 0-23 (same as start = no quiet hours)
    night_mode: str = "off"           # during quiet hours: off / dim / normal
    dim_before: int = 60              # minutes dimmed before quiet hours (0-240)
    wake_seconds: int = 60            # button C wakes it for this long (10-600)
    page_seconds: int = 4             # seconds per reading (2-15)
    buzzer: bool = True               # gust/frost beeps and NWS warning alarms
    gust_alert_mph: float = 40.0
    frost_alert_f: float = 32.0


# name: (type, min, max) for numbers; tuple of choices for strings
_RULES = {
    "units": ("imperial", "metric"),
    "brightness": (int, 1, 4),
    "dim_brightness": (int, 1, 4),
    "quiet_start": (int, 0, 23),
    "quiet_end": (int, 0, 23),
    "night_mode": NIGHT_MODES,
    "dim_before": (int, 0, 240),
    "wake_seconds": (int, 10, 600),
    "page_seconds": (int, 2, 15),
    "buzzer": (bool,),
    "gust_alert_mph": (float, 1.0, 200.0),
    "frost_alert_f": (float, -60.0, 60.0),
}


def validate(raw: dict) -> tuple[dict, list[str]]:
    """Whitelist and range-check a dict of settings. Returns (clean, errors)."""
    clean, errors = {}, []
    for name, rule in _RULES.items():
        if name not in raw:
            continue
        v = raw[name]
        try:
            if rule == (bool,):
                if isinstance(v, str):
                    v = v.lower() in ("1", "true", "on", "yes")
                clean[name] = bool(v)
            elif isinstance(rule[0], str):
                v = str(v).strip().lower()
                if v not in rule:
                    raise ValueError
                clean[name] = v
            else:
                typ, lo, hi = rule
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
                clean[name] = n
        except (TypeError, ValueError):
            errors.append(name)
    return clean, errors


def defaults_from_env(env=os.environ) -> DisplaySettings:
    """The installer's values (weather.conf); invalid or missing ones use the defaults."""
    raw = {
        "units": env.get("UNITS"), "quiet_start": env.get("QUIET_START"),
        "quiet_end": env.get("QUIET_END"), "gust_alert_mph": env.get("GUST_ALERT_MPH"),
        "frost_alert_f": env.get("FROST_ALERT_F"),
    }
    clean, _ = validate({k: v for k, v in raw.items() if v not in (None, "")})
    return replace(DisplaySettings(), **clean)


class SettingsStore:
    def __init__(self, state_dir: Path, defaults: DisplaySettings | None = None):
        self.path = Path(state_dir) / FILENAME
        self.defaults = defaults or defaults_from_env()
        self._mtime: float | None = None
        self._cached = self.defaults

    def load(self) -> DisplaySettings:
        """Current settings; re-reads the file only when it has changed."""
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
        new = replace(self.load(), **clean)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=f".{FILENAME}.")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(asdict(new), f, indent=1)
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


def in_quiet_hours(hour: int, start: int, end: int) -> bool:
    if start == end:
        return False
    if start > end:
        return hour >= start or hour < end
    return start <= hour < end


def scheduled_level(s: DisplaySettings, now: datetime) -> str:
    """'normal', 'dim' or 'off' for this moment, from the night schedule."""
    if in_quiet_hours(now.hour, s.quiet_start, s.quiet_end):
        return s.night_mode
    if s.dim_before and s.quiet_start != s.quiet_end:
        minutes_now = now.hour * 60 + now.minute
        until = (s.quiet_start * 60 - minutes_now) % (24 * 60)
        if 0 < until <= s.dim_before:
            return "dim"
    return "normal"


def level_index(s: DisplaySettings, level: str) -> int:
    """Index into TEXT_LEVELS / LED_LEVELS for 'normal', 'dim' or 'off'."""
    return {"normal": s.brightness, "dim": min(s.dim_brightness, s.brightness), "off": 0}[level]
