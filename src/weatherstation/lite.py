"""Readings from a Lite node.

The Lite build has no sensors on the station computer. A Raspberry Pi Pico 2 W
with a BME688 (see firmware/pico) wakes every few minutes, publishes one raw
reading to MQTT_TOPIC/lite and goes back to sleep. With SENSOR_SOURCE=lite the
station's publisher (weather-publisher, the same service as the full build)
receives them, checks them here, then stores and republishes them like its own
sensor readings, so the dashboard, indoor display, forecasts and exports work
unchanged (wind is simply blank).

Readings the node couldn't send at the time arrive later with an "age" in
seconds, so they're stored at the right time.
"""
from __future__ import annotations

import json
import math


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


def sensor_silent(payload: bytes) -> bool:
    """Whether this is a node saying it's running but its sensor isn't answering."""
    if len(payload) > MAX_PAYLOAD:
        return False
    try:
        msg = json.loads(payload)
    except (ValueError, UnicodeDecodeError):
        return False
    return isinstance(msg, dict) and msg.get("error") == "sensor" and "temp_c" not in msg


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
