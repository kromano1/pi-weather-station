"""One location for the forecast and the display's backup weather, set on the web page."""
import json
import os
import subprocess
import threading
import time
from pathlib import Path

import pytest
from conftest import PASSWORD, csrf_from, https_client, login

from weatherstation import fallback, location
from weatherstation.auth import AuthStore
from weatherstation.config import WebConfig
from weatherstation.display_settings import SettingsStore
from weatherstation.exports import nws
from weatherstation.location import Location, LocationStore, LocationSync, clean
from weatherstation.web import create_app

ROOT = Path(__file__).resolve().parent.parent
CLI = {"STATION_LAT": "40.12345", "STATION_LON": "-88.54321"}
TOWN = "Springfield, Illinois, US"


def test_the_web_page_overrides_the_installer(tmp_path):
    store = LocationStore(tmp_path, CLI)
    assert store.load() == Location(40.12345, -88.54321) and not store.saved().known
    store.save(39.7817, -89.6501, TOWN)
    for s in (store, LocationStore(tmp_path, CLI), LocationStore(tmp_path, {})):
        loc = s.load()
        assert (loc.lat, loc.lon, loc.place, loc.short) == (39.7817, -89.6501, TOWN, "Springfield, Illinois")
    store.save(None, None)                       # back to the installer's
    assert store.load().lat == 40.12345


@pytest.mark.parametrize("raw", [None, [], {}, {"set": True}, {"set": -1}, {"set": 2 ** 41}, {"set": 1.5},
                                 {"set": 1, "lat": 91, "lon": 0}, {"set": 1, "lat": 1}, {"set": 1, "lat": "x", "lon": 1},
                                 {"set": 1, "lat": float("nan"), "lon": 1}, {"set": 1, "lat": True, "lon": 1}])
def test_what_is_not_a_location(raw, tmp_path):
    assert clean(raw) is None
    (tmp_path / "location.json").write_text(json.dumps(raw))
    assert LocationStore(tmp_path, CLI).load().lat == 40.12345
    assert not LocationStore(tmp_path, CLI).receive(json.dumps(raw).encode())


def test_names_are_cleaned():
    assert clean({"set": 1, "lat": 1, "lon": 2, "place": "a\n\x1b[1mb" + "c" * 99}).place == ("a[1mb" + "c" * 99)[:60]


# ---- a location saved by an earlier version, with the display's settings
def old_settings(tmp_path, **kw):
    (tmp_path / "display_settings.json").write_text(json.dumps({"brightness": 5, "place": "", **kw}))


def test_one_set_on_the_display_page_before_is_taken_over(tmp_path):
    old_settings(tmp_path, latitude=39.7817, longitude=-89.6501, place=TOWN)
    store = LocationStore(tmp_path, CLI)
    assert store.load().place == TOWN and store.saved().set > 0          # so it's shared, too
    assert SettingsStore(tmp_path).load().latitude == 39.7817


def test_a_copy_of_the_installers_is_not_taken_for_a_setting(tmp_path):
    old_settings(tmp_path, latitude=40.1234, longitude=-88.5432)         # it kept 4 decimals
    assert LocationStore(tmp_path, CLI).saved().set == 0
    changed = {"STATION_LAT": "10", "STATION_LON": "20"}                 # weatherctl forecast, later
    assert LocationStore(tmp_path, changed).load() == Location(10, 20)


def test_display_settings_use_it_and_keep_no_copy(tmp_path):
    store = SettingsStore(tmp_path)
    LocationStore(tmp_path).save(39.7817, -89.6501, TOWN)
    s, errors = store.save({"brightness": 4})
    assert not errors and (s.latitude, s.place, s.brightness) == (39.7817, TOWN, 4)
    assert "latitude" not in json.loads((tmp_path / "display_settings.json").read_text())
    LocationStore(tmp_path).save(1, 2)
    assert store.load().latitude == 1            # noticed at once
    store.reset()
    assert store.load().latitude == 1            # not a display setting


# ---- shared between Pis over MQTT
class Broker:
    """Keeps one retained message, as mosquitto does."""
    def __init__(self):
        self.kept, self.pis, self.count = None, [], 0

    def join(self, store):
        broker = self

        class Client:
            def is_connected(self):
                return True

            def subscribe(self, topic, qos=0):
                assert topic == "weather/outdoor/location"
                if broker.kept:
                    sync.on_message(broker.kept)

            def publish(self, topic, payload, qos=0, retain=False):
                assert retain and topic == "weather/outdoor/location"
                broker.kept, broker.count = payload.encode(), broker.count + 1
                assert broker.count < 50, "the Pis keep answering each other"
                for other, _c in broker.pis:
                    other.on_message(broker.kept)
        sync = LocationSync(store, "weather/outdoor")
        sync.WAIT = 0
        client = Client()
        self.pis.append((sync, client))
        sync.on_connect(client)

    def settle(self):
        for _ in range(5):
            for sync, client in self.pis:
                sync.tick(client)


def test_the_newest_change_reaches_every_pi(tmp_path):
    station, one, two = (LocationStore(tmp_path / n, CLI if n == "s" else {}) for n in "sab")
    broker = Broker()
    for s in (station, one):
        broker.join(s)
    broker.settle()
    assert broker.count == 0                      # nothing set on a web page: nothing to share
    one.save(39.7817, -89.6501, TOWN)             # on the display Pi's page
    broker.settle()
    assert station.load().place == TOWN and broker.count == 1
    station.save(10, 20, "Elsewhere")             # then on the station's
    broker.settle()
    broker.join(two)                              # and a Pi added later
    broker.settle()
    assert {s.load().place for s in (station, one, two)} == {"Elsewhere"} and broker.count == 2
    one.save(None, None)
    broker.settle()
    assert station.load().lat == 40.12345 and not two.load().known


def test_a_pi_that_was_away_does_not_bring_back_the_old_one(tmp_path):
    station, away = LocationStore(tmp_path / "s", {}), LocationStore(tmp_path / "a", {})
    away.save(1, 1, "Old")
    saved = json.loads(away.path.read_text())
    away.path.write_text(json.dumps({**saved, "set": saved["set"] - 100}))
    station.save(2, 2, "New")
    broker = Broker()
    broker.join(station)
    broker.settle()
    broker.kept = away.path.read_bytes()          # it was first to send, to a broker that had nothing
    broker.join(away)
    broker.pis[0][0].on_message(broker.kept)
    broker.settle()
    assert station.load().place == away.load().place == "New"


def test_a_wrong_clock_does_not_lock_the_location(tmp_path):
    store = LocationStore(tmp_path, {})
    assert store.receive(json.dumps({"lat": 1, "lon": 1, "place": "2099", "set": 4_000_000_000}).encode())
    store.save(2, 2, "Now")
    assert store.load().place == "Now" and store.saved().set == 4_000_000_001


def test_the_broker_lets_the_station_and_display_share_it_but_not_the_pico():
    text = (ROOT / "install.sh").read_text()
    acl = text[text.index("user station\n"):text.index("chown mosquitto:mosquitto /etc/mosquitto/weather.acl  ")]
    parts = {p.split("\n")[0]: p for p in acl.split("user ")[1:]}
    assert [("${MQTT_TOPIC}/location" in parts[u]) for u in ("station", "lite", "display")] == [True, False, True]


# ---- the forecast service
def test_the_forecast_follows_the_web_page_while_running(tmp_path, monkeypatch):
    asked = []

    def get(self, url):
        asked.append(url)
        if "/points/" in url:
            city = {"properties": {"city": "Neighborton", "state": "IL"}}
            return {"properties": {"forecast": nws.API + "/f", "forecastHourly": nws.API + "/h", "relativeLocation": city}}
        return {"properties": {"periods": [{"name": "Tonight", "temperature": 29}]}, "features": []}
    monkeypatch.setattr(nws.Nws, "get", get)
    monkeypatch.setattr(nws.time, "sleep", lambda s, _sleep=time.sleep: _sleep(0.01))
    handlers = {}
    monkeypatch.setattr(nws.signal, "signal", lambda sig, fn: handlers.setdefault(sig, fn))
    for k, v in {**CLI, "FORECAST_NWS": "1", "STATE_DIR": str(tmp_path)}.items():
        monkeypatch.setenv(k, v)
    out = tmp_path / "forecast.json"

    def until(check):
        for _ in range(500):
            try:
                data = json.loads(out.read_text())
                if check(data):
                    return data
            except (OSError, ValueError):
                pass
            time.sleep(0.01)
        raise AssertionError(out.read_text())
    thread = threading.Thread(target=nws.main, daemon=True)
    thread.start()
    try:
        until(lambda d: d["periods"] and d["location"] == "Neighborton, IL")
        assert any("/points/40.1235,-88.5432" in u or "/points/40.1234,-88.5432" in u for u in asked)
        asked.clear()
        LocationStore(tmp_path).save(39.7817, -89.6501, TOWN)
        until(lambda d: d["periods"] and d["location"] == "Springfield, Illinois")     # the name that was picked
        assert asked[0].endswith("/points/39.7817,-89.6501") and "point=39.7817,-89.6501" in asked[-1]
        LocationStore(tmp_path).save(39.7, -89.6)                                      # typed, without a name
        until(lambda d: d["periods"] and d["location"] == "Neighborton, IL")
    finally:
        handlers[nws.signal.SIGTERM]()
        thread.join(5)
    assert not thread.is_alive()


@pytest.mark.parametrize("switch, installer, web, on", [
    ("1", True, False, True), ("1", False, True, True), ("1", False, False, False),
    ("", True, False, False), ("", False, True, True), ("0", True, True, False)])
def test_when_the_forecast_is_on(tmp_path, monkeypatch, switch, installer, web, on):
    monkeypatch.setenv("FORECAST_NWS", switch)
    store = LocationStore(tmp_path, CLI if installer else {})
    if web:
        store.save(39.7817, -89.6501)
    assert (nws.choose(store)[0] is not None) == on


# ---- the page
def site(tmp_path, monkeypatch, mode="none", env=CLI):
    for k in CLI:
        monkeypatch.delenv(k, raising=False)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    AuthStore(tmp_path).set("admin", PASSWORD)
    c = https_client(create_app(WebConfig(tmp_path / "x.db", tmp_path, "imperial", 12, "T", mode), testing=True))
    login(c)
    return c


def token(c):
    return csrf_from(c.get("/settings/location").get_data(as_text=True))


@pytest.mark.parametrize("mode", ["none", "local", "only"])
def test_every_kind_of_pi_can_set_it(tmp_path, monkeypatch, mode):
    c = site(tmp_path, monkeypatch, mode)
    page = c.get("/settings/location").get_data(as_text=True)
    assert "From the installer" in page and "40.12345" in page
    monkeypatch.setattr(fallback, "geocode", lambda q: [{"label": TOWN, "lat": 39.7817, "lon": -89.6501, "country": "US"}])
    page = c.post("/settings/location/lookup", data={"csrf": token(c), "q": "Springfield"}).get_data(as_text=True)
    assert TOWN in page and "Use this" in page and '<nav class="tabs"' in page
    r = c.post("/settings/location/pick", data={"csrf": token(c), "pick": f"39.7817|-89.6501|{TOWN}"})
    assert r.status_code == 302
    page = c.get("/settings/location").get_data(as_text=True)
    assert TOWN in page and "is ignored" in page
    assert LocationStore(tmp_path).load().place == TOWN
    if mode != "none":
        assert TOWN in c.get("/display").get_data(as_text=True)
    c.post("/settings/location", data={"csrf": token(c), "clear": "1"})
    assert "From the installer" in c.get("/settings/location").get_data(as_text=True)


def test_typed_coordinates(tmp_path, monkeypatch):
    c = site(tmp_path, monkeypatch, env={})
    assert "None yet" in c.get("/settings/location").get_data(as_text=True)

    def post(**kw):
        return c.post("/settings/location", data={"csrf": token(c), **kw}).status_code
    for bad in ({"lat": "42", "lon": ""}, {"lat": "", "lon": ""}, {"lat": "91", "lon": "0"}, {"lat": "x", "lon": "1"}):
        assert post(place="", **bad) == 400
    assert not LocationStore(tmp_path).load().known
    assert post(lat="39.7817", lon="-89.6501", place="Home") == 302
    assert LocationStore(tmp_path).load().place == "Home"
    assert post(lat="39.9", lon="-89.6501", place="Home") == 302         # moved, old name still in the box
    assert LocationStore(tmp_path).load().place == ""


def test_lookup_offline_and_bad_requests(tmp_path, monkeypatch):
    c = site(tmp_path, monkeypatch)

    def offline(q):
        raise OSError("no route")
    monkeypatch.setattr(fallback, "geocode", offline)
    page = c.post("/settings/location/lookup", data={"csrf": token(c), "q": "Springfield"}).get_data(as_text=True)
    assert "be reached" in page
    assert c.post("/settings/location/pick", data={"csrf": token(c), "pick": "999|0|x"}).status_code == 400
    assert c.post("/settings/location", data={"lat": "1", "lon": "1"}).status_code == 400      # no form token
    assert not LocationStore(tmp_path).saved().known
    out = https_client(c.application)
    assert out.get("/settings/location").status_code == 302                                    # needs the login


def test_weatherctl_forecast_leaves_the_web_pages_location_alone(tmp_path):
    text = (ROOT / "exports.sh").read_text()
    fn = text[text.index("web_location() {"):text.index("}\n", text.index("web_location() {")) + 2]

    def web(content):
        (tmp_path / "location.json").write_text(content)
        return subprocess.run(["bash", "-c", fn + "web_location"],
                              env={**os.environ, "WEATHER_STATE": str(tmp_path)}).returncode == 0
    store = LocationStore(tmp_path, {})
    store.save(-39.5, 89)
    assert web(store.path.read_text())
    store.save(None, None)
    assert not web(store.path.read_text()) and not web("")


def test_nothing_logs_the_coordinates_on_change(tmp_path, monkeypatch, caplog):
    c = site(tmp_path, monkeypatch, env={})
    c.post("/settings/location", data={"csrf": token(c), "lat": "39.7817", "lon": "-89.6501", "place": "Home"})
    assert "39.7817" not in caplog.text and location.FILENAME == "location.json"
