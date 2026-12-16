"""Wind direction: an optional wind vane on a spare ADS1115 input, and compass helpers.

Two kinds of vane:

- "resistor" (default): the common reed-switch vane with a resistor ladder (SparkFun
  Weather Meter Kit / Argent Data 80422 and look-alikes). Its 16 positions each give
  a different resistance; wired with a pull-up resistor to the supply, the voltage on
  the ADC input picks the position. One side of the vane to the ADC input, the other
  to ground, and the pull-up (10 kOhm by default) from the input to 3.3 V.
- "pot": a vane with a potentiometer (0 V = north, the supply = 360 degrees).

WIND_VANE_OFFSET turns the result if the vane's north mark isn't pointing north.
Directions are where the wind comes FROM, in degrees clockwise from north.
"""
from __future__ import annotations

import math

# Argent 80422 / SparkFun SEN-15901 datasheet: ohms at 0, 22.5, 45 ... 337.5 degrees
RESISTOR_OHMS = (33000, 6570, 8200, 891, 1000, 688, 2200, 1410,
                 3900, 3140, 16000, 14120, 120000, 42120, 64900, 21880)
RESISTOR_TOLERANCE = 0.035     # how far (as a fraction of the supply) a reading may be off
VANE_TYPES = ("resistor", "pot")
POINTS = ("N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE",
          "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW")


def resistor_direction(volts: float, supply_v: float, pullup_ohms: float) -> float | None:
    """Degrees for a resistor-ladder vane, or None if the voltage matches no position
    (disconnected, shorted, or the pull-up isn't fitted)."""
    if supply_v <= 0 or not math.isfinite(volts):
        return None
    ratio = volts / supply_v
    best, best_err = None, None
    for i, r in enumerate(RESISTOR_OHMS):
        err = abs(ratio - r / (r + pullup_ohms))
        if best_err is None or err < best_err:
            best, best_err = i * 22.5, err
    return best if best_err <= RESISTOR_TOLERANCE else None


def pot_direction(volts: float, supply_v: float) -> float | None:
    if supply_v <= 0 or not math.isfinite(volts) or not -0.05 <= volts / supply_v <= 1.05:
        return None
    return (max(0.0, min(1.0, volts / supply_v)) * 360.0) % 360.0


def direction(volts: float, kind: str, supply_v: float, pullup_ohms: float, offset: float) -> float | None:
    deg = resistor_direction(volts, supply_v, pullup_ohms) if kind == "resistor" else pot_direction(volts, supply_v)
    return None if deg is None else (deg + offset) % 360.0


def mean_direction(degs, weights=None) -> float | None:
    """Average of compass directions (vector mean, so 350 and 10 average to 0, not
    180). Weighted by wind speed when given, so a lull doesn't swing it. None when
    there's nothing to average or the directions cancel out."""
    degs = [d for d in degs if d is not None]
    if not degs:
        return None
    ws = list(weights) if weights is not None else [1.0] * len(degs)
    if len(ws) != len(degs) or sum(ws) <= 0:
        ws = [1.0] * len(degs)
    x = sum(w * math.cos(math.radians(d)) for d, w in zip(degs, ws, strict=True))
    y = sum(w * math.sin(math.radians(d)) for d, w in zip(degs, ws, strict=True))
    if math.hypot(x, y) < 1e-6 * sum(ws):
        return None
    return round(math.degrees(math.atan2(y, x)), 1) % 360.0


def compass(deg: float | None) -> str:
    """16-point compass name, or '' for no direction."""
    if deg is None:
        return ""
    return POINTS[int(((deg % 360) + 11.25) // 22.5) % 16]
