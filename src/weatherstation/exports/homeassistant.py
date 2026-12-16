"""Home Assistant MQTT discovery.

When HA_DISCOVERY=1, the station publishes retained config messages under
homeassistant/sensor/<node>/<field>/config. Home Assistant then creates the
sensors automatically, reading values from the existing station topic.
"""
from __future__ import annotations

import json
import re

from .. import __version__

SENSORS = (
    # field, name, unit, device_class, state_class, icon
    ("temp_c", "Temperature", "°C", "temperature", "measurement", None),
    ("humidity", "Humidity", "%", "humidity", "measurement", None),
    ("pressure_sl_hpa", "Pressure (sea level)", "hPa", "atmospheric_pressure", "measurement", None),
    ("pressure_hpa", "Pressure (station)", "hPa", "atmospheric_pressure", "measurement", None),
    ("wind_ms", "Wind speed", "m/s", "wind_speed", "measurement", None),
    ("gust_ms", "Wind gust", "m/s", "wind_speed", "measurement", "mdi:weather-windy"),
    ("gas_ohms", "Gas resistance", "Ω", None, "measurement", "mdi:air-filter"),
    ("cpu_temp_c", "CPU temperature", "°C", "temperature", "measurement", "mdi:chip"),
    ("battery_v", "Battery voltage (Lite node)", "V", "voltage", "measurement", "mdi:flash"),
    ("battery_pct", "Battery (Lite node)", "%", "battery", "measurement", "mdi:battery"),
    ("wind_dir_deg", "Wind direction", "°", None, "measurement", "mdi:compass-outline"),
)
# Sensors read from <topic>/forecast: (key, name, template, unit, icon)
FORECAST_SENSORS = (
    ("forecast_local", "Barometer forecast",
     "{{ value_json.local.text if value_json.local else 'unknown' }}", None, "mdi:weather-partly-cloudy"),
    ("precip_chance_12h", "Precipitation chance (12 h)",
     "{{ value_json.next12.pop if value_json.next12 and value_json.next12.pop is not none else 'unknown' }}",
     "%", "mdi:umbrella"),
    ("precip_type", "Expected precipitation",
     "{{ (value_json.next12.type if value_json.next12 and value_json.next12.type else "
     "(value_json.local.type if value_json.local and value_json.local.precip > 0 else 'none')) }}",
     None, "mdi:weather-snowy-rainy"),
    ("nws_alerts", "Weather alerts", "{{ value_json.alerts | length }}", None, "mdi:alert"),
)
# Sensors read from <topic>/indoor, sent by the indoor display's Rainbow HAT (BMP280):
# (key, name, field, unit, device_class)
INDOOR_SENSORS = (
    ("indoor_temp_c", "Indoor temperature", "temp_c", "°C", "temperature"),
    ("indoor_pressure_hpa", "Indoor pressure", "pressure_hpa", "hPa", "atmospheric_pressure"),
)
PREFIX_RE = re.compile(r"^[A-Za-z0-9_\-/]{1,64}$")


def node_id(hostname: str) -> str:
    return re.sub(r"[^a-z0-9_]", "_", hostname.lower())[:40] or "weather"


LITE_ONLY = {"battery_v", "battery_pct"}            # a Lite node's battery
FULL_ONLY = {"wind_ms", "gust_ms", "cpu_temp_c", "throttled"}   # anemometer and Pi health


def discovery_messages(state_topic: str, prefix: str, hostname: str,
                       station_name: str, lite: bool = False, vane: bool = False) -> list[tuple[str, str]]:
    if not PREFIX_RE.match(prefix) or "+" in prefix or "#" in prefix:
        raise ValueError("bad discovery prefix")
    node = node_id(hostname)
    device = {
        "identifiers": [f"pi_weather_{node}"],
        "name": station_name,
        "manufacturer": "pi-weather-station",
        "model": "Pico 2 W Lite weather station" if lite else "Raspberry Pi weather station",
        "sw_version": __version__,
    }
    out = []
    for field, name, unit, dev_class, state_class, icon in SENSORS:
        if field in (FULL_ONLY if lite else LITE_ONLY):
            continue
        if field == "wind_dir_deg" and (lite or not vane):   # only with a wind vane
            continue
        cfg = {
            "name": name,
            "unique_id": f"pi_weather_{node}_{field}",
            "object_id": f"{node}_{field}",
            "state_topic": state_topic,
            "value_template": "{{ value_json.%s }}" % field,
            "unit_of_measurement": unit,
            "state_class": state_class,
            "availability_topic": f"{state_topic}/status",
            "payload_available": "online",
            "payload_not_available": "offline",
            "expire_after": 900,
            "device": device,
        }
        if dev_class:
            cfg["device_class"] = dev_class
        if icon:
            cfg["icon"] = icon
        out.append((f"{prefix}/sensor/{node}/{field}/config", json.dumps(cfg, ensure_ascii=False)))
    for key, name, template, unit, icon in FORECAST_SENSORS:
        cfg = {
            "name": name,
            "unique_id": f"pi_weather_{node}_{key}",
            "object_id": f"{node}_{key}",
            "state_topic": f"{state_topic}/forecast",
            "value_template": template,
            "availability_topic": f"{state_topic}/status",
            "payload_available": "online",
            "payload_not_available": "offline",
            "icon": icon,
            "device": device,
        }
        if unit:
            cfg["unit_of_measurement"] = unit
            cfg["state_class"] = "measurement"
        if key == "nws_alerts":
            cfg["json_attributes_topic"] = f"{state_topic}/forecast"
            cfg["json_attributes_template"] = "{{ {'alerts': value_json.alerts} | tojson }}"
        out.append((f"{prefix}/sensor/{node}/{key}/config", json.dumps(cfg, ensure_ascii=False)))
    for key, name, field, unit, dev_class in INDOOR_SENSORS:
        # no availability topic: the display sends these, not the station; they go
        # unavailable 15 minutes after the display stops sending
        cfg = {
            "name": name,
            "unique_id": f"pi_weather_{node}_{key}",
            "object_id": f"{node}_{key}",
            "state_topic": f"{state_topic}/indoor",
            "value_template": "{{ value_json.%s }}" % field,
            "unit_of_measurement": unit,
            "device_class": dev_class,
            "state_class": "measurement",
            "expire_after": 900,
            "icon": "mdi:home-thermometer" if field == "temp_c" else "mdi:home-analytics",
            "device": device,
        }
        out.append((f"{prefix}/sensor/{node}/{key}/config", json.dumps(cfg, ensure_ascii=False)))
    return out
