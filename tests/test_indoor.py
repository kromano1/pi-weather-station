"""Indoor readings: the Rainbow HAT's BMP280, from the display to the station's log."""
import json
import time

from conftest import https_client, login
from weatherstation import db, display, indoor
from weatherstation.display_connection import ConnectionStore
from weatherstation.display_settings import DisplaySettings
from weatherstation.exports.homeassistant import discovery_messages
from weatherstation.publisher import IndoorReadings

ENV = {"MQTT_HOST": "", "MQTT_TOPIC": "weather/outdoor"}


# ---- checking a message ---------------------------------------------------------------
def test_parse_keeps_sane_values_and_drops_the_rest():
    assert indoor.parse(b'{"temp_c": 21.456, "pressure_hpa": 1004.2}') == {"temp_c": 21.46, "pressure_hpa": 1004.2}
    assert indoor.parse(b'{"temp_c": 99, "pressure_hpa": 1004}') == {"temp_c": None, "pressure_hpa": 1004.0}
    for bad in (b"", b"[]", b"nope", b'{"temp_c": true}', b'{"temp_c": NaN}', b'{"pressure_hpa": 5}',
                b'{"temp_c": 20, "x": "' + b"a" * 600 + b'"}'):
        assert indoor.parse(bad) is None, bad


def test_median_of_three_ignores_a_torn_or_failed_read():
    assert indoor.median3([21.0, 85.3, 21.1]) == 21.1
    assert indoor.median3([None, 21.0, None]) == 21.0
    assert indoor.median3([None, None, None]) is None


# ---- the station ----------------------------------------------------------------------
def test_station_stores_indoor_readings_and_the_dashboard_gets_them(tmp_path):
    r = IndoorReadings(tmp_path / "weather.db")
    now = time.time()
    assert r.receive(b'{"temp_c": 20.5, "pressure_hpa": 1003.9}', now)
    assert not r.receive(b"garbage", now)
    conn = db.connect(tmp_path / "weather.db")
    got = db.latest_indoor(conn, max_age=900)
    assert got["temp_c"] == 20.5 and got["pressure_hpa"] == 1003.9
    assert db.latest_indoor(conn, max_age=900, now=int(now) + 3600) is None     # too old
    db.insert(conn, int(now), {"temp_c": 2.0})
    h = db.history(conn, "6h", now=int(now) + 10)
    assert h["indoor_temp_c"][-1] == 20.5 and len(h["indoor_temp_c"]) == len(h["t"])


def test_dashboard_works_on_a_database_from_before_the_indoor_table(tmp_path):
    import sqlite3
    old = sqlite3.connect(tmp_path / "old.db")
    old.execute("CREATE TABLE readings (ts INTEGER PRIMARY KEY, temp_c REAL)")
    old.close()
    ro = db.connect(tmp_path / "old.db", readonly=True)
    assert db.latest_indoor(ro) is None and db.indoor_history(ro, "24h") == {}


def test_indoor_pressure_stands_in_only_while_the_outdoor_barometer_is_missing(tmp_path):
    r = IndoorReadings(tmp_path / "weather.db")
    now = time.time()
    assert r.fill_pressure({"temp_c": 3.0}, now) == {"temp_c": 3.0}          # nothing indoors yet
    r.receive(b'{"temp_c": 20.0, "pressure_hpa": 1001.5}', now)
    assert r.fill_pressure({"temp_c": 3.0}, now + 60)["pressure_hpa"] == 1001.5 and r.standing_in
    assert r.fill_pressure({"pressure_hpa": 1002.0}, now + 120)["pressure_hpa"] == 1002.0
    assert not r.standing_in                                                  # outdoor one is back
    assert "pressure_hpa" not in r.fill_pressure({"temp_c": 3.0}, now + 3600)  # indoor one too old
    assert "pressure_hpa" not in r.fill_pressure({"temp_c": 3.0}, now - 3600)  # a late Lite reading


def test_home_assistant_gets_indoor_sensors():
    msgs = dict(discovery_messages("weather/outdoor", "homeassistant", "pi", "Station"))
    cfg = json.loads(msgs["homeassistant/sensor/pi/indoor_temp_c/config"])
    assert cfg["state_topic"] == "weather/outdoor/indoor" and cfg["device_class"] == "temperature"
    assert "homeassistant/sensor/pi/indoor_pressure_hpa/config" in msgs


def test_api_latest_includes_a_recent_indoor_reading(app, client, tmp_path):
    login(client)
    assert client.get("/api/latest").get_json()["indoor"] is None
    conn = db.connect(tmp_path / "weather.db")
    db.insert_indoor(conn, int(time.time()) - 30, 21.2, 1002.0)
    got = client.get("/api/latest").get_json()["indoor"]
    assert got["temp_c"] == 21.2 and 25 <= got["age_seconds"] <= 60
    assert "indoor_temp_c" in client.get("/api/history?range=6h").get_json()


# ---- the display ----------------------------------------------------------------------
class Hat:
    class weather:
        temps = [21.0, 87.0, 21.2]       # one torn read
        n = 0

        @classmethod
        def temperature(cls):
            cls.n += 1
            return cls.temps[(cls.n - 1) % 3]

        @staticmethod
        def pressure():
            return 1003.45


class Store:
    def __init__(self, s):
        self.s = s

    def load(self):
        return self.s


def hat_display(s):
    from test_display_backup import make_display
    d = make_display(s)
    d.rh, d.indoor = Hat, None
    return d


class Client:
    def __init__(self):
        self.sent = []

    def publish(self, topic, payload, qos=0, retain=False):
        self.sent.append((topic, json.loads(payload), retain))


def test_display_reads_corrects_shows_and_sends_the_indoor_reading(tmp_path):
    Hat.weather.n = 0
    d = hat_display(DisplaySettings(indoor_offset_c=-3.5))
    sup = display.Supervisor(d, ConnectionStore(tmp_path, ENV), tmp_path)
    sup.client, sup.link["connected"] = Client(), True
    now = time.time()
    sup.check_indoor(now)
    assert d.indoor["raw_temp_c"] == 21.2 and d.indoor["temp_c"] == 17.7          # median, then corrected
    assert sup.client.sent == [("weather/outdoor/indoor", {"temp_c": 17.7, "pressure_hpa": 1003.45}, True)]
    assert d.indoor_temp(now + 10) == 17.7 and d.indoor_temp(now + 1000) is None
    sup.check_indoor(now + 10)                    # not again until a minute has passed
    assert len(sup.client.sent) == 1
    sup.write_status(now)
    st = json.loads((tmp_path / "display_status.json").read_text())
    assert st["indoor"]["temp_c"] == 17.7 and st["indoor"]["sent"] == int(now)


def test_display_keeps_indoor_readings_to_itself_when_told_to_or_not_connected(tmp_path):
    d = hat_display(DisplaySettings(indoor_send=False))
    sup = display.Supervisor(d, ConnectionStore(tmp_path, ENV), tmp_path)
    sup.client, sup.link["connected"] = Client(), True
    sup.check_indoor(time.time())
    assert d.indoor is not None and sup.client.sent == []
    d2 = hat_display(DisplaySettings())
    sup2 = display.Supervisor(d2, ConnectionStore(tmp_path, ENV), tmp_path)
    sup2.check_indoor(time.time())               # no station: kept for the inside page
    assert d2.indoor is not None and sup2.indoor_sent is None


def test_screens_without_a_sensor_send_nothing(tmp_path):
    from weatherstation import panels
    from weatherstation.config import DisplayConfig
    feed = panels.HeadlessFeed(DisplayConfig("imperial", 40, 32, 22, 7, 300), Store(DisplaySettings()))
    sup = display.Supervisor(feed, ConnectionStore(tmp_path, ENV), tmp_path)
    sup.client, sup.link["connected"] = Client(), True
    feed.topic = "weather/outdoor"
    sup.check_indoor(time.time())
    assert feed.indoor is None and sup.client.sent == []


def test_settings_page_saves_the_correction_in_the_display_units(tmp_path):
    from conftest import csrf_from
    from weatherstation.auth import AuthStore
    from weatherstation.config import WebConfig
    from weatherstation.display_settings import SettingsStore
    import os
    os.environ["DISPLAY_TYPE"] = "rainbowhat"
    AuthStore(tmp_path).set("admin", "correct horse battery")
    from weatherstation.web import create_app
    c = https_client(create_app(WebConfig(db_path=tmp_path / "x.db", state_dir=tmp_path, units="imperial",
                                          session_hours=12, station_name="T", display_mode="only"),
                                testing=True))
    login(c)
    page = c.get("/display").get_data(as_text=True)
    assert "Indoor sensor" in page and "Temperature correction (°F)" in page
    r = c.post("/display", data={"csrf": csrf_from(page), "indoor_shown": "1", "indoor_units": "imperial",
                                 "indoor_offset_c": "-9"})
    assert r.status_code == 302
    s = SettingsStore(tmp_path).load()
    assert s.indoor_offset_c == -5.0 and s.indoor_send is False       # box unticked
    r = c.post("/display", data={"csrf": csrf_from(page), "indoor_shown": "1", "indoor_units": "imperial",
                                 "indoor_send": "on", "indoor_offset_c": "99"})
    assert r.status_code == 302 and SettingsStore(tmp_path).load().indoor_offset_c == 55.0   # no limit
    field = page.split('name="indoor_offset_c"')[1].split(">")[0]
    assert "min=" not in field and "max=" not in field
    for bad in ("nan", "inf", "-inf", "1e999", "warm", ""):
        r = c.post("/display", data={"csrf": csrf_from(page), "indoor_shown": "1", "indoor_units": "imperial",
                                     "indoor_offset_c": bad})
        assert r.status_code == 400 and SettingsStore(tmp_path).load().indoor_offset_c == 55.0, bad
