"""Display: settings page connection, readings choice, and the backup weather source."""
import json
import shutil
import subprocess
import time

import pytest
from conftest import PASSWORD, csrf_from, https_client, login

from weatherstation import display, fallback
from weatherstation.auth import AuthStore
from weatherstation.config import WebConfig
from weatherstation.display_connection import ConnectionStore, check_pem
from weatherstation.display_settings import DisplaySettings, SettingsStore, validate
from weatherstation.web import create_app

STATION = {"temp_c": 5.0, "humidity": 80.0, "pressure_sl_hpa": 1012.0, "wind_ms": 3.0, "gust_ms": 6.0,
           "cpu_temp_c": 40.0, "battery_v": None, "battery_pct": None}


# ---- settings -------------------------------------------------------------------
def test_new_settings_validate():
    clean, errors = validate({"pages": ["wind", "temp", "bogus"], "fallback": "nws", "latitude": "39.80481",
                              "longitude": "", "place": " Springfield,\n IL ", "stale_minutes": "3"})
    assert not errors
    assert clean == {"pages": ("temp", "wind"), "fallback": "nws", "latitude": 39.8048, "longitude": None,
                     "place": "Springfield, IL", "stale_minutes": 3}
    for bad in ({"pages": []}, {"pages": "temp"}, {"latitude": "91"}, {"longitude": "nan"},
                {"fallback": "accuweather"}, {"place": "x" * 61}, {"fallback_after": "0"}):
        assert validate(bad)[1], bad


# ---- pages and source choice ------------------------------------------------------
def test_pages_follow_the_chosen_readings_and_mark_backup_data():
    labels = [p[0] for p in display.pages(STATION, True, 20.0, None, ("temp", "pressure"))]
    assert labels == ["TEMP", "PRES"]
    labels = [p[0] for p in display.pages(STATION, True, None, None, ("inside",), backup=True)]
    assert labels == ["SRC", "TEMP"]          # nothing chosen is available: temperature stays


def test_source_switches_to_backup_only_after_the_wait_and_back_when_the_station_returns():
    s = DisplaySettings(fallback="open-meteo", fallback_after=10, latitude=39.8, longitude=-89.6)
    t0 = 1_000_000.0
    assert display.choose_source(s, t0 + 60, 0, t0, 0) == "wait"
    assert not display.needs_backup(s, t0 + 599, 0, t0) and display.needs_backup(s, t0 + 601, 0, t0)
    assert display.choose_source(s, t0 + 700, t0 + 100, t0, 0) == "station"        # quiet 10 min, no backup yet
    assert display.choose_source(s, t0 + 800, t0 + 100, t0, t0 + 750) == "backup"
    assert display.choose_source(s, t0 + 900, t0 + 890, t0, t0 + 750) == "station"  # station is back
    assert display.choose_source(s, t0 + 9000, t0 + 100, t0, t0 + 750) == "station"  # backup too old
    off = DisplaySettings(fallback="off", latitude=39.8, longitude=-89.6)
    assert not display.needs_backup(off, t0 + 10_000, 0, t0)
    nowhere = DisplaySettings(fallback="open-meteo")
    assert not display.needs_backup(nowhere, t0 + 10_000, 0, t0)


class FakeHat:
    class weather:
        @staticmethod
        def temperature():
            return 21.0


class Store:
    def __init__(self, s):
        self.s = s

    def load(self):
        return self.s


def make_display(s):
    from weatherstation.config import DisplayConfig
    cfg = DisplayConfig("imperial", 40, 32, 22, 7, 300)
    d = display.Display.__new__(display.Display)
    # Skip the button wiring (needs the real HAT): set what run()/snapshot() use.
    import threading
    d.rh, d.cfg, d.store, d.settings = FakeHat, cfg, Store(s), s
    d.lock, d.data, d.rx, d.forecast, d.fc_rx = threading.Lock(), None, 0.0, None, 0.0
    d.backup, d.backup_fc, d.backup_rx, d.started, d.source = None, None, 0.0, time.time() - 3600, "wait"
    d.last_alert, d.warned, d.topic = time.time(), {}, "weather/outdoor"
    return d


def test_display_snapshot_uses_backup_and_its_forecast_when_the_station_is_quiet():
    s = DisplaySettings(fallback="open-meteo", fallback_after=10, latitude=39.8, longitude=-89.6)
    d = make_display(s)
    fc = {"local": None, "next12": {"pop": 70, "type": "snow"}, "alerts": []}
    d.set_backup(dict(fallback.EMPTY, temp_c=-2.0), fc)
    reading, got_fc, stale, src = d.snapshot(s, time.time())
    assert src == "backup" and reading["temp_c"] == -2.0 and got_fc == fc and not stale
    d.data, d.rx = dict(STATION), time.time()             # the station speaks again
    reading, _, _, src = d.snapshot(s, time.time())
    assert src == "station" and reading["temp_c"] == 5.0


# ---- Open-Meteo, NWS and the place lookup -----------------------------------------
OPEN_METEO = {
    "current": {"time": "2026-12-12T15:00", "interval": 900, "temperature_2m": -1.4,
                "relative_humidity_2m": 88, "pressure_msl": 1004.2, "wind_speed_10m": 4.1,
                "wind_gusts_10m": 9.8},
    "hourly": {"time": ["t"] * 12, "precipitation_probability": [5, 10, 20, 40, 65, 80, 80, 60, 30, 10, 0, 0],
               "weather_code": [3, 3, 3, 71, 73, 75, 61, 61, 3, 3, 2, 1]},
}


def test_open_meteo_reply_becomes_a_reading_and_forecast():
    reading, fc = fallback.parse_open_meteo(OPEN_METEO)
    assert reading["temp_c"] == -1.4 and reading["pressure_sl_hpa"] == 1004.2 and reading["gust_ms"] == 9.8
    assert reading["cpu_temp_c"] is None
    assert fc["next12"] == {"pop": 80, "type": "mix"} and fc["alerts"] == []
    assert display.forecast_word(fc) == "MIX"
    # What the display does with it is the same as for station data.
    assert display.sanitize(json.dumps(reading).encode())["temp_c"] == -1.4


def test_open_meteo_bad_values_are_dropped_and_no_temperature_is_an_error():
    js = {"current": {"temperature_2m": 9.0, "relative_humidity_2m": 140, "pressure_msl": "x"}}
    reading, fc = fallback.parse_open_meteo(js)
    assert reading["humidity"] is None and reading["pressure_sl_hpa"] is None and fc["next12"]["pop"] is None
    with pytest.raises(fallback.BackupError):
        fallback.parse_open_meteo({"current": {"temperature_2m": None}})


def test_weather_codes():
    assert [fallback.wmo_type(c) for c in (0, 51, 66, 73, 81, 86, 95)] == \
        [None, "rain", "ice", "snow", "rain", "snow", "storm"]
    assert fallback.worst(["rain", "snow"]) == "mix" and fallback.worst(["rain", "storm"]) == "storm"


def test_nws_observation_units_are_converted():
    js = {"properties": {
        "temperature": {"unitCode": "wmoUnit:degC", "value": 3.3},
        "relativeHumidity": {"unitCode": "wmoUnit:percent", "value": 71.2},
        "seaLevelPressure": {"unitCode": "wmoUnit:Pa", "value": 101250},
        "windSpeed": {"unitCode": "wmoUnit:km_h-1", "value": 18.0},
        "windGust": {"unitCode": "wmoUnit:km_h-1", "value": None}}}
    r = fallback.parse_nws_observation(js)
    assert r["temp_c"] == 3.3 and r["pressure_sl_hpa"] == 1012.5 and r["wind_ms"] == 5.0
    assert r["gust_ms"] == 5.0    # no gust reported: the wind speed
    with pytest.raises(fallback.BackupError):
        fallback.parse_nws_observation({"properties": {"temperature": {"value": None}}})


def test_geocode_results_are_cleaned():
    js = {"results": [
        {"name": "Springfield", "latitude": 39.78172, "longitude": -89.65014, "admin1": "Illinois",
         "country_code": "US"},
        {"name": "Bad", "latitude": 123, "longitude": 0},
        {"name": "Spring\u0007field", "latitude": 53.68, "longitude": -1.49, "country_code": "GB"}]}
    out = fallback.parse_geocode(js)
    assert out[0] == {"label": "Springfield, Illinois, US", "lat": 39.7817, "lon": -89.6501, "country": "US"}
    assert len(out) == 2 and out[1]["label"] == "Springfield, GB"


# ---- the connection store -----------------------------------------------------------
ENV = {"MQTT_HOST": "raspi-weather-station-01", "MQTT_PORT": "8883", "MQTT_TLS": "1",
       "MQTT_USERNAME": "", "MQTT_TOPIC": "weather/outdoor", "MQTT_CA_FILE": ""}


@pytest.fixture(scope="module")
def ca_pem(tmp_path_factory):
    if not shutil.which("openssl"):
        pytest.skip("openssl not installed")
    d = tmp_path_factory.mktemp("ca")
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2",
                    "-subj", "/CN=test-ca", "-keyout", str(d / "k.pem"), "-out", str(d / "c.pem")],
                   check=True, capture_output=True)
    return (d / "c.pem").read_text()


def test_connection_defaults_come_from_the_installer(tmp_path):
    cfg = ConnectionStore(tmp_path, ENV).load()
    assert (cfg.host, cfg.port, cfg.tls, cfg.ca_file, cfg.username) == \
        ("raspi-weather-station-01", 8883, True, "", "")
    assert not ConnectionStore(tmp_path, ENV).overridden()


def test_connection_saved_on_the_page_overrides_and_resets(tmp_path, ca_pem):
    store = ConnectionStore(tmp_path, ENV)
    before = store.version()
    msgs = store.save({"host": "raspi-weather-station-01.local", "port": "8883", "tls": True,
                       "username": "display", "topic": "weather/outdoor", "ca": "uploaded"},
                      ca_pem, "s3cret password")
    assert msgs == [] and store.version() != before
    cfg = store.load()
    assert cfg.host == "raspi-weather-station-01.local" and cfg.username == "display"
    assert cfg.password == "s3cret password" and cfg.ca_file == str(tmp_path / "display_ca.crt")
    for name in ("display_connection.json", "display_ca.crt", "display_mqtt_password"):
        assert (tmp_path / name).stat().st_mode & 0o777 == 0o600
    # Saving again with a blank password and certificate keeps both.
    assert store.save({"host": "10.1.50.20", "port": "8883", "tls": True, "username": "display",
                       "topic": "weather/outdoor", "ca": "uploaded"}) == []
    cfg = store.load()
    assert cfg.host == "10.1.50.20" and cfg.password == "s3cret password" and cfg.ca_file.endswith("display_ca.crt")
    assert store.settings()["has_password"]
    store.reset()
    assert store.load().host == "raspi-weather-station-01" and not store.overridden()


def test_lite_station_display_ignores_settings_left_from_display_only(tmp_path):
    # Saved while the Pi was display-only (pointed at another host, with the Pico's login)...
    assert ConnectionStore(tmp_path, ENV).save(
        {"host": "old-station", "username": "lite", "topic": "weather/outdoor/lite"},
        password="old password") == []
    # ...then reinstalled as a Lite station: its display uses only the installer's broker.
    local = dict(ENV, MQTT_HOST="127.0.0.1", MQTT_PORT="1883", MQTT_TLS="0", MQTT_USERNAME="station")
    store = ConnectionStore(tmp_path, local, overrides=False)
    cfg = store.load()
    assert (cfg.host, cfg.port, cfg.tls, cfg.username, cfg.topic) == \
        ("127.0.0.1", 1883, False, "station", "weather/outdoor")
    assert cfg.password != "old password"
    assert not store.overridden() and store.version() == ()


def test_connection_rejects_bad_input_and_saves_nothing(tmp_path, ca_pem):
    store = ConnectionStore(tmp_path, ENV)
    assert store.save({"host": "bad host!", "port": "70000", "topic": "a/#", "username": "x y"})
    assert store.save({"host": "ok"}, ca_pem="-----BEGIN PRIVATE KEY-----\nabc")
    assert store.save({"host": "ok", "ca": "uploaded"})          # no certificate saved or pasted
    assert not store.overridden()
    assert check_pem(ca_pem) is None and check_pem("hello")
    assert check_pem("-----BEGIN CERTIFICATE-----\nnot base64\n-----END CERTIFICATE-----")


# ---- the supervisor -----------------------------------------------------------------
def test_supervisor_fetches_the_backup_and_writes_status(tmp_path, monkeypatch):
    s = DisplaySettings(fallback="open-meteo", fallback_after=1, latitude=39.8, longitude=-89.6,
                        place="Springfield, IL")
    d = make_display(s)
    calls = []

    def fake_fetch(provider, lat, lon, cache):
        calls.append((provider, lat, lon))
        return fallback.parse_open_meteo(OPEN_METEO)

    monkeypatch.setattr(fallback, "fetch", fake_fetch)
    sup = display.Supervisor(d, ConnectionStore(tmp_path, dict(ENV, MQTT_HOST="")), tmp_path)
    sup.check_link()
    assert sup.link["error"] == "no station set" and sup.client is None
    now = time.time()
    sup.check_backup(now)
    sup.check_backup(now + 5)          # not again until BACKUP_EVERY has passed
    assert calls == [("open-meteo", 39.8, -89.6)] and d.backup["temp_c"] == -1.4
    d.snapshot(s, now)
    sup.write_status(now)
    st = json.loads((tmp_path / "display_status.json").read_text())
    assert st["source"] == "backup" and st["backup"]["provider"] == "Open-Meteo"
    assert st["backup"]["place"] == "Springfield, IL" and st["station"]["error"] == "no station set"


def test_supervisor_records_backup_errors(tmp_path, monkeypatch):
    s = DisplaySettings(fallback="nws", fallback_after=1, latitude=39.8, longitude=-89.6)
    d = make_display(s)

    def boom(*a):
        raise fallback.BackupError("HTTP 503")

    monkeypatch.setattr(fallback, "fetch", boom)
    sup = display.Supervisor(d, ConnectionStore(tmp_path, ENV), tmp_path)
    sup.check_backup(time.time())
    assert sup.bk["error"] == "HTTP 503" and d.backup is None


# ---- the web page -------------------------------------------------------------------
def page_app(tmp_path, mode="only"):
    AuthStore(tmp_path).set("admin", PASSWORD)
    cfg = WebConfig(db_path=tmp_path / "missing.db", state_dir=tmp_path, units="imperial",
                    session_hours=12, station_name="Test", display_mode=mode)
    c = https_client(create_app(cfg, testing=True))
    login(c)
    return c


def token(c):
    return csrf_from(c.get("/display").get_data(as_text=True))


def test_page_saves_readings_backup_source_and_location(tmp_path):
    c = page_app(tmp_path)
    page = c.get("/display").get_data(as_text=True)
    assert "Backup weather source" in page and "Station connection" in page and "Display program not running" in page
    r = c.post("/display", data={"csrf": token(c), "pages_shown": "1", "pages": ["temp", "precip"],
                                 "fallback": "nws", "fallback_after": "20", "stale_minutes": "8",
                                 "latitude": "39.7817", "longitude": "-89.6501", "place": "Springfield, IL"})
    assert r.status_code == 302
    s = SettingsStore(tmp_path).load()
    assert (s.pages, s.fallback, s.fallback_after, s.stale_minutes) == (("temp", "precip"), "nws", 20, 8)
    assert (s.latitude, s.longitude, s.place) == (39.7817, -89.6501, "Springfield, IL")
    # Half a location, or no readings at all, is refused.
    assert c.post("/display", data={"csrf": token(c), "latitude": "42", "longitude": ""}).status_code == 400
    assert c.post("/display", data={"csrf": token(c), "pages_shown": "1"}).status_code == 400
    assert SettingsStore(tmp_path).load().pages == ("temp", "precip")


def test_place_lookup_and_choosing_a_result(tmp_path, monkeypatch):
    c = page_app(tmp_path, "local")
    monkeypatch.setattr(fallback, "geocode", lambda q: [{"label": "Springfield, Illinois, US",
                                                         "lat": 39.7817, "lon": -89.6501, "country": "US"}])
    page = c.post("/display/lookup", data={"csrf": token(c), "q": "Springfield"}).get_data(as_text=True)
    assert "Springfield, Illinois, US" in page and "Use this" in page
    r = c.post("/display/location", data={"csrf": token(c), "brightness": "4",
                                          "pick": "39.7817|-89.6501|Springfield, Illinois, US"})
    s = SettingsStore(tmp_path).load()
    assert r.status_code == 302 and (s.latitude, s.place) == (39.7817, "Springfield, Illinois, US")
    assert s.brightness == 4                     # the rest of the form is saved with it
    assert c.post("/display/location", data={"csrf": token(c), "pick": "999|0|x"}).status_code == 400
    assert SettingsStore(tmp_path).load().latitude == 39.7817
    # Looking up shows what was typed on the form, even though it isn't saved yet.
    page = c.post("/display/lookup", data={"csrf": token(c), "q": "Springfield", "pages_shown": "1",
                                           "pages": ["temp"], "fallback": "nws"}).get_data(as_text=True)
    assert 'value="temp" checked' in page and 'value="humidity" checked' not in page
    assert 'name="fallback" value="nws" checked' in page

    def offline(q):
        raise OSError("no route")

    monkeypatch.setattr(fallback, "geocode", offline)
    page = c.post("/display/lookup", data={"csrf": token(c), "q": "Springfield"}).get_data(as_text=True)
    assert "couldn&#39;t be reached" in page or "couldn't be reached" in page


def test_status_part_refreshes_on_its_own(tmp_path):
    c = page_app(tmp_path, "local")
    assert 'data-url="/display/status"' in c.get("/display").get_data(as_text=True)
    assert "Display program not running" in c.get("/display/status").get_data(as_text=True)
    (tmp_path / "display_status.json").write_text(json.dumps({"ts": time.time(), "source": "station",
                                                            "station": {"connected": True, "host": "h"}}))
    assert "Station readings" in c.get("/display/status").get_data(as_text=True)


def test_connection_form_saves_and_shows_status(tmp_path, ca_pem):
    c = page_app(tmp_path)
    r = c.post("/display/connection", data={"csrf": token(c), "host": "raspi-weather-station-01.local",
                                            "port": "8883", "tls": "on", "topic": "weather/outdoor",
                                            "username": "display", "password": "pw from station",
                                            "ca": "uploaded", "ca_pem": ca_pem})
    assert r.status_code == 302
    cfg = ConnectionStore(tmp_path, {}).load()
    assert cfg.host == "raspi-weather-station-01.local" and cfg.password == "pw from station"
    page = c.get("/display").get_data(as_text=True)
    assert "pw from station" not in page and "Saved; leave blank to keep it" in page
    (tmp_path / "display_status.json").write_text(json.dumps({
        "ts": time.time(), "source": "station",
        "station": {"host": "raspi-weather-station-01.local", "connected": True, "last_message": time.time()},
        "backup": {}}))
    page = c.get("/display").get_data(as_text=True)
    assert "Connected" in page and "Station readings" in page
    assert c.post("/display/connection", data={"csrf": token(c), "host": "bad host", "port": "1"}).status_code == 400
    assert c.post("/display/connection/reset", data={"csrf": token(c)}).status_code == 302
    assert not ConnectionStore(tmp_path, {}).overridden()


def test_connection_form_only_on_a_display_only_pi(tmp_path):
    c = page_app(tmp_path, "local")
    assert "Station connection" not in c.get("/display").get_data(as_text=True)
    assert c.post("/display/connection", data={"csrf": token(c), "host": "x"}).status_code == 404


def test_backup_first_shows_online_readings_and_falls_back_to_the_station():
    s = DisplaySettings(fallback="open-meteo", backup_first=True, latitude=39.8, longitude=-89.6)
    t0 = 1_000_000.0
    assert display.needs_backup(s, t0 + 1, t0, t0)                        # fetched all the time
    assert display.choose_source(s, t0 + 60, t0 + 50, t0, t0 + 30) == "backup"
    assert display.choose_source(s, t0 + 60, t0 + 50, t0, 0) == "station"   # online source not there yet
    late = t0 + display.BACKUP_FIRST_MAX_AGE + 100
    assert display.choose_source(s, late, late - 10, t0, t0 + 30) == "station"  # online source stopped
    assert display.choose_source(s, t0 + 60, 0, t0, 0) == "wait"
    no_place = DisplaySettings(fallback="open-meteo", backup_first=True)
    assert display.choose_source(no_place, t0 + 60, t0 + 50, t0, 0) == "station"


def test_backup_first_is_saved_from_the_page(tmp_path):
    c = page_app(tmp_path, "local")
    c.post("/display", data={"csrf": token(c), "backup_shown": "1", "backup_first": "on"})
    assert SettingsStore(tmp_path).load().backup_first
    assert "Use it first" in c.get("/display").get_data(as_text=True)
    c.post("/display", data={"csrf": token(c), "backup_shown": "1"})
    assert not SettingsStore(tmp_path).load().backup_first
    c.post("/display", data={"csrf": token(c), "brightness": "2"})        # other forms leave it alone
    assert not SettingsStore(tmp_path).load().backup_first


def test_a_warning_sounds_once_even_when_the_source_switches():
    s = DisplaySettings(quiet_start=0, quiet_end=0)
    d = make_display(s)
    beeps = []
    d.rh = type("H", (), {"buzzer": type("B", (), {"midi_note": staticmethod(lambda *a: beeps.append(a))})})
    warn = {"local": None, "next12": None,
            "alerts": [{"id": "abc123", "event": "Winter Storm Warning", "severity": "Severe", "warning": True}]}
    quiet = {"local": None, "next12": None, "alerts": []}
    import unittest.mock as m
    with m.patch.object(display.time, "sleep"):
        d._maybe_warn(warn)
        n = len(beeps)
        d._maybe_warn(quiet)       # e.g. Open-Meteo, which has no alerts
        d._maybe_warn(warn)        # back to the station: same warning, no second alarm
    assert n > 0 and len(beeps) == n


def test_callbacks_from_an_old_connection_are_ignored(tmp_path):
    d = make_display(DisplaySettings())
    sup = display.Supervisor(d, ConnectionStore(tmp_path, dict(ENV, MQTT_HOST="127.0.0.1", MQTT_TLS="0",
                                                               MQTT_PORT="1")), tmp_path)
    sup.check_link()
    old = sup.client
    old_fail = old.on_connect_fail
    (tmp_path / "display_connection.json").write_text('{"host": "10.0.0.9"}')
    sup.check_link()
    sup.link["error"] = ""
    old_fail(old, None)                 # late callback from the first client
    assert sup.link["error"] == "" and sup.link["host"] == "10.0.0.9"
    sup.stop_link()


def test_display_keeps_running_when_the_touch_pads_cant_be_watched(tmp_path):
    from weatherstation.config import DisplayConfig

    class Pad:
        def press(self):
            raise RuntimeError("Failed to add edge detection")

    hat = type("Hat", (), {"touch": type("T", (), {"A": Pad(), "B": Pad(), "C": Pad()})})
    d = display.Display(DisplayConfig("imperial", 40, 32, 22, 7, 300), SettingsStore(tmp_path), rh=hat)
    assert d.buttons is False


def test_status_is_written_even_when_another_supervisor_job_fails(tmp_path, monkeypatch):
    d = make_display(DisplaySettings())
    sup = display.Supervisor(d, ConnectionStore(tmp_path, dict(ENV, MQTT_HOST="")), tmp_path)

    def boom(*a):
        raise ValueError("bad settings")

    monkeypatch.setattr(sup, "check_backup", boom)
    monkeypatch.setattr(sup.stop, "wait", lambda t: sup.stop.set())   # one pass only
    sup.run()
    assert (tmp_path / "display_status.json").exists()


def test_display_commands_go_out_as_single_bytes():
    sent = []

    class Bus:   # behaves like the Trixie I2C driver: no empty block writes
        def write_i2c_block_data(self, addr, cmd, data):
            if not data:
                raise OSError(22, "Invalid argument")
            sent.append(("block", addr, cmd, list(data)))

        def write_byte(self, addr, b):
            sent.append(("byte", addr, b))

        def write_byte_data(self, addr, reg, v):
            sent.append(("data", addr, reg, v))

    hat = type("Hat", (), {"display": type("D", (), {"_device": Bus()})()})
    display.fix_display_bus(hat)
    display.fix_display_bus(hat)                     # twice: wrapped only once
    dev = hat.display._device
    dev.write_i2c_block_data(0x70, 0x21, [])         # oscillator on, as the driver sends it
    dev.write_i2c_block_data(0x70, 0x00, [1, 2])
    dev.write_byte_data(0x70, 4, 9)                  # anything else passes straight through
    assert sent == [("byte", 0x70, 0x21), ("block", 0x70, 0x00, [1, 2]), ("data", 0x70, 4, 9)]


def test_close_never_raises():
    class Broken:
        def clear(self):
            raise OSError(22, "Invalid argument")

        def show(self):
            pass

    d = make_display(DisplaySettings())
    d.rh = type("H", (), {"display": Broken(), "rainbow": Broken()})
    d.close()


def test_led_levels_land_on_whole_apa102_steps():
    from weatherstation.display_settings import LED_LEVELS, LED_STEPS
    # the Rainbow HAT library: int(31.0 * brightness) & 0b11111
    assert [int(31.0 * v) & 0b11111 for v in LED_LEVELS] == list(LED_STEPS) == [0, 1, 2, 4, 8]
    assert all(0 <= v <= 1 for v in LED_LEVELS)


def test_source_led_is_magenta_and_warning_led_never_below_the_lowest_step():
    d = make_display(DisplaySettings())
    px = {}

    class Rb:
        def clear(self): px.clear()
        def set_all(self, r, g, b, brightness): [px.__setitem__(i, (r, g, b, brightness)) for i in range(7)]
        def set_pixel(self, i, r, g, b, brightness): px[i] = (r, g, b, brightness)
        def show(self): pass

    d.rh = type("H", (), {"rainbow": Rb()})
    from weatherstation.display_settings import LED_LEVELS
    pattern = display.led_pattern("TEMP", dict(STATION, temp_c=-10.0), backup=True)
    d.leds(pattern, LED_LEVELS[1], warning=True)
    assert px[6][:3] == (255, 0, 255) and px[3][:3] == display.temp_colour(14.0)
    assert int(31 * px[0][3]) >= 1


def test_leds_that_cant_be_driven_dont_stop_the_display(caplog):
    """With SPI on, rpi-lgpio can't claim GPIO 8/10/11 for the LEDs: carry on without them."""
    class Rainbow:
        calls = 0

        def set_all(self, *a, **k): pass
        def set_pixel(self, *a, **k): pass
        def clear(self): pass

        def show(self):
            Rainbow.calls += 1
            raise RuntimeError("GPIO not allocated")

    class Shown:
        def clear(self): pass
        def show(self): Shown.n = getattr(Shown, "n", 0) + 1

    d = make_display(DisplaySettings())
    d.rh = type("Hat", (), {"rainbow": Rainbow(), "display": Shown()})()
    d.leds([(0, 255, 0)] * 7, 0.5)
    assert d.leds_ok is False and "carrying on without them" in caplog.text
    d.leds([(0, 255, 0)] * 7, 0.5)          # not tried again
    assert Rainbow.calls == 1
    d.close()                                    # blanks the characters, leaves the LEDs alone
    assert Rainbow.calls == 1 and Shown.n == 1
