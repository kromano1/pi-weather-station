"""Upload targets. Each one turns a reading into one request.

Weather networks: Weather Underground, PWSweather, Windy, WOW-BE (the
successor to the UK Met Office WOW), CWOP (APRS) and openSenseMap.
Home lab: InfluxDB 2.x, Uptime Kuma push monitors and a signed JSON webhook.
(Prometheus is served by the web dashboard at /metrics; Home Assistant uses
MQTT discovery from the publisher.)
"""
from __future__ import annotations

import hashlib
import hmac
import json
import re
import socket
import time
from datetime import datetime, timezone

from .. import __version__
from ..config import ConfigError
from .common import (c_to_f, compact, dew_point_c, env, fmt, hpa_to_inhg, http_request,
                     ms_to_mph)

SOFTWARE = f"pi-weather-station-{__version__}"
ID_RE = re.compile(r"^[A-Za-z0-9_.\-]{1,64}$")


def _need(value: str, what: str, pattern: re.Pattern = ID_RE) -> str:
    if not value:
        raise ConfigError(f"{what} is not set")
    if not pattern.match(value):
        raise ConfigError(f"{what} has unexpected characters")
    return value


def _https_url(value: str, what: str, allow_http: bool = False) -> str:
    if not value:
        raise ConfigError(f"{what} is not set")
    ok = value.startswith("https://") or (allow_http and value.startswith("http://"))
    if not ok or any(c.isspace() for c in value) or len(value) > 500:
        raise ConfigError(f"{what} must be a {'http(s)' if allow_http else 'https'}:// URL")
    return value


def _interval(name: str, default: int, minimum: int) -> int:
    raw = env(name, str(default))
    try:
        val = int(raw)
    except ValueError as e:
        raise ConfigError(f"{name} must be a whole number of seconds") from e
    return max(minimum, min(val, 86400))


def _utc(ts: int) -> datetime:
    return datetime.fromtimestamp(ts, tz=timezone.utc)


class Target:
    name = ""
    label = ""
    enabled_var = ""
    # Send only readings newer than the last one sent (False for heartbeats).
    needs_new_reading = True

    def __init__(self, secrets: dict[str, str]):
        self.secrets = secrets
        self.interval = 300

    @classmethod
    def enabled(cls) -> bool:
        return env(cls.enabled_var, "0").lower() in ("1", "yes", "true", "on")

    def send(self, rec: dict, ts: int) -> tuple[bool, str]:
        raise NotImplementedError


# ---- Weather Underground protocol family -----------------------------------
def wu_params(rec: dict, ts: int) -> dict:
    t, h = rec.get("temp_c"), rec.get("humidity")
    return compact({
        "dateutc": _utc(ts).strftime("%Y-%m-%d %H:%M:%S"),
        "tempf": fmt(c_to_f(t), 1),
        "humidity": fmt(h, 0),
        "dewptf": fmt(c_to_f(dew_point_c(t, h)), 1),
        "baromin": fmt(hpa_to_inhg(rec.get("pressure_sl_hpa")), 3),
        "windspeedmph": fmt(ms_to_mph(rec.get("wind_ms")), 1),
        "windgustmph": fmt(ms_to_mph(rec.get("gust_ms")), 1),
        "winddir": fmt(rec.get("wind_dir_deg"), 0),      # only with a wind vane
        "softwaretype": SOFTWARE,
    })


class WeatherUnderground(Target):
    name, label, enabled_var = "wu", "Weather Underground", "WU_ENABLED"
    url = "https://weatherstation.wunderground.com/weatherstation/updateweatherstation.php"

    def __init__(self, secrets):
        super().__init__(secrets)
        self.station = _need(env("WU_STATION_ID"), "WU_STATION_ID")
        self.key = _need(secrets.get("WU_KEY", ""), "WU_KEY (station key)")
        self.interval = _interval("WU_INTERVAL", 60, 30)

    def send(self, rec, ts):
        params = {"ID": self.station, "PASSWORD": self.key, "action": "updateraw", **wu_params(rec, ts)}
        status, body = http_request("GET", self.url, params=params)
        ok = status == 200 and "success" in body.lower()
        return ok, "ok" if ok else f"HTTP {status}: {body or 'no reply'}"


class PwsWeather(Target):
    name, label, enabled_var = "pwsweather", "PWSweather", "PWS_ENABLED"
    url = "https://pwsupdate.pwsweather.com/api/v1/submitwx"

    def __init__(self, secrets):
        super().__init__(secrets)
        self.station = _need(env("PWS_STATION_ID"), "PWS_STATION_ID")
        self.key = _need(secrets.get("PWS_KEY", ""), "PWS_KEY (API key)")
        self.interval = _interval("PWS_INTERVAL", 300, 60)

    def send(self, rec, ts):
        params = {"ID": self.station, "PASSWORD": self.key, **wu_params(rec, ts)}
        status, body = http_request("GET", self.url, params=params)
        bad = any(w in body.lower() for w in ("error", "invalid", "fail"))
        ok = 200 <= status < 300 and not bad
        return ok, "ok" if ok else f"HTTP {status}: {body or 'no reply'}"


class WowBe(Target):
    """WOW-BE (wow.meteo.be), which replaces the UK Met Office WOW in 2026.

    Uses the WOW protocol: siteid + siteAuthenticationKey and WU-style fields.
    The URL can be changed with WOW_URL.
    """
    name, label, enabled_var = "wow", "WOW (Weather Observations Website)", "WOW_ENABLED"

    def __init__(self, secrets):
        super().__init__(secrets)
        self.site = _need(env("WOW_SITE_ID"), "WOW_SITE_ID")
        self.key = _need(secrets.get("WOW_KEY", ""), "WOW_KEY (authentication key)", re.compile(r"^\S{1,128}$"))
        self.url = _https_url(env("WOW_URL", "https://wow.meteo.be/api/v2/send"), "WOW_URL")
        self.interval = _interval("WOW_INTERVAL", 300, 300)  # WOW asks for 5 minutes or more

    def send(self, rec, ts):
        params = {"siteid": self.site, "siteAuthenticationKey": self.key, **wu_params(rec, ts)}
        status, body = http_request("GET", self.url, params=params)
        ok = 200 <= status < 300 or status == 429  # 429 = duplicate reading
        return ok, "ok" if ok else f"HTTP {status}: {body or 'no reply'}"


class Windy(Target):
    """Windy Stations API v2 (2026). Station password sent as a Bearer token."""
    name, label, enabled_var = "windy", "Windy", "WINDY_ENABLED"
    url = "https://stations.windy.com/api/v2/observation/update"

    def __init__(self, secrets):
        super().__init__(secrets)
        self.station = _need(env("WINDY_STATION_ID"), "WINDY_STATION_ID")
        self.password = _need(secrets.get("WINDY_PASSWORD", ""), "WINDY_PASSWORD (station password)",
                              re.compile(r"^\S{1,256}$"))
        self.interval = _interval("WINDY_INTERVAL", 300, 300)  # Windy asks for 5 minutes or more

    def send(self, rec, ts):
        t, h = rec.get("temp_c"), rec.get("humidity")
        p = rec.get("pressure_sl_hpa")
        params = compact({
            "id": self.station,
            "time": _utc(ts).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "temp": fmt(t, 1),
            "dewpoint": fmt(dew_point_c(t, h), 1),
            "humidity": fmt(h, 0),
            "wind": fmt(rec.get("wind_ms"), 1),
            "gust": fmt(rec.get("gust_ms"), 1),
            "winddir": fmt(rec.get("wind_dir_deg"), 0),
            "pressure": fmt(None if p is None else p * 100, 0),  # Pa
        })
        status, body = http_request("GET", self.url, params=params,
                                    headers={"Authorization": f"Bearer {self.password}"})
        ok = 200 <= status < 300
        return ok, "ok" if ok else f"HTTP {status}: {body or 'no reply'}"


# ---- CWOP (APRS) ------------------------------------------------------------
CALL_RE = re.compile(r"^[A-Z0-9]{3,6}(-[A-Z0-9]{1,2})?$")


def aprs_position(lat: float, lon: float) -> str:
    def part(value, width, pos, neg):
        hemi = pos if value >= 0 else neg
        value = abs(value)
        deg = int(value)
        minutes = (value - deg) * 60
        if round(minutes, 2) >= 60:
            deg, minutes = deg + 1, 0.0
        return f"{deg:0{width}d}{minutes:05.2f}{hemi}"
    return f"{part(lat, 2, 'N', 'S')}/{part(lon, 3, 'E', 'W')}"


def cwop_packet(call: str, lat: float, lon: float, rec: dict, ts: int) -> str:
    def num(v, width):
        if v is None:
            return "." * width
        n = int(round(v))
        return f"{n:0{width}d}" if n >= 0 else f"-{abs(n):0{width - 1}d}"

    temp_f = c_to_f(rec.get("temp_c"))
    hum = rec.get("humidity")
    hum_txt = ".." if hum is None else ("00" if round(hum) >= 100 else f"{max(1, round(hum)):02d}")
    pres = rec.get("pressure_sl_hpa")
    pres_txt = "....." if pres is None else f"{int(round(pres * 10)):05d}"
    wind = ms_to_mph(rec.get("wind_ms"))
    gust = ms_to_mph(rec.get("gust_ms"))
    when = _utc(ts).strftime("%d%H%M")
    # Direction 001-360 (north is 360); "..." (unknown) without a wind vane.
    deg = rec.get("wind_dir_deg")
    dir_txt = "..." if deg is None else f"{(round(deg) % 360) or 360:03d}"
    return (f"{call}>APWXPI,TCPIP*:@{when}z{aprs_position(lat, lon)}_{dir_txt}/{num(wind, 3)}"
            f"g{num(gust, 3)}t{num(temp_f, 3)}h{hum_txt}b{pres_txt}.PiWX")


class Cwop(Target):
    name, label, enabled_var = "cwop", "CWOP (Citizen Weather Observer Program)", "CWOP_ENABLED"

    def __init__(self, secrets):
        super().__init__(secrets)
        self.call = _need(env("CWOP_CALLSIGN").upper(), "CWOP_CALLSIGN", CALL_RE)
        try:
            self.lat = float(env("CWOP_LAT"))
            self.lon = float(env("CWOP_LON"))
        except ValueError as e:
            raise ConfigError("CWOP_LAT and CWOP_LON must be decimal degrees") from e
        if not (-90 <= self.lat <= 90 and -180 <= self.lon <= 180):
            raise ConfigError("CWOP_LAT/CWOP_LON out of range")
        self.server = _need(env("CWOP_SERVER", "cwop.aprs.net"), "CWOP_SERVER")
        self.port = int(env("CWOP_PORT", "14580"))
        passcode = secrets.get("CWOP_PASSCODE", "-1") or "-1"
        if not re.match(r"^-?\d{1,6}$", passcode):
            raise ConfigError("CWOP_PASSCODE must be a number (-1 for CWOP stations)")
        self.passcode = passcode
        self.interval = _interval("CWOP_INTERVAL", 600, 300)  # CWOP: 5-10 minutes

    def send(self, rec, ts):
        packet = cwop_packet(self.call, self.lat, self.lon, rec, ts)
        login = f"user {self.call} pass {self.passcode} vers pi-weather-station {__version__}\r\n"
        with socket.create_connection((self.server, self.port), timeout=20) as s:
            s.settimeout(20)
            s.recv(512)  # server banner
            s.sendall(login.encode("ascii"))
            reply = s.recv(512).decode("ascii", "replace")
            if "unverified" not in reply.lower() and "verified" not in reply.lower():
                return False, f"login not accepted: {reply.strip()[:120]}"
            s.sendall((packet + "\r\n").encode("ascii"))
            time.sleep(1)
        return True, "ok"


# ---- openSenseMap -----------------------------------------------------------
OSEM_FIELDS = {"temp_c": "OSEM_SENSOR_TEMP", "humidity": "OSEM_SENSOR_HUMIDITY",
               "pressure_sl_hpa": "OSEM_SENSOR_PRESSURE", "wind_ms": "OSEM_SENSOR_WIND",
               "gust_ms": "OSEM_SENSOR_GUST", "gas_ohms": "OSEM_SENSOR_GAS"}
HEX24 = re.compile(r"^[0-9a-f]{24}$")


class OpenSenseMap(Target):
    name, label, enabled_var = "osem", "openSenseMap", "OSEM_ENABLED"

    def __init__(self, secrets):
        super().__init__(secrets)
        self.box = _need(env("OSEM_BOX_ID").lower(), "OSEM_BOX_ID", HEX24)
        self.sensors = {}
        for field, var in OSEM_FIELDS.items():
            sid = env(var).lower()
            if sid:
                self.sensors[field] = _need(sid, var, HEX24)
        if not self.sensors:
            raise ConfigError("set at least one OSEM_SENSOR_* id")
        self.token = secrets.get("OSEM_TOKEN", "")
        self.interval = _interval("OSEM_INTERVAL", 300, 60)

    def send(self, rec, ts):
        when = _utc(ts).strftime("%Y-%m-%dT%H:%M:%SZ")
        body = [{"sensor": sid, "value": fmt(rec.get(field), 2), "createdAt": when}
                for field, sid in self.sensors.items() if fmt(rec.get(field), 2) is not None]
        headers = {"Content-Type": "application/json"}
        if self.token:
            headers["Authorization"] = self.token
        status, reply = http_request("POST", f"https://api.opensensemap.org/boxes/{self.box}/data",
                                     body=json.dumps(body).encode(), headers=headers)
        ok = 200 <= status < 300
        return ok, "ok" if ok else f"HTTP {status}: {reply or 'no reply'}"


# ---- Home lab ---------------------------------------------------------------
FIELD_NAMES = ("temp_c", "humidity", "pressure_hpa", "pressure_sl_hpa", "gas_ohms",
               "wind_ms", "gust_ms", "wind_dir_deg", "cpu_temp_c", "battery_v", "battery_pct")


def _escape_tag(value: str) -> str:
    return re.sub(r"([,= \\])", r"\\\1", value)


def influx_line(measurement: str, station: str, rec: dict, ts: int) -> str | None:
    fields = []
    for f in FIELD_NAMES:
        v = fmt(rec.get(f), 3)
        if v is not None:
            fields.append(f"{f}={v}")
    if isinstance(rec.get("throttled"), int):
        fields.append(f"throttled={rec['throttled']}i")
    if not fields:
        return None
    return f"{_escape_tag(measurement)},station={_escape_tag(station)} {','.join(fields)} {ts}"


class InfluxDB(Target):
    name, label, enabled_var = "influx", "InfluxDB", "INFLUX_ENABLED"

    def __init__(self, secrets):
        super().__init__(secrets)
        self.url = _https_url(env("INFLUX_URL").rstrip("/"), "INFLUX_URL", allow_http=True)
        self.org = _need(env("INFLUX_ORG"), "INFLUX_ORG", re.compile(r"^[^\s&]{1,64}$"))
        self.bucket = _need(env("INFLUX_BUCKET"), "INFLUX_BUCKET", re.compile(r"^[^\s&]{1,64}$"))
        self.token = _need(secrets.get("INFLUX_TOKEN", ""), "INFLUX_TOKEN", re.compile(r"^\S{1,512}$"))
        self.measurement = _need(env("INFLUX_MEASUREMENT", "weather"), "INFLUX_MEASUREMENT")
        self.station = env("STATION_NAME", "weather") or "weather"
        self.cafile = env("INFLUX_CA_FILE") or None
        self.interval = _interval("INFLUX_INTERVAL", 60, 10)

    def send(self, rec, ts):
        line = influx_line(self.measurement, self.station, rec, ts)
        if line is None:
            return True, "nothing to send"
        status, body = http_request(
            "POST", f"{self.url}/api/v2/write",
            params={"org": self.org, "bucket": self.bucket, "precision": "s"},
            body=line.encode(), cafile=self.cafile,
            headers={"Authorization": f"Token {self.token}", "Content-Type": "text/plain; charset=utf-8"})
        ok = 200 <= status < 300
        return ok, "ok" if ok else f"HTTP {status}: {body or 'no reply'}"


class Webhook(Target):
    """POST each reading as JSON, signed with HMAC-SHA256 so the receiver can verify it."""
    name, label, enabled_var = "webhook", "Webhook (JSON)", "WEBHOOK_ENABLED"

    def __init__(self, secrets):
        super().__init__(secrets)
        self.url = _https_url(env("WEBHOOK_URL"), "WEBHOOK_URL", allow_http=True)
        self.secret = secrets.get("WEBHOOK_SECRET", "")
        self.cafile = env("WEBHOOK_CA_FILE") or None
        self.station = env("STATION_NAME", "weather")
        self.interval = _interval("WEBHOOK_INTERVAL", 60, 10)

    def payload(self, rec, ts) -> bytes:
        return json.dumps({"station": self.station, "ts": ts, "reading": rec},
                          separators=(",", ":"), sort_keys=True).encode()

    def signature(self, body: bytes, sent_at: str) -> str:
        mac = hmac.new(self.secret.encode(), sent_at.encode() + b"." + body, hashlib.sha256)
        return "sha256=" + mac.hexdigest()

    def send(self, rec, ts):
        body = self.payload(rec, ts)
        sent_at = str(int(time.time()))
        headers = {"Content-Type": "application/json", "X-Weather-Timestamp": sent_at}
        if self.secret:
            headers["X-Weather-Signature"] = self.signature(body, sent_at)
        status, reply = http_request("POST", self.url, body=body, headers=headers, cafile=self.cafile)
        ok = 200 <= status < 300
        return ok, "ok" if ok else f"HTTP {status}: {reply or 'no reply'}"


class UptimeKuma(Target):
    """Heartbeat to an Uptime Kuma push monitor: up while readings are fresh."""
    name, label, enabled_var = "kuma", "Uptime Kuma", "KUMA_ENABLED"
    needs_new_reading = False

    def __init__(self, secrets):
        super().__init__(secrets)
        self.url = _https_url(secrets.get("KUMA_PUSH_URL", "").split("?", 1)[0],
                              "KUMA_PUSH_URL", allow_http=True)
        self.cafile = env("KUMA_CA_FILE") or None
        self.interval = _interval("KUMA_INTERVAL", 60, 20)
        self.stale_after = _interval("KUMA_STALE_SECONDS", 600, 60)

    def send(self, rec, ts):
        age = int(time.time()) - ts
        fresh = age <= self.stale_after
        temp = fmt(rec.get("temp_c"), 1)
        msg = f"OK {temp} C" if fresh else f"no new reading for {age // 60} min"
        status, body = http_request("GET", self.url, cafile=self.cafile,
                                    params={"status": "up" if fresh else "down", "msg": msg, "ping": ""})
        ok = 200 <= status < 300
        return ok, ("ok" if fresh else "reported down: " + msg) if ok else f"HTTP {status}: {body or 'no reply'}"


ALL_TARGETS = (WeatherUnderground, PwsWeather, Windy, WowBe, Cwop, OpenSenseMap,
               InfluxDB, Webhook, UptimeKuma)
