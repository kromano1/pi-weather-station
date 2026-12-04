"""Tests for the barometer forecast, rain/snow logic, NWS parsing and the display."""
import json
import time
from datetime import datetime, timezone

import pytest

from weatherstation import db, display, forecast, publisher
from weatherstation.exports import homeassistant, nws

from conftest import login


def test_zambretti_classic_cases():
    # High, rising pressure: settled.
    assert forecast.zambretti(1035, 2.5, 1)["text"] == "Settled fine"
    # Low, falling pressure: stormy.
    z = forecast.zambretti(975, -3.0, 1)
    assert z["text"].startswith("Stormy") and z["precip"] == 3 and z["trend"] == "falling"
    # Middle, steady: changeable territory.
    assert forecast.zambretti(1005, 0.2, 1)["trend"] == "steady"
    # Out-of-range pressures are clamped, not errors.
    assert forecast.zambretti(1080, 0, 1)["letter"] == "A"
    assert forecast.zambretti(900, 0, 1)["letter"] == "Z"
    assert forecast.zambretti(None, 0, 1) is None
    # Unknown trend counts as steady but is flagged.
    assert forecast.zambretti(1010, None, 6)["trend_known"] is False


def test_zambretti_season_shifts_falling_pressure():
    winter = forecast.zambretti(1012, -2, 1)
    summer = forecast.zambretti(1012, -2, 7)
    assert summer["letter"] >= winter["letter"]  # summer falls look wetter at the same pressure


@pytest.mark.parametrize("temp,rh,expected", [
    (-5, 80, "snow"), (0.5, 70, "snow"), (1.5, 95, "mix"), (3.0, 95, "rain"), (2.0, 40, "snow"), (10, 90, "rain"),
])
def test_precip_type(temp, rh, expected):
    assert forecast.precip_type(temp, rh) == expected


def test_local_outlook_uses_snow_when_cold():
    out = forecast.local_outlook({"temp_c": -2.0, "humidity": 90, "pressure_sl_hpa": 990}, -4.0, 1)
    assert out["type"] == "snow" and out["icon"] == "snow" and out["chance"].startswith("Snow likely")
    dry = forecast.local_outlook({"temp_c": 10.0, "humidity": 50, "pressure_sl_hpa": 1035}, 2.0, 1)
    assert dry["chance"] == "Dry" and dry["icon"] == "sun"


@pytest.mark.parametrize("text,kind,icon", [
    ("Chance Light Snow", "snow", "snow"), ("Rain And Snow Showers", "mix", "mix"),
    ("Freezing Rain", "ice", "ice"), ("Chance Showers And Thunderstorms", "storm", "storm"),
    ("Mostly Cloudy", None, "cloud"), ("Partly Sunny", None, "partly"), ("Patchy Fog", None, "fog"),
    ("Clear", None, "moon"),
])
def test_nws_text(text, kind, icon):
    assert forecast.nws_type(text) == kind
    assert forecast.nws_icon(text, daytime=False) == icon


def iso(ts):
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()


def nws_fixture(now):
    hours = [{"startTime": iso(now + i * 3600), "temperature": 30 + i, "temperatureUnit": "F",
              "isDaytime": True, "shortForecast": "Snow Likely" if i < 6 else "Cloudy",
              "probabilityOfPrecipitation": {"unitCode": "wmoUnit:percent", "value": 70 if i < 6 else 10}}
             for i in range(60)]
    periods = [{"name": "Tonight", "startTime": iso(now), "endTime": iso(now + 12 * 3600), "isDaytime": False,
                "temperature": 25, "temperatureUnit": "F", "windSpeed": "10 mph", "windDirection": "NE",
                "shortForecast": "Snow Likely", "detailedForecast": "Snow likely after 9pm. <b>1 to 3 inches.</b>",
                "probabilityOfPrecipitation": {"value": 70}},
               {"name": "Saturday", "startTime": "garbage", "isDaytime": True, "temperature": "hot",
                "shortForecast": 5}]
    alerts = {"features": [
        {"properties": {"id": "urn:oid:2.49.0.1.840.0.abc", "event": "Winter Storm Warning", "severity": "Severe",
                        "headline": "Winter Storm Warning issued", "expires": iso(now + 86400),
                        "description": "Heavy snow\nexpected.", "instruction": "Avoid travel.", "areaDesc": "Anytown County"}},
        {"properties": {"id": "b", "event": "Special Weather Statement", "severity": "Bogus"}},
        "not a dict"]}
    return {"properties": {"periods": hours}}, {"properties": {"periods": periods}}, alerts


def test_nws_parsing_is_defensive():
    now = int(time.time())
    hourly_js, fc_js, alerts_js = nws_fixture(now)
    hourly = nws.parse_hourly(hourly_js)
    assert len(hourly) == 48 and hourly[0]["pop"] == 70 and hourly[0]["unit"] == "F"
    periods = nws.parse_forecast(fc_js)
    assert periods[0]["name"] == "Tonight" and periods[0]["pop"] == 70 and periods[0]["day"] is False
    assert periods[1]["start"] is None and periods[1]["temp"] is None and periods[1]["short"] == ""
    alerts = nws.parse_alerts(alerts_js)
    assert [a["event"] for a in alerts] == ["Winter Storm Warning", "Special Weather Statement"]
    assert alerts[1]["severity"] == "Unknown" and len(alerts[0]["id"]) == 12
    assert nws.parse_alerts({"features": "nope"}) == [] and nws.parse_forecast([]) == []


def test_nws_refuses_other_hosts():
    client = nws.Nws(39.74, -104.99)
    with pytest.raises(nws.NwsError):
        client.get("https://evil.example/points/1,1")
    with pytest.raises(ValueError):
        nws.Nws(95, 0)
    assert "(github.com" in nws.Nws(1, 1, "bad contact; rm").headers["User-Agent"]


def test_summary_and_display_round_trip():
    now = int(time.time())
    hourly_js, fc_js, alerts_js = nws_fixture(now)
    data = {"enabled": True, "updated": now, "periods": nws.parse_forecast(fc_js),
            "hourly": nws.parse_hourly(hourly_js), "alerts": nws.parse_alerts(alerts_js)}
    local = forecast.local_outlook({"temp_c": -1.0, "humidity": 85, "pressure_sl_hpa": 998}, -2.5, 12)
    s = forecast.summary(local, data, now)
    assert s["next12"]["pop"] == 70 and s["next12"]["type"] == "snow"
    assert s["alerts"][0]["warning"] is True and s["alerts"][1]["warning"] is False
    payload = json.dumps(s).encode()
    assert len(payload) < 2048
    fc = display.sanitize_forecast(payload)
    assert display.forecast_word(fc) == "SNOW"
    pages = display.pages({"temp_c": -1.0, "humidity": 85.0, "pressure_sl_hpa": 998.0, "wind_ms": 3.0,
                           "gust_ms": 6.0}, True, None, fc)
    labels = [p[0] for p in pages]
    assert labels[0] == "ALRT" and ("FCST", "SNOW", False) in pages and ("PCPN", "70%", False) in pages
    assert all(len(p[1]) <= 4 or p[2] for p in pages)
    # Stale NWS data is ignored; the barometer still answers.
    old = dict(data, updated=now - 7 * 3600)
    s2 = forecast.summary(local, old, now)
    assert s2["next12"] is None and s2["alerts"] == []
    assert display.forecast_word(display.sanitize_forecast(json.dumps(s2).encode())) in ("SNOW", "CHNG", "MIX")


def test_display_rejects_bad_forecast():
    assert display.sanitize_forecast(b"[1,2]") is None
    assert display.sanitize_forecast(b"x" * 5000) is None
    fc = display.sanitize_forecast(json.dumps({
        "next12": {"pop": 400, "type": "lava"},
        "alerts": [{"id": "../../x", "event": "e"}, {"id": "abc123", "event": "Tornado\x1b[2J Warning",
                                                    "severity": "Extreme", "warning": True}]}).encode())
    assert fc["next12"] == {"pop": None, "type": None}
    assert len(fc["alerts"]) == 1 and fc["alerts"][0]["event"] == "Tornado[2J Warning"
    assert display.forecast_word(None) is None


def test_pressure_trend_ignores_gaps(tmp_path):
    conn = db.connect(tmp_path / "w.db")
    now = 1_800_000_000
    base = {f: None for f in db.FIELDS}
    db.insert(conn, now - 30 * 3600, dict(base, pressure_sl_hpa=1030.0))  # a day old: too old
    db.insert(conn, now, dict(base, pressure_sl_hpa=1010.0))
    assert db.pressure_trend_3h(conn, db.latest(conn)) is None
    db.insert(conn, now - 3 * 3600 - 600, dict(base, pressure_sl_hpa=1014.0))
    assert db.pressure_trend_3h(conn, db.latest(conn)) == -4.0


def test_publisher_forecast_summary(tmp_path, monkeypatch):
    conn = db.connect(tmp_path / "w.db")
    monkeypatch.setenv("STATE_DIR", str(tmp_path))
    rec = {f: None for f in db.FIELDS}
    rec.update(temp_c=-3.0, humidity=90.0, pressure_sl_hpa=985.0)
    s = publisher.forecast_summary(conn, int(time.time()), rec, tmp_path)
    assert s["local"]["type"] == "snow" and s["next12"] is None
    (tmp_path / "forecast.json").write_text("{not json")
    assert publisher.forecast_summary(conn, int(time.time()), rec, tmp_path)["local"]


def test_ha_forecast_sensors():
    msgs = dict(homeassistant.discovery_messages("weather/outdoor", "homeassistant", "pi", "x"))
    cfg = json.loads(msgs["homeassistant/sensor/pi/precip_chance_12h/config"])
    assert cfg["state_topic"] == "weather/outdoor/forecast" and cfg["unit_of_measurement"] == "%"


def test_forecast_api(client, tmp_path):
    login(client)
    js = client.get("/api/forecast").get_json()
    assert js["nws"] == {"enabled": False, "note": ""} and js["local"]["text"]
    now = int(time.time())
    (tmp_path / "forecast.json").write_text(json.dumps({"enabled": True, "updated": now, "periods": [],
                                                        "hourly": [], "alerts": [], "location": "Anytown"}))
    js = client.get("/api/forecast").get_json()
    assert js["nws"]["location"] == "Anytown"
    html = client.get("/").get_data(as_text=True)
    assert 'data-card="forecast"' in html and 'id="ch-outlook"' in html and 'id="nws-alerts"' in html


def test_forecast_api_needs_login(client):
    assert client.get("/api/forecast").status_code in (302, 401)
