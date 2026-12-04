"""weather-forecast: National Weather Service forecast and alerts (US only, free, no key).

Every few minutes it fetches, for the station's latitude/longitude:
  /points/{lat},{lon}           -> the forecast URLs for that grid cell (cached a day)
  .../forecast                  -> 7-day forecast, day and night periods
  .../forecast/hourly           -> hourly temperature and chance of precipitation
  /alerts/active?point=lat,lon  -> watches, warnings and advisories
and writes a cleaned-up copy to /var/lib/weather/forecast.json for the
dashboard, the indoor display (via the publisher) and Home Assistant.

Every field is type-checked and length-limited before it is saved, and
only https://api.weather.gov URLs are ever followed.
"""
from __future__ import annotations

import json
import logging
import math
import re
import signal
import time
from datetime import datetime
from pathlib import Path

from .. import __version__
from ..auth import _write_private
from ..forecast import alert_id
from .common import env, http_fetch

log = logging.getLogger("weather-forecast")
API = "https://api.weather.gov"
EVERY = {"points": 24 * 3600, "forecast": 30 * 60, "hourly": 30 * 60, "alerts": 5 * 60}
CONTACT_RE = re.compile(r"^[A-Za-z0-9._%+@-]{3,100}$")


class NwsError(RuntimeError):
    pass


def _text(v, limit: int) -> str:
    if not isinstance(v, str):
        return ""
    v = "".join(ch if ch.isprintable() or ch == "\n" else " " for ch in v)
    return v.strip()[:limit]


def _num(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None


def _epoch(v) -> int | None:
    if not isinstance(v, str) or len(v) > 40:
        return None
    try:
        return int(datetime.fromisoformat(v.replace("Z", "+00:00")).timestamp())
    except ValueError:
        return None


def _qv(v):
    """NWS quantitative value: {"unitCode": ..., "value": n} -> n."""
    return _num(v.get("value")) if isinstance(v, dict) else None


def _periods(js) -> list:
    props = js.get("properties") if isinstance(js, dict) else None
    periods = props.get("periods") if isinstance(props, dict) else None
    return periods if isinstance(periods, list) else []


def parse_forecast(js: dict, limit: int = 14) -> list[dict]:
    out = []
    for p in _periods(js)[:limit]:
        if not isinstance(p, dict):
            continue
        out.append({
            "name": _text(p.get("name"), 40),
            "start": _epoch(p.get("startTime")),
            "end": _epoch(p.get("endTime")),
            "day": bool(p.get("isDaytime")),
            "temp": _num(p.get("temperature")),
            "unit": "C" if p.get("temperatureUnit") == "C" else "F",
            "pop": _qv(p.get("probabilityOfPrecipitation")),
            "wind": _text(p.get("windSpeed"), 30),
            "wind_dir": _text(p.get("windDirection"), 4),
            "short": _text(p.get("shortForecast"), 80),
            "detail": _text(p.get("detailedForecast"), 600),
        })
    return out


def parse_hourly(js: dict, limit: int = 48) -> list[dict]:
    out = []
    now = time.time()
    for p in _periods(js):
        if not isinstance(p, dict):
            continue
        t = _epoch(p.get("startTime"))
        if t is None or t < now - 3600:
            continue
        out.append({
            "t": t,
            "temp": _num(p.get("temperature")),
            "unit": "C" if p.get("temperatureUnit") == "C" else "F",
            "pop": _qv(p.get("probabilityOfPrecipitation")),
            "short": _text(p.get("shortForecast"), 60),
            "day": bool(p.get("isDaytime")),
        })
        if len(out) >= limit:
            break
    return out


SEVERITY = ("Extreme", "Severe", "Moderate", "Minor", "Unknown")


def parse_alerts(js: dict, limit: int = 10) -> list[dict]:
    feats = js.get("features") if isinstance(js, dict) else None
    out = []
    for f in feats if isinstance(feats, list) else []:
        p = f.get("properties") if isinstance(f, dict) else None
        if not isinstance(p, dict):
            continue
        raw_id = p.get("id") if isinstance(p.get("id"), str) else _text(p.get("headline"), 200)
        sev = p.get("severity") if p.get("severity") in SEVERITY else "Unknown"
        out.append({
            "id": alert_id(raw_id or "x"),
            "event": _text(p.get("event"), 80) or "Weather alert",
            "headline": _text(p.get("headline"), 300),
            "severity": sev,
            "urgency": _text(p.get("urgency"), 20),
            "certainty": _text(p.get("certainty"), 20),
            "onset": _epoch(p.get("onset")) or _epoch(p.get("effective")),
            "expires": _epoch(p.get("ends")) or _epoch(p.get("expires")),
            "area": _text(p.get("areaDesc"), 300),
            "description": _text(p.get("description"), 4000),
            "instruction": _text(p.get("instruction"), 2000),
            "sender": _text(p.get("senderName"), 100),
        })
    out.sort(key=lambda a: SEVERITY.index(a["severity"]))
    return out[:limit]


class Nws:
    def __init__(self, lat: float, lon: float, contact: str = ""):
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            raise ValueError("latitude/longitude out of range")
        self.lat, self.lon = round(lat, 4), round(lon, 4)
        who = contact if contact and CONTACT_RE.match(contact) else "github.com/kromano1/pi-weather-station"
        self.headers = {"User-Agent": f"pi-weather-station/{__version__} ({who})",
                        "Accept": "application/geo+json"}
        self.urls: dict = {}
        self.location = ""

    def get(self, url: str) -> dict:
        if not url.startswith(API + "/"):
            raise NwsError("refusing a URL outside api.weather.gov")
        status, body = http_fetch("GET", url, headers=self.headers, max_bytes=4_000_000, timeout=30)
        if status == 404 and "/points/" in url:
            raise NwsError("NWS has no forecast for this location (the NWS covers the US only)")
        if status != 200:
            raise NwsError(f"NWS replied HTTP {status}")
        try:
            data = json.loads(body)
        except ValueError:
            raise NwsError("NWS sent a reply that isn't JSON") from None
        if not isinstance(data, dict):
            raise NwsError("unexpected NWS reply")
        return data

    def resolve(self) -> None:
        js = self.get(f"{API}/points/{self.lat:.4f},{self.lon:.4f}")
        props = js.get("properties") or {}
        for key in ("forecast", "forecastHourly"):
            url = props.get(key)
            if not isinstance(url, str) or not url.startswith(API + "/"):
                raise NwsError("NWS didn't return forecast links for this location")
            self.urls[key] = url
        rel = ((props.get("relativeLocation") or {}).get("properties") or {})
        city, state = _text(rel.get("city"), 40), _text(rel.get("state"), 4)
        self.location = f"{city}, {state}" if city and state else ""

    def forecast(self) -> list[dict]:
        return parse_forecast(self.get(self.urls["forecast"]))

    def hourly(self) -> list[dict]:
        return parse_hourly(self.get(self.urls["forecastHourly"]))

    def alerts(self) -> list[dict]:
        return parse_alerts(self.get(f"{API}/alerts/active?point={self.lat:.4f},{self.lon:.4f}"))


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    state_dir = Path(env("STATE_DIR", "/var/lib/weather"))
    out_path = state_dir / "forecast.json"

    stop = {"now": False}
    signal.signal(signal.SIGTERM, lambda *_: stop.update(now=True))
    signal.signal(signal.SIGINT, lambda *_: stop.update(now=True))

    def idle(reason: str) -> None:
        log.info("%s", reason)
        _write_private(out_path, json.dumps({"enabled": False, "note": reason}).encode())
        while not stop["now"]:
            time.sleep(5)

    if env("FORECAST_NWS", "0") != "1":
        idle("NWS forecast is off; turn it on with 'sudo weatherctl forecast'")
        return
    try:
        nws = Nws(float(env("STATION_LAT")), float(env("STATION_LON")), env("NWS_CONTACT"))
    except ValueError:
        idle("STATION_LAT/STATION_LON missing or invalid; set them with 'sudo weatherctl forecast'")
        return

    data = {"enabled": True, "updated": None, "location": "", "periods": [], "hourly": [],
            "alerts": [], "alerts_updated": None, "error": None}
    last = {k: 0.0 for k in EVERY}
    failures = 0
    log.info("NWS forecast for %.4f, %.4f", nws.lat, nws.lon)
    while not stop["now"]:
        now = time.time()
        try:
            if not nws.urls or now - last["points"] >= EVERY["points"]:
                nws.resolve()
                last["points"] = now
                data["location"] = nws.location
            if now - last["forecast"] >= EVERY["forecast"]:
                data["periods"] = nws.forecast()
                data["hourly"] = nws.hourly()
                data["updated"] = int(now)
                last["forecast"] = last["hourly"] = now
            if now - last["alerts"] >= EVERY["alerts"]:
                data["alerts"] = nws.alerts()
                data["alerts_updated"] = int(now)
                last["alerts"] = now
                for a in data["alerts"]:
                    log.info("active alert: %s (%s)", a["event"], a["severity"])
            data["error"] = None
            failures = 0
        except (NwsError, OSError) as e:
            failures += 1
            data["error"] = str(e)[:200]
            log.warning("NWS: %s", e)
            if "covers the US only" in str(e):
                _write_private(out_path, json.dumps(data).encode())
                idle("stopping: location is outside NWS coverage")
                return
        _write_private(out_path, json.dumps(data, separators=(",", ":")).encode())
        # Retry sooner after an error, backing off up to 30 minutes.
        wait = 60 if failures == 0 else min(60 * 2 ** failures, 1800)
        for _ in range(wait):
            if stop["now"]:
                break
            time.sleep(1)
    log.info("stopped")


if __name__ == "__main__":
    main()
