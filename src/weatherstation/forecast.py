"""Local forecasting from the station's own sensors.

- Zambretti barometer forecast: the classic 1915 forecaster that turns
  sea-level pressure, its 3-hour trend and the season into one of 26 short
  forecasts for the next ~12 hours. This station has no wind vane, so the
  wind-direction correction is left out. Treat it as a hint, not a forecast.
- Rain or snow: when precipitation is expected, the wet-bulb temperature
  (from temperature and humidity) decides between rain, a mix and snow.
- A compact summary (local + NWS) for MQTT, the indoor display and Home Assistant.
"""
from __future__ import annotations

import hashlib
import math
import re
import time

# (text, icon, precipitation level 0 none .. 3 heavy/stormy)
ZAMBRETTI = (
    ("Settled fine", "sun", 0),                          # A
    ("Fine weather", "sun", 0),                          # B
    ("Becoming fine", "sun", 0),                         # C
    ("Fine, becoming less settled", "partly", 0),        # D
    ("Fine, possible showers", "partly", 1),             # E
    ("Fairly fine, improving", "partly", 0),             # F
    ("Fairly fine, possible showers early", "partly", 1),  # G
    ("Fairly fine, showery later", "partly", 1),         # H
    ("Showery early, improving", "rain", 1),             # I
    ("Changeable, mending", "partly", 1),                # J
    ("Fairly fine, showers likely", "rain", 2),          # K
    ("Rather unsettled, clearing later", "cloud", 1),    # L
    ("Unsettled, probably improving", "cloud", 1),       # M
    ("Showery, bright intervals", "rain", 2),            # N
    ("Showery, becoming less settled", "rain", 2),       # O
    ("Changeable, some rain", "rain", 2),                # P
    ("Unsettled, short fine intervals", "cloud", 2),     # Q
    ("Unsettled, rain later", "rain", 2),                # R
    ("Unsettled, some rain", "rain", 2),                 # S
    ("Mostly very unsettled", "rain", 2),                # T
    ("Occasional rain, worsening", "rain", 2),           # U
    ("Rain at times, very unsettled", "rain", 3),        # V
    ("Rain at frequent intervals", "rain", 3),           # W
    ("Rain, very unsettled", "rain", 3),                 # X
    ("Stormy, may improve", "storm", 3),                 # Y
    ("Stormy, much rain", "storm", 3),                   # Z
)
# Index into ZAMBRETTI for each of 22 pressure bands (950-1050 hPa).
RISING = (25, 25, 25, 24, 24, 19, 16, 12, 11, 9, 8, 6, 5, 2, 1, 1, 0, 0, 0, 0, 0, 0)
STEADY = (25, 25, 25, 25, 25, 25, 23, 23, 22, 18, 15, 13, 10, 4, 1, 1, 0, 0, 0, 0, 0, 0)
FALLING = (25, 25, 25, 25, 25, 25, 25, 25, 23, 23, 21, 20, 17, 14, 7, 3, 1, 1, 1, 0, 0, 0)
TREND_HPA = 1.6  # change over 3 hours that counts as rising or falling


def zambretti(pressure_sl_hpa: float | None, trend_3h: float | None, month: int,
              southern: bool = False) -> dict | None:
    if pressure_sl_hpa is None or not math.isfinite(pressure_sl_hpa):
        return None
    trend = "steady"
    if trend_3h is not None and math.isfinite(trend_3h):
        trend = "rising" if trend_3h >= TREND_HPA else "falling" if trend_3h <= -TREND_HPA else "steady"
    summer = 4 <= month <= 9
    if southern:
        summer = not summer
    z = pressure_sl_hpa
    if summer and trend == "rising":
        z += 7.0
    elif summer and trend == "falling":
        z -= 7.0
    band = int((min(max(z, 950.0), 1049.99) - 950.0) / (100 / 22))
    band = max(0, min(band, 21))
    table = RISING if trend == "rising" else FALLING if trend == "falling" else STEADY
    idx = table[band]
    text, icon, precip = ZAMBRETTI[idx]
    return {"letter": chr(65 + idx), "text": text, "icon": icon, "precip": precip, "trend": trend,
            "trend_known": trend_3h is not None}


def wet_bulb_c(temp_c: float, rh: float) -> float:
    """Stull (2011) wet-bulb approximation; good to about ±1 °C for normal conditions."""
    rh = max(5.0, min(rh, 99.0))
    t = temp_c
    return (t * math.atan(0.151977 * math.sqrt(rh + 8.313659)) + math.atan(t + rh)
            - math.atan(rh - 1.676331) + 0.00391838 * rh ** 1.5 * math.atan(0.023101 * rh) - 4.686035)


def precip_type(temp_c: float | None, rh: float | None) -> str | None:
    """'snow', 'mix' or 'rain' if precipitation fell now, judged at ground level."""
    if temp_c is None or not math.isfinite(temp_c):
        return None
    if temp_c > 6:
        return "rain"
    tw = wet_bulb_c(temp_c, rh if rh is not None and math.isfinite(rh) else 90.0)
    if tw <= 0.5:
        return "snow"
    if tw <= 1.5:
        return "mix"
    return "rain"


TYPE_WORD = {"snow": "Snow", "mix": "Rain and snow", "rain": "Rain", "ice": "Freezing rain or sleet",
             "storm": "Thunderstorms"}
PRECIP_WORD = {0: "Dry", 1: "possible", 2: "likely", 3: "likely, heavy at times"}


def local_outlook(latest: dict | None, trend_3h: float | None, month: int | None = None) -> dict | None:
    """Barometer forecast plus what would fall, from the newest reading."""
    if not latest:
        return None
    month = month or time.localtime().tm_mon
    z = zambretti(latest.get("pressure_sl_hpa"), trend_3h, month)
    if z is None:
        return None
    kind = precip_type(latest.get("temp_c"), latest.get("humidity"))
    if z["precip"] == 0:
        chance = "Dry"
    else:
        chance = f"{TYPE_WORD.get(kind, 'Rain')} {PRECIP_WORD[z['precip']]}"
    icon = z["icon"]
    if z["precip"] >= 2 and kind in ("snow", "mix") and icon in ("rain", "storm", "cloud"):
        icon = kind
    return {**z, "type": kind, "chance": chance, "icon": icon}


# ---- NWS text helpers -----------------------------------------------------------
def nws_type(text: str) -> str | None:
    """Precipitation type named in an NWS short forecast, if any."""
    t = text.lower()
    snow = bool(re.search(r"snow|flurr|blizzard", t))
    rain = bool(re.search(r"rain|shower|drizzle", t))
    if re.search(r"sleet|freezing|ice pellets|wintry mix", t):
        return "ice"
    if re.search(r"thunder|t-storm", t):
        return "storm"
    if snow and rain:
        return "mix"
    if snow:
        return "snow"
    if rain:
        return "rain"
    return None


def nws_icon(text: str, daytime: bool = True) -> str:
    kind = nws_type(text)
    if kind:
        return kind
    t = text.lower()
    if re.search(r"fog|haze|smoke|mist", t):
        return "fog"
    if re.search(r"wind|breezy|blustery", t) and "cloud" not in t:
        return "wind"
    if re.search(r"partly|mostly sunny|mostly clear", t):
        return "partly"
    if re.search(r"cloud|overcast", t):
        return "cloud"
    return "sun" if daytime else "moon"


def alert_id(raw_id: str) -> str:
    return hashlib.sha256(raw_id.encode()).hexdigest()[:12]


def is_warning(alert: dict) -> bool:
    """Alerts loud enough to beep about: warnings and anything severe or extreme."""
    return (alert.get("severity") in ("Extreme", "Severe")
            or str(alert.get("event", "")).endswith("Warning"))


def summary(local: dict | None, nws: dict | None, now: float | None = None) -> dict:
    """Compact forecast for MQTT (indoor display, Home Assistant). Under 2 KB."""
    now = now or time.time()
    out: dict = {"ts": int(now), "local": None, "next12": None, "alerts": []}
    if local:
        out["local"] = {"text": local["text"], "precip": local["precip"], "type": local["type"],
                        "trend": local["trend"]}
    fresh = nws and isinstance(nws.get("updated"), (int, float)) and now - nws["updated"] < 6 * 3600
    if fresh:
        hours = [h for h in nws.get("hourly") or [] if now - 3600 <= h.get("t", 0) <= now + 12 * 3600]
        pops = [h["pop"] for h in hours if isinstance(h.get("pop"), (int, float))]
        texts = " ".join(h.get("short", "") for h in hours if (h.get("pop") or 0) >= 30)
        periods = nws.get("periods") or []
        short = periods[0]["short"][:60] if periods else ""
        out["next12"] = {"pop": int(max(pops)) if pops else None,
                         "type": nws_type(texts) or nws_type(short), "short": short}
        for a in (nws.get("alerts") or [])[:5]:
            if isinstance(a.get("expires"), (int, float)) and a["expires"] < now:
                continue
            out["alerts"].append({"id": a["id"], "event": a["event"][:60], "severity": a.get("severity"),
                                  "warning": is_warning(a)})
    return out
