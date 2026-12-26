"""Running the Pico without plugging it in: settings from the station, firmware updates
on either battery type, and the boot.py safety net that undoes a bad update."""
import hashlib
import importlib
import importlib.util
import io
import json
import runpy
import sys
import types
import urllib.request
import zipfile
from pathlib import Path

import pytest

from weatherstation.config import WebConfig
from weatherstation.pico_ota import FILES, PicoOTAError, PicoOTAStore, record_device_version, start_server
from weatherstation.web import create_app

from conftest import PASSWORD, csrf_from, https_client

FIRMWARE = Path(__file__).resolve().parents[1] / "firmware" / "pico"


# ---- station: settings and the optional boot.py -------------------------------------------

def test_settings_are_checked_staged_and_served(tmp_path):
    store = PicoOTAStore(tmp_path / "fw", tmp_path)
    assert store.settings() is None
    sid = store.stage_settings({"INTERVAL": "600", "GAS": False, "TEMP_OFFSET": "-1.5"})
    assert store.settings() == {"id": sid, "settings": {"INTERVAL": 600, "GAS": False, "TEMP_OFFSET": -1.5}}
    for bad, words in [({"INTERVAL": "10"}, "between 60"), ({"WIFI_PASSWORD": "x"}, "can't be set"),
                       ({"GAS": "yes"}, "on or off"), ({"TEMP_OFFSET": "warm"}, "a number")]:
        with pytest.raises(PicoOTAError, match=words):
            store.stage_settings(bad)
    server = start_server(store, host="127.0.0.1", port=0)
    try:
        url = "http://127.0.0.1:%d/pico-ota/settings.json" % server.server_address[1]
        with urllib.request.urlopen(url) as r:
            assert json.load(r)["id"] == sid
    finally:
        server.shutdown()
        server.server_close()


def test_status_shows_what_the_pico_applied_and_rolled_back(tmp_path):
    store = PicoOTAStore(tmp_path / "fw", tmp_path)
    sid = store.stage_settings({"INTERVAL": 600})
    record_device_version(tmp_path, json.dumps({"firmware_version": "2.0.6", "rssi": -70,
                                                "settings_id": sid, "rolled_back": "2.0.7"}).encode())
    st = store.status()
    assert st["settings_id"] == sid == st["staged_settings"]["id"]
    assert st["rolled_back"] == "2.0.7" and st["rssi"] == -70


def test_boot_py_is_sent_when_present_but_not_required(tmp_path):
    root = tmp_path / "station"
    fw = root / "firmware" / "pico"
    fw.mkdir(parents=True)
    (root / "VERSION").write_text("2.0.7")
    for name in FILES:
        (fw / name).write_text("x " + name)
    store = PicoOTAStore(fw, tmp_path)
    store.stage_local()
    assert "boot.py" not in store.manifest()["files"]          # an older bundle: still fine
    (fw / "boot.py").write_text("safety net")
    store.stage_local()
    assert store.manifest()["files"]["boot.py"] == hashlib.sha256(b"safety net").hexdigest()
    assert store.read_file("boot.py") == b"safety net"
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as z:                       # an uploaded ZIP with boot.py
        z.writestr("version.txt", "2.0.8")
        for name in FILES + ("boot.py",):
            z.writestr(name, "y " + name)
    assert store.stage_upload(data.getvalue()) == "2.0.8"


# ---- Pico: ota.py ---------------------------------------------------------------------------

@pytest.fixture
def pico(tmp_path, monkeypatch):
    machine = types.ModuleType("machine")
    machine.resets = []
    machine.reset = lambda: machine.resets.append(1)
    monkeypatch.setitem(sys.modules, "machine", machine)
    spec = importlib.util.spec_from_file_location("pico_ota_remote", FIRMWARE / "ota.py")
    ota = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ota)
    monkeypatch.chdir(tmp_path)
    Path("version.txt").write_text("2.0.6")
    for name in ("main.py", "webui.py"):
        Path(name).write_text("old " + name)
    return ota


def serve(ota, monkeypatch, version, files):
    manifest = {"version": version, "files": {n: hashlib.sha256(d).hexdigest() for n, d in files.items()}}

    def fake_get(_host, _port, path, dest_file=None, **_kw):
        if path.endswith("/manifest.json"):
            return json.dumps(manifest).encode()
        Path(dest_file).write_bytes(files[path.rsplit("/", 1)[-1]])
    monkeypatch.setattr(ota, "_http_get", fake_get)


def test_update_records_what_boot_py_needs_and_confirm_clears_it(pico, monkeypatch):
    serve(pico, monkeypatch, "2.0.7", {"main.py": b"new main", "boot.py": b"net"})
    assert pico.check("station", reboot=False) is True
    pending = json.loads(Path("ota-pending.json").read_text())
    assert pending == {"version": "2.0.7", "old_version": "2.0.6", "files": ["main.py", "boot.py"], "starts": 0}
    assert Path("main.py.bak").read_text() == "old main.py" and Path("boot.py").read_text() == "net"
    assert pico.confirm() == "2.0.7" and not Path("ota-pending.json").exists()


def test_boot_py_is_never_replaced_and_a_rolled_back_version_isnt_retried(pico, monkeypatch):
    Path("boot.py").write_text("installed net")
    serve(pico, monkeypatch, "2.0.7", {"main.py": b"new", "boot.py": b"other net"})
    pico.check("station", reboot=False)
    assert Path("boot.py").read_text() == "installed net"
    Path("ota-rolled-back.json").write_text(json.dumps({"version": "2.0.8"}))
    serve(pico, monkeypatch, "2.0.8", {"main.py": b"bad"})
    assert pico.check("station", reboot=False) is False


# ---- Pico: boot.py ----------------------------------------------------------------------------

def run_boot(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(tmp_path))
    for mod in ("main", "webui", "ota", "mqtt_lite"):
        monkeypatch.delitem(sys.modules, mod, raising=False)
    runpy.run_path(str(FIRMWARE / "boot.py"))


@pytest.fixture
def updated(tmp_path, monkeypatch):
    """A Pico just updated from 2.0.6 to 2.0.7 (old files kept as .bak)."""
    monkeypatch.chdir(tmp_path)
    for mod in ("webui", "ota", "mqtt_lite"):
        Path(mod + ".py").write_text("OK = 1\n")
    Path("main.py").write_text("OK = 1\n")
    Path("main.py.bak").write_text("OLD = 1\n")
    Path("version.txt").write_text("2.0.7")
    Path("ota-pending.json").write_text(json.dumps(
        {"version": "2.0.7", "old_version": "2.0.6", "files": ["main.py"], "starts": 0}))
    return tmp_path


def test_boot_rolls_back_firmware_that_wont_load(updated, monkeypatch):
    Path("main.py").write_text("def broken(:\n")
    run_boot(updated, monkeypatch)
    assert Path("main.py").read_text() == "OLD = 1\n" and Path("version.txt").read_text() == "2.0.6"
    note = json.loads(Path("ota-rolled-back.json").read_text())
    assert note["version"] == "2.0.7" and "main.py didn't load" in note["why"]
    assert not Path("ota-pending.json").exists()


def test_boot_rolls_back_after_three_starts_without_a_good_wake(updated, monkeypatch):
    for _ in range(3):
        run_boot(updated, monkeypatch)
        assert Path("main.py").read_text() == "OK = 1\n"       # still trying the new one
    run_boot(updated, monkeypatch)
    assert Path("main.py").read_text() == "OLD = 1\n"
    assert "3 starts" in json.loads(Path("ota-rolled-back.json").read_text())["why"]


def test_boot_does_nothing_without_an_update(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    Path("main.py").write_text("def broken(:\n")
    run_boot(tmp_path, monkeypatch)
    assert Path("main.py").read_text() == "def broken(:\n"


# ---- Pico: settings and battery rules -----------------------------------------------------------

@pytest.fixture
def webui(monkeypatch):
    monkeypatch.syspath_prepend(str(FIRMWARE))
    monkeypatch.delitem(sys.modules, "webui", raising=False)
    return importlib.import_module("webui")


def test_pico_checks_settings_from_the_station(webui):
    config = types.SimpleNamespace(INTERVAL=300, GAS=True)
    changes, errors = webui.remote_changes(config, {
        "INTERVAL": 600, "GAS": True, "TEMP_OFFSET": -1.5, "WIFI_SSID": "evil",
        "LOW_BATTERY_SLEEP": "x", "DEBUG": 1, "BATTERY": "aa2"})
    assert changes == {"INTERVAL": 600, "TEMP_OFFSET": -1.5, "BATTERY": "aa2"}
    assert set(errors) == {"WIFI_SSID", "LOW_BATTERY_SLEEP", "DEBUG"}


def test_updates_need_20_percent_for_either_battery(monkeypatch):
    monkeypatch.syspath_prepend(str(FIRMWARE))
    machine = types.ModuleType("machine")
    machine.Pin = machine.ADC = object
    machine.reset_cause = lambda: 1
    machine.PWRON_RESET, machine.DEEPSLEEP_RESET = 1, 4
    monkeypatch.setitem(sys.modules, "machine", machine)
    monkeypatch.setitem(sys.modules, "network", types.ModuleType("network"))
    for battery, volts, ok in [("aa2", 3.0, True), ("aa2", 2.4, False), ("liion", 3.7, True), ("liion", 3.5, False)]:
        config = types.ModuleType("config")
        config.MQTT_HOST, config.BATTERY = "station", battery
        monkeypatch.setitem(sys.modules, "config", config)
        monkeypatch.delitem(sys.modules, "main", raising=False)
        main = importlib.import_module("main")
        assert main.battery_ok_for_updates(volts) is ok, (battery, volts)
        assert main.battery_ok_for_updates(None) is False


# ---- web page ------------------------------------------------------------------------------------

@pytest.fixture
def lite_no_display(tmp_path, monkeypatch):
    monkeypatch.setenv("SENSOR_SOURCE", "lite")
    monkeypatch.setenv("PICO_FIRMWARE_DIR", str(tmp_path / "fw"))
    from weatherstation.auth import AuthStore
    AuthStore(tmp_path).set("admin", PASSWORD)
    cfg = WebConfig(db_path=tmp_path / "weather.db", state_dir=tmp_path, units="metric",
                    session_hours=12, station_name="T", display_mode="off")
    c = https_client(create_app(cfg, testing=True))
    token = csrf_from(c.get("/login").get_data(as_text=True))
    c.post("/login", data={"csrf": token, "username": "admin", "password": PASSWORD})
    return c


def test_settings_manage_the_pico_without_a_display(lite_no_display, tmp_path):
    assert "Pico firmware" in lite_no_display.get("/settings/updates").get_data(as_text=True)
    page = lite_no_display.get("/settings/pico").get_data(as_text=True)
    assert "Pico settings" in page and "Send to the Pico" in page
    token = csrf_from(page)
    r = lite_no_display.post("/display/pico-settings", data={"csrf": token, "INTERVAL": "600", "GAS": "0",
                                                             "TEMP_OFFSET": ""})
    assert r.status_code == 302 and r.headers["Location"].endswith("/settings/pico#pico-settings")
    staged = PicoOTAStore(tmp_path / "fw", tmp_path).settings()
    assert staged["settings"] == {"INTERVAL": 600, "GAS": False}
    page = lite_no_display.get("/settings/pico").get_data(as_text=True)
    assert "Waiting for the Pico to pick these up" in page and 'value="600"' in page
    r = lite_no_display.post("/display/pico-settings", data={"csrf": token, "INTERVAL": "5"},
                             follow_redirects=True)
    assert "between 60 and 3600" in r.get_data(as_text=True)
    r = lite_no_display.post("/display/pico-ota/local", data={"csrf": token})
    assert r.headers["Location"].endswith("/settings/updates#pico-firmware")


def test_dashboard_reports_the_picos_signal_and_firmware(tmp_path, monkeypatch):
    from weatherstation import db
    monkeypatch.setenv("SENSOR_SOURCE", "lite")
    monkeypatch.setenv("PICO_FIRMWARE_DIR", str(tmp_path / "fw"))
    conn = db.connect(tmp_path / "weather.db")
    import time as _t
    db.insert(conn, int(_t.time()), {"temp_c": 20, "humidity": 50, "pressure_hpa": 1010, "battery_v": 3.9})
    conn.close()
    record_device_version(tmp_path, b'{"firmware_version": "2.0.7", "rssi": -66}')
    from weatherstation.auth import AuthStore
    AuthStore(tmp_path).set("admin", PASSWORD)
    cfg = WebConfig(db_path=tmp_path / "weather.db", state_dir=tmp_path, units="metric",
                    session_hours=12, station_name="T", display_mode="local")
    c = https_client(create_app(cfg, testing=True))
    token = csrf_from(c.get("/login").get_data(as_text=True))
    c.post("/login", data={"csrf": token, "username": "admin", "password": PASSWORD})
    node = c.get("/api/latest").get_json()["node"]
    assert node["firmware"] == "2.0.7" and node["rssi"] == -66 and node["seen_seconds"] < 5


def test_the_pico_never_downgrades(pico, monkeypatch):
    """A station running older software (or a stale staged bundle) offered its older
    firmware, and a Pico without version.txt took it as newer than 0.0.0."""
    Path("version.txt").unlink()
    assert pico.current_version() == pico.FIRMWARE_VERSION      # not 0.0.0
    serve(pico, monkeypatch, "2.0.5", {"main.py": b"old firmware"})
    assert pico.check("station", reboot=False) is False
    assert Path("main.py").read_text() == "old main.py"
    assert pico.is_newer("2.0.10", "2.0.9") and not pico.is_newer("2.0.9", "2.0.9")
    assert pico.is_newer("dev-build", "2.0.9")                   # not x.y.z: just different


def test_firmware_version_matches_the_release():
    version = (FIRMWARE.parents[1] / "VERSION").read_text().strip()
    assert (FIRMWARE / "version.txt").read_text().strip() == version
    assert f'FIRMWARE_VERSION = "{version}"' in (FIRMWARE / "ota.py").read_text()


def test_boot_says_which_files_had_no_backup(updated, monkeypatch):
    Path("main.py.bak").unlink()
    Path("main.py").write_text("def broken(:\n")
    run_boot(updated, monkeypatch)
    assert "no backup of main.py" in json.loads(Path("ota-rolled-back.json").read_text())["why"]


def _main_for(monkeypatch, battery):
    monkeypatch.syspath_prepend(str(FIRMWARE))
    machine = types.ModuleType("machine")
    machine.Pin = machine.ADC = object
    machine.reset_cause = lambda: 1
    machine.PWRON_RESET, machine.DEEPSLEEP_RESET = 1, 4
    monkeypatch.setitem(sys.modules, "machine", machine)
    monkeypatch.setitem(sys.modules, "network", types.ModuleType("network"))
    config = types.ModuleType("config")
    config.MQTT_HOST, config.BATTERY = "station", battery
    monkeypatch.setitem(sys.modules, "config", config)
    monkeypatch.delitem(sys.modules, "main", raising=False)
    return importlib.import_module("main")


def test_battery_curves_rise_and_fit_vsys(monkeypatch):
    main = _main_for(monkeypatch, "alk3")
    assert set(main.BATTERY_TYPES) == {"liion", "aa2", "alk2", "alk3", "nimh3", "lifepo4"}
    for kind, pts in main.CURVES.items():
        vs, ps = [v for v, _ in pts], [p for _, p in pts]
        assert vs == sorted(vs) and ps == sorted(ps) and ps[0] == 0 and ps[-1] == 100, kind
        assert 1.8 <= vs[0] and vs[-1] <= 5.5, kind      # the Pico's VSYS range


@pytest.mark.parametrize("battery, fresh, flat_v, empty, low, cutoff", [
    ("alk3", 4.75, 3.9, 2.8, 3.45, None),
    ("alk2", 3.15, 2.6, 1.85, 2.30, None),
    ("nimh3", 4.2, 3.65, 2.95, 3.45, 3.00),     # NiMH is flat near 1.2 V a cell
    ("lifepo4", 3.45, 3.25, 2.75, 3.05, 2.80),
])
def test_new_battery_types(monkeypatch, battery, fresh, flat_v, empty, low, cutoff):
    main = _main_for(monkeypatch, battery)
    assert main.battery_percent(fresh, battery) == 100
    assert 20 <= main.battery_percent(flat_v, battery) <= 80
    assert main.battery_percent(empty, battery) == 0
    assert main.LOW_BATTERY_V == low and main.RESUME_BATTERY_V > low
    assert main.CUTOFF_V == cutoff
    assert main.battery_ok_for_updates(fresh) and not main.battery_ok_for_updates(empty)


def test_pico_page_offers_the_new_battery_types(webui):
    opts = [c[0] for c in webui.CHOICES["BATTERY"]]
    assert {"alk2", "alk3", "nimh3", "lifepo4"} <= set(opts)
    changes, errors = webui.remote_changes(types.SimpleNamespace(), {"BATTERY": "alk3", "LOW_BATTERY_V": 2.3})
    assert changes == {"BATTERY": "alk3", "LOW_BATTERY_V": 2.3} and not errors
