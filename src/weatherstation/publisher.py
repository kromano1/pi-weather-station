"""Outdoor station service: read sensors, store locally, publish to MQTT.

Wind is sampled every WIND_SAMPLE seconds. Every PUBLISH_INTERVAL seconds one
record (average wind, peak gust, BME688 readings, Pi health) is written to
SQLite and, if configured, published to MQTT as retained JSON.
"""
from __future__ import annotations

import json
import logging
import math
import os
import signal
import socket
import time
from pathlib import Path

from . import db, forecast
from .config import ConfigError, StationConfig
from .sensors import Sensors, cpu_temp_c, sea_level_hpa, throttled_flags, volts_to_ms

log = logging.getLogger("weather-publisher")


def _finite(v):
    return v if isinstance(v, (int, float)) and math.isfinite(v) else None


def build_record(env: dict, speeds: list[float], altitude_m: float, host_health: bool = True) -> dict:
    """One stored reading. host_health=False leaves out this computer's CPU temperature and
    throttling, for readings that come from somewhere else (the Lite node)."""
    t = _finite(env.get("temp_c"))
    p = _finite(env.get("pressure_hpa"))
    rec = {
        "temp_c": t,
        "humidity": _finite(env.get("humidity")),
        "pressure_hpa": p,
        "pressure_sl_hpa": sea_level_hpa(p, t, altitude_m) if t is not None and p is not None else None,
        "gas_ohms": _finite(env.get("gas_ohms")),
        "wind_ms": sum(speeds) / len(speeds) if speeds else None,
        "gust_ms": max(speeds) if speeds else None,
        "cpu_temp_c": cpu_temp_c() if host_health else None,
        "throttled": throttled_flags() if host_health else None,
    }
    for key in ("battery_v", "battery_pct"):     # Lite node only
        if key in env:
            rec[key] = _finite(env.get(key))
    return {k: (round(v, 2) if isinstance(v, float) else v) for k, v in rec.items()}


def forecast_summary(conn, ts: int, rec: dict, state_dir: Path) -> dict:
    """Local barometer forecast plus the latest NWS data, for the indoor display."""
    cur = {"ts": ts, **rec}
    local = forecast.local_outlook(cur, db.pressure_trend_3h(conn, cur))
    nws_path = Path(os.environ.get("STATE_DIR", str(state_dir))) / "forecast.json"
    try:
        nws = json.loads(nws_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        nws = None
    return forecast.summary(local, nws if isinstance(nws, dict) and nws.get("enabled") else None)


def discovery_messages_for(cfg) -> list:
    """Home Assistant MQTT discovery messages, if HA_DISCOVERY=1."""
    if os.environ.get("HA_DISCOVERY", "0").strip() != "1":
        return []
    from .exports.homeassistant import discovery_messages
    try:
        return discovery_messages(
            cfg.mqtt.topic, os.environ.get("HA_DISCOVERY_PREFIX", "homeassistant").strip(),
            socket.gethostname(), os.environ.get("STATION_NAME", "Weather station").strip(),
            lite=os.environ.get("SENSOR_SOURCE", "local").strip() == "lite")
    except ValueError as e:
        log.error("Home Assistant discovery disabled: %s", e)
        return []


def store_and_publish(conn, client, cfg, ts: int, rec: dict) -> None:
    """Write one reading to SQLite and, with MQTT on, publish it and the forecast summary."""
    try:
        db.insert(conn, ts, rec)
    except Exception:  # keep running if the disk hiccups
        log.exception("database write failed")
    if client is None:
        return
    client.publish(cfg.mqtt.topic, json.dumps({"ts": ts, **rec}), qos=1, retain=True)
    try:
        fc = forecast_summary(conn, ts, rec, cfg.db_path.parent)
        client.publish(f"{cfg.mqtt.topic}/forecast", json.dumps(fc, separators=(",", ":")),
                       qos=1, retain=True)
    except Exception:  # a forecast problem must never stop the readings
        log.exception("forecast summary failed")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    try:
        cfg = StationConfig.from_env()
    except ConfigError as e:
        log.error("configuration error: %s", e)
        raise SystemExit(2)

    sensors = Sensors(cfg.bme_address, cfg.ads_address, cfg.ads_channel)
    conn = db.connect(cfg.db_path)

    client = None
    if cfg.mqtt.enabled:
        from .mqttutil import make_client
        client = make_client(cfg.mqtt, "station")
        status_topic = f"{cfg.mqtt.topic}/status"
        client.will_set(status_topic, "offline", qos=1, retain=True)
        discovery = discovery_messages_for(cfg)

        def on_connect(c, _userdata, _flags, rc, _props):
            if rc.is_failure:
                log.warning("MQTT connect refused: %s", rc)
                return
            c.publish(status_topic, "online", qos=1, retain=True)
            for topic, payload in discovery:
                c.publish(topic, payload, qos=1, retain=True)

        client.on_connect = on_connect
        client.connect_async(cfg.mqtt.host, cfg.mqtt.port, keepalive=60)
        client.loop_start()
    else:
        log.info("MQTT disabled; storing readings locally only")

    running = True

    def stop(*_):
        nonlocal running
        running = False

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)

    last_prune = 0.0
    while running:
        speeds: list[float] = []
        end = time.monotonic() + cfg.interval
        while running and time.monotonic() < end:
            try:
                speeds.append(volts_to_ms(sensors.wind_voltage(), cfg.v_min,
                                          cfg.v_max, cfg.wind_max_ms))
            except OSError as e:
                log.warning("ADS1115 read failed: %s", e)
            time.sleep(cfg.wind_sample)
        if not running:
            break

        try:
            env = sensors.environment()
        except OSError as e:
            log.warning("BME688 read failed: %s", e)
            env = {}

        ts = int(time.time())
        rec = build_record(env, speeds, cfg.altitude_m)
        store_and_publish(conn, client, cfg, ts, rec)

        if time.monotonic() - last_prune > 86400:
            removed = db.prune(conn, cfg.retention_days)
            if removed:
                log.info("pruned %d old readings", removed)
            last_prune = time.monotonic()

    if client is not None:
        client.publish(f"{cfg.mqtt.topic}/status", "offline", qos=1, retain=True)
        client.loop_stop()
        client.disconnect()
    conn.close()


if __name__ == "__main__":
    main()
