"""Indoor readings: the BMP280 on the Rainbow HAT.

The indoor display reads the HAT's BMP280 (temperature and air pressure) once a
minute, applies the temperature correction set on its Display page (the sensor sits
just above a warm Pi Zero), and publishes it to MQTT_TOPIC/indoor. The station's
publisher stores it in the database's indoor table for the dashboard and Home
Assistant, and uses the indoor pressure in place of the outdoor barometer's while
that isn't answering.
"""
from __future__ import annotations

import json
import math

MAX_PAYLOAD = 512
LIMITS = {"temp_c": (-30.0, 60.0), "pressure_hpa": (300.0, 1100.0)}
FRESH = 600          # seconds an indoor reading counts as current
SUFFIX = "indoor"    # MQTT_TOPIC/indoor


def parse(payload: bytes) -> dict | None:
    """Validate one indoor message. Returns {"temp_c", "pressure_hpa"} (either may be
    None, not both) or None if it's unusable."""
    if len(payload) > MAX_PAYLOAD:
        return None
    try:
        msg = json.loads(payload)
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(msg, dict):
        return None
    out = {}
    for key, (lo, hi) in LIMITS.items():
        v = msg.get(key)
        ok = not isinstance(v, bool) and isinstance(v, (int, float)) and math.isfinite(v) and lo <= v <= hi
        out[key] = round(float(v), 2) if ok else None
    return out if any(v is not None for v in out.values()) else None


def median3(values):
    """Middle of up to three readings, ignoring failed ones (None)."""
    good = sorted(v for v in values if v is not None)
    return good[len(good) // 2] if good else None
