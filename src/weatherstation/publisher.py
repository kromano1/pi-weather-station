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
import queue
import signal
import socket
import time
from pathlib import Path

from . import db, forecast, indoor, sdnotify, vane
from .config import ConfigError, StationConfig
from .location import LocationStore, LocationSync
from .sensors import Sensors, cpu_temp_c, sea_level_hpa, throttled_flags, volts_to_ms

log = logging.getLogger("weather-publisher")


class IndoorReadings:
    """Indoor readings from the display's Rainbow HAT (MQTT_TOPIC/indoor). They arrive
    in the MQTT thread, which stores them with its own database connection (SQLite
    connections stay in the thread that opened them), and keeps the latest so the
    main loop can use the indoor pressure while the outdoor barometer isn't answering."""

    def __init__(self, db_path: Path):
        self.db_path = db_path
        self.conn = None
        self.latest: tuple[float, dict] | None = None    # (time, reading)
        self.standing_in = False

    def receive(self, payload: bytes, now: float | None = None) -> bool:
        now = time.time() if now is None else now
        r = indoor.parse(payload)
        if r is None:
            log.warning("ignored a malformed indoor reading (%d bytes)", len(payload))
            return False
        self.latest = (now, r)
        try:
            if self.conn is None:
                self.conn = db.connect(self.db_path)
            db.insert_indoor(self.conn, int(now), r["temp_c"], r["pressure_hpa"])
        except Exception:   # keep the link up if the disk hiccups
            log.exception("couldn't store an indoor reading")
        return True

    def fill_pressure(self, env: dict, now: float | None = None) -> dict:
        """With no outdoor pressure, use a current indoor one (air pressure is the same
        indoors; the two Pis' heights differ a little, about 0.12 hPa a metre)."""
        now = time.time() if now is None else now
        latest = self.latest
        fresh = latest is not None and abs(now - latest[0]) <= indoor.FRESH and latest[1]["pressure_hpa"] is not None
        if env.get("pressure_hpa") is None and fresh:
            if not self.standing_in:
                log.warning("outdoor barometer not answering: using the indoor display's pressure")
                self.standing_in = True
            return {**env, "pressure_hpa": latest[1]["pressure_hpa"]}
        if env.get("pressure_hpa") is not None and self.standing_in:
            log.info("outdoor barometer back")
            self.standing_in = False
        return env


def _finite(v):
    return v if isinstance(v, (int, float)) and math.isfinite(v) else None


def build_record(env: dict, speeds: list[float], altitude_m: float, host_health: bool = True,
                 dirs: list | None = None) -> dict:
    """One stored reading. host_health=False leaves out this computer's CPU temperature and
    throttling, for readings that come from somewhere else (the Lite node). dirs: wind
    vane directions sampled with `speeds` (None where the vane gave none); their
    speed-weighted average becomes wind_dir_deg."""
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
    if dirs is not None:                          # a wind vane is fitted
        pairs = [(d, sp) for d, sp in zip(dirs, speeds, strict=False) if d is not None]
        rec["wind_dir_deg"] = vane.mean_direction([d for d, _ in pairs],
                                                  [sp + 0.1 for _, sp in pairs]) if pairs else None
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
            lite=os.environ.get("SENSOR_SOURCE", "local").strip() == "lite",
            vane=getattr(cfg, "vane_channel", -1) >= 0)
    except ValueError as e:
        log.error("Home Assistant discovery disabled: %s", e)
        return []


LATE = 60    # seconds: an older reading is stored, but not announced as the current one


def store_and_publish(conn, client, cfg, ts: int, rec: dict, now: float | None = None) -> None:
    """Write one reading to SQLite and, with MQTT on, publish it and the forecast summary.
    Readings a Lite node saved up while it couldn't send are only stored: published, the
    display and Home Assistant would show them as the weather now."""
    now = time.time() if now is None else now
    try:
        db.insert(conn, ts, rec)
    except Exception:  # keep running if the disk hiccups
        log.exception("database write failed")
    if client is None or now - ts >= LATE:
        return
    client.publish(cfg.mqtt.topic, json.dumps({"ts": ts, **rec}), qos=1, retain=True)
    try:
        fc = forecast_summary(conn, ts, rec, cfg.db_path.parent)
        client.publish(f"{cfg.mqtt.topic}/forecast", json.dumps(fc, separators=(",", ":")),
                       qos=1, retain=True)
    except Exception:  # a forecast problem must never stop the readings
        log.exception("forecast summary failed")


def main() -> None:
    """The station's one publisher service. SENSOR_SOURCE says where readings come from:
    "local" (default): the BME688 and anemometer on this Pi, read every PUBLISH_INTERVAL.
    "lite": a Lite node (Pico 2 W + BME688) that publishes to MQTT_TOPIC/lite.
    Either way each reading is stored, published and fed to the forecast the same way."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    try:
        cfg = StationConfig.from_env()
    except ConfigError as e:
        log.error("configuration error: %s", e)
        raise SystemExit(2)
    source = os.environ.get("SENSOR_SOURCE", "local").strip() or "local"
    if source not in ("local", "lite"):
        log.error("configuration error: SENSOR_SOURCE must be local or lite, not %r", source)
        raise SystemExit(2)
    if source == "lite" and not cfg.mqtt.enabled:
        log.error("configuration error: SENSOR_SOURCE=lite needs MQTT_HOST "
                  "(the broker the Lite node publishes to)")
        raise SystemExit(2)

    state_dir = Path(os.environ.get("STATE_DIR", str(cfg.db_path.parent)))
    pico_ota_server = None
    pico_ota_store = None
    pico_upload_inbox: queue.Queue[tuple[str, bytes, bool]] = queue.Queue(maxsize=1)
    if source == "lite":
        from .pico_ota import PicoOTAStore, start_server
        firmware_dir = Path(os.environ.get("PICO_FIRMWARE_DIR", "/opt/weather/installer/firmware/pico"))
        pico_ota_store = PicoOTAStore(firmware_dir, state_dir)
        try:
            pico_ota_server = start_server(
                pico_ota_store, port=int(os.environ.get("PICO_OTA_PORT", "8080")))
            log.info("Pico OTA server listening on port %d", pico_ota_server.server_address[1])
        except (OSError, ValueError) as e:
            log.error("Pico OTA server couldn't start: %s", e)

    conn = db.connect(cfg.db_path)
    lite_topic = f"{cfg.mqtt.topic}/lite"
    lite_inbox: queue.Queue[bytes] = queue.Queue(maxsize=1000)
    indoor_topic = f"{cfg.mqtt.topic}/{indoor.SUFFIX}"
    pico_upload_prefix = f"{cfg.mqtt.topic}/pico-ota/upload/"
    pico_config_upload_prefix = f"{cfg.mqtt.topic}/pico-ota/upload-config/"
    pico_ack_prefix = f"{cfg.mqtt.topic}/pico-ota/ack/"
    inside = IndoorReadings(cfg.db_path)

    client = None
    if cfg.mqtt.enabled:
        from .mqttutil import make_client, safe
        client = make_client(cfg.mqtt, "station")
        status_topic = f"{cfg.mqtt.topic}/status"
        pico_status_topic = f"{cfg.mqtt.topic}/pico-ota/status"
        client.will_set(status_topic, "offline", qos=1, retain=True)
        discovery = discovery_messages_for(cfg)
        sync = LocationSync(LocationStore(state_dir), cfg.mqtt.topic)

        def publish_pico_status(c):
            if source == "lite":
                c.publish(pico_status_topic, json.dumps(pico_ota_store.status()),
                          qos=1, retain=True)

        def on_connect(c, _userdata, _flags, rc, _props):
            if rc.is_failure:
                log.warning("MQTT connect refused: %s", rc)
                return
            if source == "lite":
                c.subscribe(lite_topic, qos=1)
                c.subscribe(pico_upload_prefix + "+", qos=1)
                c.subscribe(pico_config_upload_prefix + "+", qos=1)
                log.info("waiting for Lite node readings on %s", lite_topic)
            sync.on_connect(c)
            c.subscribe(indoor_topic, qos=1)       # the indoor display's BMP280, if it sends
            c.publish(status_topic, "online", qos=1, retain=True)
            publish_pico_status(c)
            for topic, payload in discovery:
                c.publish(topic, payload, qos=1, retain=True)

        def on_message(_c, _userdata, msg):
            # MQTT runs in its own thread; the database belongs to the main loop.
            if msg.topic == lite_topic:
                if msg.retain:     # an old copy kept by the broker, not a new reading
                    return
                try:
                    lite_inbox.put_nowait(bytes(msg.payload))
                except queue.Full:
                    log.warning("Lite readings are arriving faster than they can be stored")
            elif source == "lite" and (msg.topic.startswith(pico_upload_prefix)
                                       or msg.topic.startswith(pico_config_upload_prefix)):
                allow_config = msg.topic.startswith(pico_config_upload_prefix)
                prefix = pico_config_upload_prefix if allow_config else pico_upload_prefix
                request_id = msg.topic[len(prefix):]
                if (msg.retain or len(request_id) != 32
                        or any(char not in "0123456789abcdef" for char in request_id)):
                    log.warning("ignored malformed or retained Pico firmware upload request")
                    return
                from .pico_ota import MAX_BUNDLE_BYTES
                if len(msg.payload) > MAX_BUNDLE_BYTES:
                    publish_pico_ack(_c, request_id, False, error="The firmware ZIP exceeds 2 MB.")
                    return
                try:
                    pico_upload_inbox.put_nowait((request_id, bytes(msg.payload), allow_config))
                except queue.Full:
                    publish_pico_ack(_c, request_id, False,
                                     error="The station is already processing a firmware upload.")
            elif msg.topic == indoor_topic and not msg.retain:   # a retained one may be old
                inside.receive(bytes(msg.payload))
            elif msg.topic == sync.topic:
                sync.on_message(bytes(msg.payload))

        def publish_pico_ack(c, request_id: str, ok: bool, version: str = "", error: str = ""):
            response = {"ok": ok}
            if ok:
                response["version"] = version
            else:
                response["error"] = error[:200]
            result = c.publish(
                f"{pico_ack_prefix}{request_id}", json.dumps(response),
                qos=1, retain=False)
            if result.rc != 0:
                log.warning("couldn't publish Pico firmware upload confirmation")

        client.on_connect = safe(on_connect)
        client.on_message = safe(on_message)
        client.connect_async(cfg.mqtt.host, cfg.mqtt.port, keepalive=60)
        client.loop_start()
        sync.run(client)
    else:
        log.info("MQTT disabled; storing readings locally only")

    running = True

    def stop(*_):
        nonlocal running
        running = False

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)

    if source == "local":
        sensors = Sensors(cfg.bme_address, cfg.ads_address, cfg.ads_channel, cfg.vane_channel)
        has_vane = cfg.vane_channel >= 0
        if has_vane:
            log.info("wind vane (%s) on ADS1115 input A%d", cfg.vane_type, cfg.vane_channel)

        def readings():
            """Yield (ts, record) every PUBLISH_INTERVAL from the sensors on this Pi."""
            while running:
                speeds: list[float] = []
                dirs: list = []
                end = time.monotonic() + cfg.interval
                while running and time.monotonic() < end:
                    sdnotify.alive()
                    try:
                        speeds.append(volts_to_ms(sensors.wind_voltage(), cfg.v_min,
                                                  cfg.v_max, cfg.wind_max_ms))
                        if has_vane:
                            dirs.append(vane.direction(sensors.vane_voltage(), cfg.vane_type,
                                                       cfg.vane_supply_v, cfg.vane_pullup_ohms,
                                                       cfg.vane_offset_deg))
                    except OSError:     # logged by Sensors when it starts and ends
                        if has_vane:
                            del speeds[len(dirs):]     # keep the two lists in step
                    time.sleep(cfg.wind_sample)
                if not running:
                    return
                try:
                    env = sensors.environment()
                except OSError:
                    env = {}
                yield int(time.time()), build_record(inside.fill_pressure(env), speeds, cfg.altitude_m,
                                                     dirs=dirs if has_vane else None)
    else:
        from .lite import parse_reading, sensor_silent
        from .pico_ota import PicoOTAError, record_device_version

        def readings():
            """Yield (ts, record) for each reading the Lite node sends."""
            silent = False
            while running:
                sdnotify.alive()
                try:
                    request_id, bundle, allow_config = pico_upload_inbox.get_nowait()
                except queue.Empty:
                    pass
                else:
                    try:
                        version = pico_ota_store.stage_upload(bundle, allow_config=allow_config)
                    except (PicoOTAError, OSError) as e:
                        if isinstance(e, OSError):
                            log.exception("couldn't stage uploaded Pico firmware")
                        else:
                            log.warning("Pico firmware upload rejected: %s", e)
                        publish_pico_ack(client, request_id, False, error=str(e))
                    else:
                        log.info("Pico firmware %s staged via the indoor display%s", version,
                                 " with config.py" if allow_config else "")
                        publish_pico_ack(client, request_id, True, version=version)
                        publish_pico_status(client)
                    continue
                try:
                    payload = lite_inbox.get(timeout=1.0)
                except queue.Empty:
                    continue
                try:
                    version = record_device_version(state_dir, payload)
                except OSError:
                    log.exception("couldn't save Lite node firmware status")
                else:
                    if version is not None:
                        publish_pico_status(client)
                if sensor_silent(payload):
                    if not silent:
                        log.warning("the Lite node is running but its sensor isn't answering: check its wiring")
                    silent = True
                    continue
                parsed = parse_reading(payload, int(time.time()))
                if parsed is not None and silent:
                    log.info("the Lite node's sensor is answering again")
                    silent = False
                if parsed is None:
                    log.warning("ignored a malformed Lite reading (%d bytes)", len(payload))
                    continue
                ts, env = parsed
                yield ts, build_record(inside.fill_pressure(env, ts), [], cfg.altitude_m, host_health=False)

    last_prune = None        # at the first reading, then daily (a Pi restarted every day must prune too)
    for ts, rec in readings():
        store_and_publish(conn, client, cfg, ts, rec)
        if last_prune is None or time.monotonic() - last_prune > 86400:
            try:
                removed = db.prune(conn, cfg.retention_days)
            except Exception:   # a busy or full disk: try again tomorrow
                log.exception("couldn't remove old readings")
            else:
                if removed:
                    log.info("pruned %d old readings", removed)
            last_prune = time.monotonic()

    if client is not None:
        client.publish(f"{cfg.mqtt.topic}/status", "offline", qos=1, retain=True)
        client.loop_stop()
        client.disconnect()
    if pico_ota_server is not None:
        pico_ota_server.shutdown()
        pico_ota_server.server_close()
    conn.close()


if __name__ == "__main__":
    main()
