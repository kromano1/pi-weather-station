"""Lite station receiver.

The Lite build has no sensors on this computer. A Raspberry Pi Pico 2 W with a
BME688 (see lite/firmware) wakes every few minutes, publishes one raw reading to
MQTT_TOPIC/lite and goes back to sleep. This service takes those readings,
stores them like the full station's publisher does, and republishes them on the
normal topics, so the dashboard, indoor display, forecasts and exports work
unchanged (wind is simply blank).

Readings the node couldn't send at the time arrive later with an "age" in
seconds, so they're stored at the right time.
"""
from __future__ import annotations

import json
import logging
import math
import signal
import time

from . import db
from .config import ConfigError, StationConfig
from .publisher import build_record, discovery_messages_for, store_and_publish

log = logging.getLogger("weather-lite")

MAX_PAYLOAD = 1024
MAX_AGE = 7 * 86400
# field -> (lowest, highest) accepted; anything outside is dropped as a bad reading
LIMITS = {
    "temp_c": (-60.0, 70.0),
    "humidity": (0.0, 100.0),
    "pressure_hpa": (300.0, 1100.0),
    "gas_ohms": (0.0, 1e8),
    "battery_v": (0.0, 6.0),
    "battery_pct": (0.0, 100.0),
}


def parse_reading(payload: bytes, now: int) -> tuple[int, dict] | None:
    """Validate one message from the node. Returns (timestamp, env) or None."""
    if len(payload) > MAX_PAYLOAD:
        return None
    try:
        msg = json.loads(payload)
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(msg, dict):
        return None
    env = {}
    for key, (lo, hi) in LIMITS.items():
        v = msg.get(key)
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            continue
        v = float(v)
        if math.isfinite(v) and lo <= v <= hi:
            env[key] = v
    if not any(k in env for k in ("temp_c", "humidity", "pressure_hpa")):
        return None
    age = msg.get("age", 0)
    if isinstance(age, bool) or not isinstance(age, int) or not 0 <= age <= MAX_AGE:
        age = 0
    return now - age, env


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    try:
        cfg = StationConfig.from_env()
    except ConfigError as e:
        log.error("configuration error: %s", e)
        raise SystemExit(2)
    if not cfg.mqtt.enabled:
        log.error("the Lite receiver needs MQTT_HOST (the broker the node publishes to)")
        raise SystemExit(2)

    from .mqttutil import make_client

    conn = db.connect(cfg.db_path)
    client = make_client(cfg.mqtt, "lite")
    lite_topic = f"{cfg.mqtt.topic}/lite"
    status_topic = f"{cfg.mqtt.topic}/status"
    client.will_set(status_topic, "offline", qos=1, retain=True)
    discovery = discovery_messages_for(cfg)
    last_prune = 0.0

    def on_connect(c, _userdata, _flags, rc, _props):
        if rc.is_failure:
            log.warning("MQTT connect refused: %s", rc)
            return
        c.subscribe(lite_topic, qos=1)
        c.publish(status_topic, "online", qos=1, retain=True)
        for topic, payload in discovery:
            c.publish(topic, payload, qos=1, retain=True)
        log.info("waiting for Lite node readings on %s", lite_topic)

    def on_message(c, _userdata, msg):
        nonlocal last_prune
        parsed = parse_reading(msg.payload, int(time.time()))
        if parsed is None:
            log.warning("ignored a malformed Lite reading (%d bytes)", len(msg.payload))
            return
        ts, env = parsed
        rec = build_record(env, [], cfg.altitude_m, host_health=False)
        store_and_publish(conn, c, cfg, ts, rec)
        if time.monotonic() - last_prune > 86400:
            removed = db.prune(conn, cfg.retention_days)
            if removed:
                log.info("pruned %d old readings", removed)
            last_prune = time.monotonic()

    client.on_connect = on_connect
    client.on_message = on_message

    def stop(*_):
        client.publish(status_topic, "offline", qos=1, retain=True)
        client.disconnect()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)

    client.connect_async(cfg.mqtt.host, cfg.mqtt.port, keepalive=60)
    client.loop_forever(retry_first_connection=True)
    conn.close()


if __name__ == "__main__":
    main()
