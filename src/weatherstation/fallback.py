"""Backup weather for the indoor display when the station goes quiet.

Two free sources, no API key:
  open-meteo   https://open-meteo.com  (worldwide; current conditions from weather
               models, plus the next 12 hours' chance and type of precipitation)
  nws          https://api.weather.gov (US only; the latest observation from the
               nearest NWS/airport station, the hourly forecast and active alerts)

Both return a reading in the same shape as a station MQTT message after
display.sanitize() and a forecast like display.sanitize_forecast(), so the
display treats them exactly like station data. Every number is range-checked.

geocode() turns a town name into a latitude/longitude for the settings page.
"""
from __future__ import annotations

import json
import logging
import math
import time

from .exports.common import http_fetch

log = logging.getLogger("weather-display")

OPEN_METEO = "https://api.open-meteo.com/v1/forecast"
GEOCODE = "https://geocoding-api.open-meteo.com/v1/search"
NAMES = {"open-meteo": "Open-Meteo", "nws": "National Weather Service"}
EMPTY = {"temp_c": None, "humidity": None, "pressure_sl_hpa": None, "wind_ms": None,
         "gust_ms": None, "cpu_temp_c": None, "battery_v": None, "battery_pct": None,
         "wind_dir_deg": None}
LIMITS = {"temp_c": (-80, 70), "humidity": (0, 100), "pressure_sl_hpa": (800, 1100),
          "wind_ms": (0, 120), "gust_ms": (0, 120), "wind_dir_deg": (0, 360)}


OBSERVATION_MAX_AGE = 3 * 3600     # NWS stations report hourly, sometimes late


class BackupError(RuntimeError):
    pass


def _num(v, key: str | None = None):
    if not isinstance(v, (int, float)) or isinstance(v, bool) or not math.isfinite(v):
        return None
    if key:
        lo, hi = LIMITS[key]
        if not lo <= v <= hi:
            return None
    return float(v)


def _json(url: str, params: dict, headers: dict | None = None) -> dict:
    status, body = http_fetch("GET", url, params=params, headers=headers, timeout=20,
                              max_bytes=2_000_000)
    if status != 200:
        raise BackupError(f"HTTP {status}")
    try:
        data = json.loads(body)
    except ValueError:
        raise BackupError("the reply isn't JSON") from None
    if not isinstance(data, dict):
        raise BackupError("unexpected reply")
    return data


# ---- Open-Meteo ---------------------------------------------------------------------
def wmo_type(code) -> str | None:
    """Precipitation type for a WMO weather code (Open-Meteo's weather_code)."""
    if not isinstance(code, (int, float)) or isinstance(code, bool):
        return None
    c = int(code)
    if c in (56, 57, 66, 67):
        return "ice"
    if c in (95, 96, 99):
        return "storm"
    if 71 <= c <= 77 or c in (85, 86):
        return "snow"
    if 51 <= c <= 65 or 80 <= c <= 82:
        return "rain"
    return None


ORDER = ("storm", "ice", "snow", "rain")


def worst(types) -> str | None:
    kinds = {t for t in types if t}
    if "snow" in kinds and "rain" in kinds and not kinds & {"storm", "ice"}:
        return "mix"
    return next((k for k in ORDER if k in kinds), None)


def parse_open_meteo(js: dict) -> tuple[dict, dict]:
    cur = js.get("current")
    if not isinstance(cur, dict):
        raise BackupError("no current conditions in the reply")
    reading = dict(EMPTY,
                   temp_c=_num(cur.get("temperature_2m"), "temp_c"),
                   humidity=_num(cur.get("relative_humidity_2m"), "humidity"),
                   pressure_sl_hpa=_num(cur.get("pressure_msl"), "pressure_sl_hpa"),
                   wind_ms=_num(cur.get("wind_speed_10m"), "wind_ms"),
                   gust_ms=_num(cur.get("wind_gusts_10m"), "gust_ms"),
                   wind_dir_deg=_num(cur.get("wind_direction_10m"), "wind_dir_deg"))
    if reading["temp_c"] is None:
        raise BackupError("no temperature in the reply")
    hourly = js.get("hourly") if isinstance(js.get("hourly"), dict) else {}
    pops = [p for p in (hourly.get("precipitation_probability") or [])[:12]
            if _num(p) is not None and 0 <= p <= 100]
    codes = (hourly.get("weather_code") or [])[:12]
    probs = (hourly.get("precipitation_probability") or [])[:12]
    likely = [wmo_type(c) for c, p in zip(codes, probs, strict=False) if _num(p) is not None and p >= 30]
    forecast = {"local": None, "alerts": [],
                "next12": {"pop": int(max(pops)) if pops else None,
                           "type": worst(likely) or worst(wmo_type(c) for c in codes)}}
    return reading, forecast


def open_meteo(lat: float, lon: float) -> tuple[dict, dict]:
    js = _json(OPEN_METEO, {
        "latitude": f"{lat:.4f}", "longitude": f"{lon:.4f}",
        "current": "temperature_2m,relative_humidity_2m,pressure_msl,wind_speed_10m,wind_gusts_10m,"
                   "wind_direction_10m",
        "hourly": "precipitation_probability,weather_code", "forecast_hours": 12,
        "wind_speed_unit": "ms", "timezone": "GMT"})
    return parse_open_meteo(js)


# ---- National Weather Service -------------------------------------------------------
def _si(q, key: str):
    """NWS quantitative value converted to the display's units."""
    if not isinstance(q, dict):
        return None
    v = _num(q.get("value"))
    if v is None:
        return None
    unit = str(q.get("unitCode", ""))
    if unit.endswith(":Pa"):
        v /= 100
    elif unit.endswith(":km_h-1"):
        v /= 3.6
    elif unit.endswith(":degF"):
        v = (v - 32) * 5 / 9
    return _num(v, key)


def parse_nws_observation(js: dict, now: float | None = None) -> dict:
    from .exports.nws import _epoch
    p = js.get("properties") if isinstance(js.get("properties"), dict) else {}
    taken = _epoch(p.get("timestamp"))
    age = 0 if taken is None else (time.time() if now is None else now) - taken
    if age > OBSERVATION_MAX_AGE:      # "latest" from a station that's down can be days old
        raise BackupError(f"the nearest NWS station's last observation is {age / 3600:.0f} h old")
    reading = dict(EMPTY,
                   temp_c=_si(p.get("temperature"), "temp_c"),
                   humidity=_si(p.get("relativeHumidity"), "humidity"),
                   pressure_sl_hpa=(_si(p.get("seaLevelPressure"), "pressure_sl_hpa")
                                    or _si(p.get("barometricPressure"), "pressure_sl_hpa")),
                   wind_ms=_si(p.get("windSpeed"), "wind_ms"),
                   gust_ms=_si(p.get("windGust"), "gust_ms"),
                   wind_dir_deg=_si(p.get("windDirection"), "wind_dir_deg"))
    if reading["temp_c"] is None:
        raise BackupError("the nearest NWS station has no recent temperature")
    if reading["gust_ms"] is None:
        reading["gust_ms"] = reading["wind_ms"]
    return reading


class NwsBackup:
    """Latest observation, hourly forecast and alerts for one point (US only)."""

    def __init__(self, lat: float, lon: float):
        from .exports.nws import (
            Nws,  # same client, URL checks and parsers as the station
        )
        self.nws = Nws(lat, lon)
        self.stations: list[str] = []

    def _resolve(self) -> None:
        from .exports.nws import API
        js = self.nws.get(f"{API}/points/{self.nws.lat:.4f},{self.nws.lon:.4f}")
        props = js.get("properties") or {}
        url = props.get("observationStations")
        if not isinstance(url, str) or not url.startswith(API + "/"):
            raise BackupError("NWS didn't return observation stations for this location")
        self.nws.resolve()
        feats = self.nws.get(url).get("features") or []
        ids = [((f or {}).get("properties") or {}).get("stationIdentifier") for f in feats[:3]]
        self.stations = [s for s in ids if isinstance(s, str) and s.isalnum() and len(s) <= 8]
        if not self.stations:
            raise BackupError("no NWS observation station near this location")

    def fetch(self) -> tuple[dict, dict]:
        from .exports.nws import API, NwsError
        from .forecast import summary
        try:
            if not self.stations:
                self._resolve()
            reading, last = None, None
            for sid in self.stations:   # the nearest one sometimes has gaps
                try:
                    reading = parse_nws_observation(
                        self.nws.get(f"{API}/stations/{sid}/observations/latest"))
                    break
                except BackupError as e:
                    last = e
            if reading is None:
                raise last or BackupError("no observation")
            nws = {"updated": time.time(), "hourly": self.nws.hourly(), "periods": [],
                   "alerts": self.nws.alerts()}
        except NwsError as e:
            raise BackupError(str(e)) from None
        fc = summary(None, nws)
        return reading, {"local": None, "next12": fc["next12"], "alerts": fc["alerts"]}


# ---- Place lookup -------------------------------------------------------------------
def _txt(v, limit: int) -> str:
    return "".join(ch for ch in v if ch.isprintable())[:limit] if isinstance(v, str) else ""


def parse_geocode(js: dict) -> list[dict]:
    out = []
    for r in (js.get("results") or [])[:8] if isinstance(js.get("results"), list) else []:
        if not isinstance(r, dict):
            continue
        lat, lon = _num(r.get("latitude")), _num(r.get("longitude"))
        if lat is None or lon is None or not (-90 <= lat <= 90 and -180 <= lon <= 180):
            continue
        name = _txt(r.get("name"), 40)
        parts = [p for p in (name, _txt(r.get("admin1"), 30), _txt(r.get("country_code"), 3)) if p]
        out.append({"label": ", ".join(parts)[:60], "lat": round(lat, 4), "lon": round(lon, 4),
                    "country": _txt(r.get("country_code"), 3)})
    return out


def geocode(name: str) -> list[dict]:
    name = " ".join(name.split())[:60]
    if len(name) < 2:
        return []
    return parse_geocode(_json(GEOCODE, {"name": name, "count": 8, "language": "en", "format": "json"}))


def fetch(provider: str, lat: float, lon: float, cache: dict) -> tuple[dict, dict]:
    """Reading and forecast from the chosen source. `cache` keeps the NWS client."""
    if provider == "open-meteo":
        return open_meteo(lat, lon)
    if provider == "nws":
        key = (round(lat, 4), round(lon, 4))
        if cache.get("nws_key") != key:
            cache["nws"], cache["nws_key"] = NwsBackup(lat, lon), key
        return cache["nws"].fetch()
    raise BackupError("no backup source chosen")
