"""Configuration from environment variables.

systemd loads /etc/weather/weather.conf into the environment. Secrets are not
kept in that file: the MQTT password arrives through systemd's LoadCredential=
(read from $CREDENTIALS_DIRECTORY), so it never appears in the process
environment.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

TOPIC_RE = re.compile(r"^[A-Za-z0-9_\-/]{1,128}$")


class ConfigError(ValueError):
    """A setting is missing or out of range."""


def _str(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _int(name: str, default: int, lo: int, hi: int) -> int:
    raw = _str(name, str(default))
    try:
        val = int(raw, 0) if raw.lower().startswith("0x") else int(raw)
    except ValueError as e:
        raise ConfigError(f"{name} must be a whole number, got {raw!r}") from e
    if not lo <= val <= hi:
        raise ConfigError(f"{name} must be between {lo} and {hi}, got {val}")
    return val


def clock(value) -> str:
    """A time of day as "HH:MM", from "22:30", "7:05", or a whole hour (22 or "22").
    ValueError if it isn't one."""
    m = re.fullmatch(r"([01]?[0-9]|2[0-3])(?::([0-5][0-9]))?", str(value).strip(), re.ASCII)
    if not m or isinstance(value, bool):
        raise ValueError(f"not a time of day: {value!r}")
    return f"{int(m[1]):02d}:{m[2] or '00'}"


def _clock(name: str, default: str) -> str:
    raw = _str(name, default)
    try:
        return clock(raw)
    except ValueError:
        raise ConfigError(f"{name} must be a 24-hour time such as 7 or 22:30, got {raw!r}") from None


def _float(name: str, default: float, lo: float, hi: float) -> float:
    raw = _str(name, str(default))
    try:
        val = float(raw)
    except ValueError as e:
        raise ConfigError(f"{name} must be a number, got {raw!r}") from e
    if not lo <= val <= hi:
        raise ConfigError(f"{name} must be between {lo} and {hi}, got {val}")
    return val


def _bool(name: str, default: bool) -> bool:
    raw = _str(name, "1" if default else "0").lower()
    if raw in ("1", "true", "yes", "on"):
        return True
    if raw in ("0", "false", "no", "off", ""):
        return False
    raise ConfigError(f"{name} must be 1 or 0, got {raw!r}")


def read_credential(name: str) -> str:
    """Read a systemd credential, or '' if it isn't provided."""
    cred_dir = os.environ.get("CREDENTIALS_DIRECTORY")
    if not cred_dir:
        return ""
    path = Path(cred_dir) / name
    try:
        return path.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return ""


@dataclass(frozen=True)
class MqttConfig:
    enabled: bool
    host: str
    port: int
    tls: bool
    ca_file: str
    username: str
    password: str
    topic: str

    @classmethod
    def from_env(cls) -> "MqttConfig":
        host = _str("MQTT_HOST")
        topic = _str("MQTT_TOPIC", "weather/outdoor")
        if not TOPIC_RE.match(topic) or "#" in topic or "+" in topic:
            raise ConfigError(f"MQTT_TOPIC has invalid characters: {topic!r}")
        tls = _bool("MQTT_TLS", True)
        ca = _str("MQTT_CA_FILE")
        if ca and not Path(ca).is_file():
            raise ConfigError(f"MQTT_CA_FILE not found: {ca}")
        return cls(
            enabled=bool(host),
            host=host,
            port=_int("MQTT_PORT", 8883 if tls else 1883, 1, 65535),
            tls=tls,
            ca_file=ca,
            username=_str("MQTT_USERNAME"),
            password=read_credential("mqtt_password"),
            topic=topic,
        )


@dataclass(frozen=True)
class StationConfig:
    db_path: Path
    interval: int
    wind_sample: float
    altitude_m: float
    retention_days: int
    v_min: float
    v_max: float
    wind_max_ms: float
    bme_address: int
    ads_address: int
    ads_channel: int
    mqtt: MqttConfig
    vane_channel: int = -1           # ADS1115 input for a wind vane; -1 = none fitted
    vane_type: str = "resistor"      # resistor (reed-switch ladder) or pot
    vane_pullup_ohms: float = 10000.0
    vane_supply_v: float = 3.3
    vane_offset_deg: float = 0.0

    @classmethod
    def from_env(cls) -> "StationConfig":
        v_min = _float("ANEMO_V_MIN", 0.4, 0.0, 5.0)
        v_max = _float("ANEMO_V_MAX", 2.0, 0.1, 5.0)
        if v_max <= v_min:
            raise ConfigError("ANEMO_V_MAX must be greater than ANEMO_V_MIN")
        return cls(
            db_path=Path(_str("DB_PATH", "/var/lib/weather/weather.db")),
            interval=_int("PUBLISH_INTERVAL", 60, 10, 3600),
            wind_sample=_float("WIND_SAMPLE", 1.0, 0.2, 10.0),
            altitude_m=_float("ALTITUDE_M", 0.0, -500.0, 9000.0),
            retention_days=_int("RETENTION_DAYS", 730, 1, 36500),
            v_min=v_min,
            v_max=v_max,
            wind_max_ms=_float("ANEMO_WIND_MAX", 32.4, 1.0, 100.0),
            bme_address=_int("BME688_ADDRESS", 0x77, 0x08, 0x77),
            ads_address=_int("ADS1115_ADDRESS", 0x48, 0x08, 0x77),
            ads_channel=_int("ADS1115_CHANNEL", 0, 0, 3),
            mqtt=MqttConfig.from_env(),
            **_vane_from_env(),
        )


def _vane_from_env() -> dict:
    """WIND_VANE_CHANNEL (0-3, or -1 for none), WIND_VANE_TYPE, WIND_VANE_PULLUP,
    WIND_VANE_SUPPLY_V, WIND_VANE_OFFSET."""
    ch = _int("WIND_VANE_CHANNEL", -1, -1, 3)
    if ch >= 0 and ch == _int("ADS1115_CHANNEL", 0, 0, 3):
        raise ConfigError("WIND_VANE_CHANNEL must be a different ADS1115 input from ADS1115_CHANNEL")
    kind = _str("WIND_VANE_TYPE", "resistor").lower()
    if kind not in ("resistor", "pot"):
        raise ConfigError(f"WIND_VANE_TYPE must be resistor or pot, got {kind!r}")
    return {"vane_channel": ch, "vane_type": kind,
            "vane_pullup_ohms": _float("WIND_VANE_PULLUP", 10000.0, 100.0, 1_000_000.0),
            "vane_supply_v": _float("WIND_VANE_SUPPLY_V", 3.3, 1.0, 5.5),
            "vane_offset_deg": _float("WIND_VANE_OFFSET", 0.0, -360.0, 360.0)}


DISPLAY_TYPES = ("rainbowhat", "kiosk", "inky", "oled", "lcd", "waveshare213")


@dataclass(frozen=True)
class DisplayConfig:
    """Installer values for the display. The MQTT connection is read separately
    (display_connection.ConnectionStore), so a display with no station set, or one
    that can't reach it, still runs and can show the backup weather source."""
    units: str
    gust_alert_mph: float
    frost_alert_f: float
    quiet_start: str                  # "HH:MM"
    quiet_end: str
    stale_seconds: int
    display_type: str = "rainbowhat"
    oled_driver: str = "ssd1306"
    oled_address: int = 0x3C
    display_flip: bool = False        # turn the picture upside down (e-paper, OLED, LCD)

    @classmethod
    def from_env(cls) -> "DisplayConfig":
        units = _str("UNITS", "imperial").lower()
        if units not in ("imperial", "metric"):
            raise ConfigError("UNITS must be imperial or metric")
        dtype = _str("DISPLAY_TYPE", "rainbowhat").lower()
        if dtype not in DISPLAY_TYPES:
            raise ConfigError("DISPLAY_TYPE must be one of " + ", ".join(DISPLAY_TYPES))
        driver = _str("OLED_DRIVER", "ssd1306").lower()
        if driver not in ("ssd1306", "sh1106"):
            raise ConfigError("OLED_DRIVER must be ssd1306 or sh1106")
        try:
            addr = int(_str("OLED_ADDRESS", "0x3C"), 0)
        except ValueError:
            raise ConfigError("OLED_ADDRESS must be an I2C address like 0x3C") from None
        if addr not in (0x3C, 0x3D):
            raise ConfigError("OLED_ADDRESS must be 0x3C or 0x3D")
        return cls(
            units=units,
            gust_alert_mph=_float("GUST_ALERT_MPH", 40.0, 1.0, 200.0),
            frost_alert_f=_float("FROST_ALERT_F", 32.0, -60.0, 60.0),
            quiet_start=_clock("QUIET_START", "22:00"),
            quiet_end=_clock("QUIET_END", "07:00"),
            stale_seconds=_int("STALE_SECONDS", 300, 60, 86400),
            display_type=dtype,
            oled_driver=driver,
            oled_address=addr,
            display_flip=_int("DISPLAY_FLIP", 0, 0, 1) == 1,
        )


@dataclass(frozen=True)
class WebConfig:
    db_path: Path
    state_dir: Path
    units: str
    session_hours: int
    station_name: str
    # Rainbow HAT settings page: "off", "local" (station with a display on this Pi)
    # or "only" (a display-only Pi: no dashboard, just the settings page).
    display_mode: str = "off"

    @classmethod
    def from_env(cls) -> "WebConfig":
        units = _str("UNITS", "imperial").lower()
        if units not in ("imperial", "metric"):
            raise ConfigError("UNITS must be imperial or metric")
        name = _str("STATION_NAME", "Weather station")
        if len(name) > 60:
            raise ConfigError("STATION_NAME must be 60 characters or fewer")
        return cls(
            db_path=Path(_str("DB_PATH", "/var/lib/weather/weather.db")),
            state_dir=Path(_str("STATE_DIR", "/var/lib/weather")),
            units=units,
            session_hours=_int("SESSION_HOURS", 12, 1, 720),
            station_name=name,
            display_mode=("only" if _str("ROLE", "station") == "display"
                          else "local" if _str("LOCAL_DISPLAY", "0") == "1" else "off"),
        )
