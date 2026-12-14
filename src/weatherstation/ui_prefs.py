"""Dashboard appearance and layout settings, saved by the web app.

Stored as JSON in the state directory. Every value is checked against a
whitelist when loaded and when saved, so a damaged or hand-edited file can
never inject anything into the page: unknown keys are dropped and bad values
fall back to defaults.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

from .auth import _write_private

CARDS = {
    "now": "Current conditions",
    "forecast": "Forecast (barometer and NWS)",
    "wind": "Wind gauge",
    "humidity": "Humidity",
    "pressure": "Barometer",
    "air": "Air quality",
    "health": "Station health",
    "indoor": "Indoors (Rainbow HAT sensor)",
}
CHARTS = {
    "outlook": "Next 48 hours (NWS temperature and precipitation chance)",
    "temp": "Temperature and dew point",
    "humidity": "Humidity",
    "pressure": "Pressure",
    "wind": "Wind and gusts",
    "gas": "Air quality (gas resistance)",
    "cpu": "Station CPU temperature",
}

CHOICES = {
    "theme": ("auto", "light", "dark"),
    "accent": ("ocean", "sky", "teal", "forest", "sunset", "rose", "violet", "graphite"),
    "background": ("sky", "gradient", "plain"),
    "density": ("comfortable", "compact"),
    "units": ("imperial", "metric"),
    "pressure_unit": ("hPa", "inHg", "mmHg"),
    "time_format": ("auto", "12h", "24h"),
    "default_range": ("6h", "24h", "7d", "30d", "1y"),
    "chart_style": ("smooth", "straight", "stepped"),
    "chart_height": ("small", "medium", "large"),
    "chart_columns": ("auto", "1", "2", "3"),
}
REFRESH = (30, 60, 120, 300)
# Alert thresholds are stored in °C and m/s; None means off.
ALERT_LIMITS = {"frost_alert_c": (-60.0, 60.0), "heat_alert_c": (-60.0, 60.0),
                "gust_alert_ms": (0.0, 80.0)}
TITLE_MAX = 60


def defaults(units: str = "imperial") -> dict:
    return {
        "title": "",
        "theme": "auto", "accent": "ocean", "background": "sky", "density": "comfortable",
        "units": units if units in CHOICES["units"] else "imperial",
        "pressure_unit": "inHg" if units == "imperial" else "hPa",
        "time_format": "auto", "default_range": "24h", "refresh": 60,
        "chart_style": "smooth", "chart_fill": True, "chart_height": "medium",
        "chart_columns": "auto",
        "card_order": list(CARDS), "card_hidden": [],
        "chart_order": list(CHARTS), "chart_hidden": [],
        "frost_alert_c": 0.0, "heat_alert_c": None, "gust_alert_ms": None,
    }


def _order(value, allowed: dict) -> list[str]:
    """Known ids in the given order, without repeats, with any missing ones appended."""
    out: list[str] = []
    if isinstance(value, list):
        for item in value:
            if isinstance(item, str) and item in allowed and item not in out:
                out.append(item)
    return out + [k for k in allowed if k not in out]


def _subset(value, allowed: dict) -> list[str]:
    if not isinstance(value, list):
        return []
    return [k for k in allowed if k in value]


def _clean_title(value) -> str:
    if not isinstance(value, str):
        return ""
    text = " ".join(value.split())  # collapse whitespace and newlines
    text = "".join(ch for ch in text if ch.isprintable())
    return text[:TITLE_MAX]


def clean(raw: dict, units: str = "imperial") -> dict:
    """Return a complete, valid settings dict built from untrusted input."""
    out = defaults(units)
    if not isinstance(raw, dict):
        return out
    out["title"] = _clean_title(raw.get("title", ""))
    for key, options in CHOICES.items():
        if raw.get(key) in options:
            out[key] = raw[key]
    if raw.get("refresh") in REFRESH:
        out["refresh"] = raw["refresh"]
    if isinstance(raw.get("chart_fill"), bool):
        out["chart_fill"] = raw["chart_fill"]
    out["card_order"] = _order(raw.get("card_order"), CARDS)
    out["chart_order"] = _order(raw.get("chart_order"), CHARTS)
    out["card_hidden"] = _subset(raw.get("card_hidden"), CARDS)
    out["chart_hidden"] = _subset(raw.get("chart_hidden"), CHARTS)
    for key, (lo, hi) in ALERT_LIMITS.items():
        if key in raw:
            v = raw[key]
            if v is None:
                out[key] = None
            elif isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v):
                out[key] = round(min(max(float(v), lo), hi), 2)
    return out


def _num(text: str) -> float | None:
    text = (text or "").strip()
    if not text:
        return None
    if len(text) > 12:
        raise ValueError
    v = float(text)
    if not math.isfinite(v):
        raise ValueError
    return v


def from_form(form, units: str) -> tuple[dict, list[str]]:
    """Build settings from a submitted form. Returns (settings, errors)."""
    errors: list[str] = []
    raw: dict = {k: form.get(k) for k in CHOICES}
    raw["title"] = form.get("title", "")
    if len(raw["title"]) > TITLE_MAX:
        errors.append(f"Title must be {TITLE_MAX} characters or fewer.")
    try:
        raw["refresh"] = int(form.get("refresh", "60"))
    except ValueError:
        raw["refresh"] = 60
    raw["chart_fill"] = form.get("chart_fill") == "on"
    raw["card_order"] = form.get("card_order", "").split(",")
    raw["chart_order"] = form.get("chart_order", "").split(",")
    shown_cards = set(form.getlist("card_show"))
    shown_charts = set(form.getlist("chart_show"))
    raw["card_hidden"] = [k for k in CARDS if k not in shown_cards]
    raw["chart_hidden"] = [k for k in CHARTS if k not in shown_charts]
    # Thresholds are typed in the units the form was shown in.
    form_units = form.get("alert_units")
    if form_units not in CHOICES["units"]:
        form_units = units
    imperial = form_units == "imperial"
    for key, label in (("frost_alert_c", "Frost alert"), ("heat_alert_c", "Heat alert")):
        try:
            v = _num(form.get(key, ""))
            raw[key] = None if v is None else ((v - 32) * 5 / 9 if imperial else v)
        except ValueError:
            errors.append(f"{label} must be a number or blank.")
    try:
        v = _num(form.get("gust_alert_ms", ""))
        raw["gust_alert_ms"] = None if v is None else (v / 2.23694 if imperial else v)
        if v is not None and v < 0:
            errors.append("Gust alert can't be negative.")
    except ValueError:
        errors.append("Gust alert must be a number or blank.")
    return clean(raw, units), errors


class PrefsStore:
    def __init__(self, state_dir: Path, units: str):
        self.path = state_dir / "ui.json"
        self.units = units

    def load(self) -> dict:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raw = {}
        return clean(raw, self.units)

    def save(self, prefs: dict) -> None:
        data = json.dumps(clean(prefs, self.units), indent=1, sort_keys=True)
        _write_private(self.path, data.encode())

    def reset(self) -> None:
        try:
            self.path.unlink()
        except FileNotFoundError:
            pass


def display_alert(value_c_or_ms: float | None, kind: str, units: str) -> str:
    """Format a stored threshold for the form, in the user's units."""
    if value_c_or_ms is None:
        return ""
    if kind == "temp":
        v = value_c_or_ms * 9 / 5 + 32 if units == "imperial" else value_c_or_ms
    else:
        v = value_c_or_ms * 2.23694 if units == "imperial" else value_c_or_ms
    return f"{v:.1f}".rstrip("0").rstrip(".") if v % 1 else f"{v:.0f}"
