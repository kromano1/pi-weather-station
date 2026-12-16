"""Wind vane maths, the online direction, the DIR page and the LEDs that follow the page."""
import json
import sqlite3
import time

import pytest

from weatherstation import db, display, fallback, vane
from weatherstation.display_settings import PAGES, DisplaySettings, SettingsStore

from test_display_backup import STATION, make_display


# ---- vane maths -------------------------------------------------------------------
def test_every_resistor_position_reads_back_as_its_own_direction():
    for i, ohms in enumerate(vane.RESISTOR_OHMS):
        deg = i * 22.5
        volts = 3.3 * ohms / (ohms + 10000)
        assert vane.resistor_direction(volts, 3.3, 10000) == deg


def test_pot_vane_and_offset():
    assert vane.direction(1.65, "pot", 3.3, 10000, 0) == pytest.approx(180.0, abs=0.5)
    assert vane.direction(0.0, "pot", 3.3, 10000, -10) == pytest.approx(350.0, abs=0.5)


def test_mean_direction_wraps_round_north_and_gives_up_when_they_cancel():
    assert vane.mean_direction([350, 10]) == 0.0
    assert vane.mean_direction([90, 270]) is None
    assert vane.mean_direction([80, 100, 270], [5, 5, 0.1]) == pytest.approx(90.0, abs=1)
    assert vane.mean_direction([]) is None


def test_compass_points():
    assert [vane.compass(d) for d in (0, 11.2, 11.3, 90, 202.5, 348, 359.9)] == \
        ["N", "N", "NNE", "E", "SSW", "NNW", "N"]


# ---- station side ---------------------------------------------------------------
def test_station_record_carries_a_speed_weighted_direction_only_with_a_vane():
    from weatherstation.publisher import build_record
    env = {"temp_c": 5.0, "humidity": 50.0, "pressure_hpa": 1000.0, "gas_ohms": 1.0}
    r = build_record(env, [2.0, 2.0, 0.0], 0, host_health=False, dirs=[80, 100, 270])
    assert r["wind_dir_deg"] == pytest.approx(90.0, abs=1)
    assert "wind_dir_deg" not in build_record(env, [2.0], 0, host_health=False) or \
        build_record(env, [2.0], 0, host_health=False)["wind_dir_deg"] is None


def test_vane_config_is_checked(monkeypatch):
    from weatherstation.config import ConfigError, _vane_from_env
    monkeypatch.delenv("WIND_VANE_CHANNEL", raising=False)
    assert _vane_from_env()["vane_channel"] == -1
    monkeypatch.setenv("WIND_VANE_CHANNEL", "1")
    monkeypatch.setenv("WIND_VANE_OFFSET", "12.5")
    got = _vane_from_env()
    assert got["vane_channel"] == 1 and got["vane_offset_deg"] == 12.5 and got["vane_type"] == "resistor"
    monkeypatch.setenv("WIND_VANE_CHANNEL", "0")         # the anemometer's input
    with pytest.raises(ConfigError):
        _vane_from_env()
    monkeypatch.setenv("WIND_VANE_CHANNEL", "2")
    monkeypatch.setenv("WIND_VANE_TYPE", "magic")
    with pytest.raises(ConfigError):
        _vane_from_env()


def test_home_assistant_direction_sensor_only_with_a_vane():
    from weatherstation.exports.homeassistant import discovery_messages
    with_vane = [json.loads(c) for _, c in discovery_messages("w/o", "homeassistant", "pi", "S", vane=True)]
    assert any(c["unique_id"].endswith("wind_dir_deg") for c in with_vane)
    without = [json.loads(c) for _, c in discovery_messages("w/o", "homeassistant", "pi", "S")]
    assert not any(c["unique_id"].endswith("wind_dir_deg") for c in without)


def test_csv_export_works_before_the_station_adds_the_column(tmp_path):
    conn = sqlite3.connect(tmp_path / "old.db")
    conn.execute("CREATE TABLE readings (ts INTEGER, temp_c REAL)")
    for f in db.FIELDS:
        if f not in ("temp_c", "wind_dir_deg"):
            conn.execute(f"ALTER TABLE readings ADD COLUMN {f} REAL")
    conn.execute("INSERT INTO readings (ts, temp_c) VALUES (100, 4.0)")
    conn.row_factory = sqlite3.Row
    row = db.export_rows(conn, 0).fetchone()
    assert row["temp_c"] == 4.0 and row["wind_dir_deg"] is None


# ---- online direction -------------------------------------------------------------
def test_backup_sources_give_the_wind_direction():
    from test_display_backup import OPEN_METEO
    js = json.loads(json.dumps(OPEN_METEO))
    js["current"]["wind_direction_10m"] = 225
    assert fallback.parse_open_meteo(js)[0]["wind_dir_deg"] == 225.0
    js["current"]["wind_direction_10m"] = 400                   # out of range: dropped
    assert fallback.parse_open_meteo(js)[0]["wind_dir_deg"] is None
    nws = {"properties": {"temperature": {"unitCode": "wmoUnit:degC", "value": 3.0},
                          "windDirection": {"unitCode": "wmoUnit:degree_(angle)", "value": 310}}}
    assert fallback.parse_nws_observation(nws)["wind_dir_deg"] == 310.0


def test_direction_comes_from_the_vane_else_a_fresh_backup_reading():
    d = make_display(DisplaySettings())
    now = time.time()
    assert d.wind_direction(dict(STATION, wind_dir_deg=45.0), now) == 45.0
    assert d.wind_direction(dict(STATION), now) is None
    d.backup, d.backup_rx = dict(STATION, wind_dir_deg=200.0), now - 600
    assert d.wind_direction(dict(STATION), now) == 200.0
    d.backup_rx = now - 2 * 3600                                # too old
    assert d.wind_direction(dict(STATION), now) is None


def test_backup_is_fetched_for_the_direction_only_when_the_station_has_no_vane():
    s = DisplaySettings(fallback="open-meteo", latitude=42.5, longitude=-71.0)
    assert display.needs_direction(s, dict(STATION))
    assert not display.needs_direction(s, dict(STATION, wind_dir_deg=10.0))
    lite = dict(STATION, wind_ms=None, gust_ms=None, cpu_temp_c=None)
    assert not display.needs_direction(s, lite)                 # no anemometer either
    assert not display.needs_direction(DisplaySettings(fallback="off", latitude=1, longitude=1), STATION)
    no_dir = DisplaySettings(fallback="open-meteo", latitude=42.5, longitude=-71.0,
                             pages=tuple(p for p in PAGES if p != "dir"))
    assert not display.needs_direction(no_dir, STATION)


# ---- the DIR page ----------------------------------------------------------------
def test_dir_page_follows_the_wind_pages():
    labels = [p for p in display.pages(STATION, True, None, None, tuple(PAGES), direction=300.0)]
    i = [p[0] for p in labels].index("GUST")
    assert labels[i + 1] == ("DIR", "WNW", False)
    assert "DIR" not in [p[0] for p in display.pages(STATION, True, None, None, tuple(PAGES))]


def test_new_pages_appear_for_settings_saved_before_them(tmp_path):
    store = SettingsStore(tmp_path, DisplaySettings())
    store.path.write_text(json.dumps({"pages": ["temp", "wind"]}))   # older file
    assert store.load().pages == ("temp", "wind", "dir")
    store.save({"pages": ["temp", "wind"]})                          # turned off since: stays off
    assert SettingsStore(tmp_path, DisplaySettings()).load().pages == ("temp", "wind")


# ---- LEDs ------------------------------------------------------------------------
def lit(pattern):
    return [i for i, c in enumerate(pattern) if max(c) > 100]


def test_compass_leds_put_west_left_and_east_right():
    assert lit(display.compass_leds(0)) == [3] and lit(display.compass_leds(180)) == [3]
    assert lit(display.compass_leds(270)) == [0] and lit(display.compass_leds(90)) == [6]
    assert lit(display.compass_leds(45)) == [5] and lit(display.compass_leds(315)) == [1]
    assert lit(display.compass_leds(135)) == [5] and lit(display.compass_leds(225)) == [1]
    assert display.compass_leds(10)[3] == display.NORTHERLY
    assert display.compass_leds(170)[3] == display.SOUTHERLY


def test_speed_leds_fill_from_the_left_one_per_5_mph():
    def count(mph):
        return sum(1 for c in display.speed_leds(mph / 2.23694) if c != (0, 0, 0))
    assert [count(m) for m in (0, 0.5, 4, 6, 12, 30, 31, 80)] == [1, 1, 1, 2, 3, 6, 7, 7]
    calm = display.speed_leds(0)
    assert calm[0] == (0, 60, 0)
    assert display.speed_leds(40)[0] == (0, 255, 0) and display.speed_leds(40)[6] == (255, 0, 0)


def test_led_pattern_follows_the_page():
    d = dict(STATION, temp_c=-10.0)
    assert display.led_pattern("WIND", d) == display.speed_leds(STATION["wind_ms"])
    assert display.led_pattern("GUST", d) == display.speed_leds(STATION["gust_ms"])
    assert display.led_pattern("DIR", d, direction=90.0) == display.compass_leds(90.0)
    assert display.led_pattern("IN T", d, inside_c=21.0) == [display.temp_colour(display.c_to_f(21.0))] * 7
    temp = display.led_pattern("HUM", d, backup=True)
    assert temp[0] == (255, 0, 255) and temp[1:] == [display.temp_colour(14.0)] * 6
    assert display.led_pattern("WIND", dict(d, wind_ms=None))[3] == display.temp_colour(14.0)


def test_led_driver_draws_left_to_right():
    d = make_display(DisplaySettings())
    px = {}

    class Rb:
        def clear(self): px.clear()
        def set_pixel(self, i, r, g, b, brightness): px[i] = (r, g, b)
        def show(self): pass

    d.rh = type("H", (), {"rainbow": Rb()})
    d.leds(display.compass_leds(270), 0.1)          # west: leftmost, which is pixel 6
    assert px[6] == display.NORTHERLY
    d.leds(None, 0.1)                               # no reading: middle LED red
    assert px == {3: (255, 0, 0)}


# ---- uploads ---------------------------------------------------------------------
def test_uploads_send_the_vane_direction_when_there_is_one():
    from weatherstation.exports import targets
    rec = {"temp_c": 0.0, "humidity": 50.0, "pressure_sl_hpa": 1013.2, "wind_ms": 2.0, "gust_ms": 4.0}
    assert "winddir" not in targets.wu_params(rec, 0)
    assert targets.wu_params(dict(rec, wind_dir_deg=271.6), 0)["winddir"] == "272"
    assert "_.../" in targets.cwop_packet("FW1234", 1, 1, rec, 0)
    assert "_045/" in targets.cwop_packet("FW1234", 1, 1, dict(rec, wind_dir_deg=45.2), 0)
    assert "_360/" in targets.cwop_packet("FW1234", 1, 1, dict(rec, wind_dir_deg=359.8), 0)
