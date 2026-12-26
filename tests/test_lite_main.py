"""Lite firmware main.py: staying awake on USB power, deep-sleeping otherwise.

main.py runs on MicroPython, so the hardware modules (machine, network, config)
are replaced with small fakes here."""
import importlib
import sys
import types
from pathlib import Path

import pytest

FIRMWARE = Path(__file__).resolve().parents[1] / "firmware" / "pico"


class Slept(Exception):
    """Raised by the fake deepsleep / sleep_ms to end main()'s loop."""


@pytest.fixture
def fw(monkeypatch, tmp_path):
    hw = types.SimpleNamespace(vbus=0, vsys_raw=40000, pins=[], deepsleep=None, sleeps=[], now_ms=1000,
                               reset_cause=1, pin_calls=[])

    class Pin:
        IN, OUT, PULL_UP = 0, 1, 2

        def __init__(self, id, mode=None, pull=None, value=None):
            self.id = id
            hw.pins.append(id)
            hw.pin_calls.append((id, mode, value))

        def value(self):
            if self.id == "WL_GPIO2":
                return hw.vbus
            return 1   # maintenance jumper not fitted (pulled up)

    class ADC:
        def __init__(self, ch):
            pass

        def read_u16(self):
            return hw.vsys_raw

    def deepsleep(ms):
        hw.deepsleep = ms
        raise Slept()

    machine = types.ModuleType("machine")
    machine.Pin, machine.ADC, machine.deepsleep = Pin, ADC, deepsleep
    machine.reset = lambda: None
    machine.PWRON_RESET, machine.WDT_RESET = 1, 3   # all the Pico has: no DEEPSLEEP_RESET
    machine.reset_cause = lambda: hw.reset_cause
    config = types.ModuleType("config")
    config.MQTT_HOST = "station"
    config.BATTERY = "liion"
    monkeypatch.setitem(sys.modules, "machine", machine)
    monkeypatch.setitem(sys.modules, "network", types.ModuleType("network"))
    monkeypatch.setitem(sys.modules, "config", config)
    monkeypatch.syspath_prepend(str(FIRMWARE))
    monkeypatch.chdir(tmp_path)          # queue.json / state.json land here
    sys.modules.pop("main", None)
    main = importlib.import_module("main")
    real_read_sensor = main.read_sensor

    monkeypatch.setattr(main, "read_sensor", lambda: {"temp_c": 20.0, "humidity": 50.0, "pressure_hpa": 1013.0})
    sent = []
    monkeypatch.setattr(main, "wifi_up", lambda start: types.SimpleNamespace(status=lambda k: -60))
    monkeypatch.setattr(main, "wifi_down", lambda w: None)
    monkeypatch.setattr(main, "set_clock", lambda: None)
    monkeypatch.setattr(main, "send", lambda batch, rssi: sent.append(batch) or len(batch))
    monkeypatch.setattr(main, "ticks_ms", lambda: hw.now_ms)
    monkeypatch.setattr(main, "ticks_add", lambda a, b: a + b, raising=False)
    main.BOOT_MS = main.AWAKE_MS = 0

    def no_lookup(*args, **kwargs):   # there's no "station": fail at once, not after a DNS timeout
        raise OSError("no such host")
    monkeypatch.setattr("socket.getaddrinfo", no_lookup)
    webui = types.ModuleType("webui")

    class Server:
        def __init__(self, *args, **kwargs):
            pass

        def serve(self, deadline):
            raise Slept()

    webui.Server = Server
    monkeypatch.setitem(sys.modules, "webui", webui)

    def sleep_ms(ms):
        hw.sleeps.append(ms)
        raise Slept()
    import time as _t
    fake_time = types.SimpleNamespace(
        ticks_ms=lambda: hw.now_ms,
        ticks_diff=lambda a, b: a - b,
        ticks_add=lambda a, b: a + b,
        sleep_ms=sleep_ms, sleep=lambda s: None, time=_t.time, localtime=_t.localtime)
    monkeypatch.setattr(main, "time", fake_time)
    hw.main, hw.sent = main, sent
    hw.real_read_sensor = real_read_sensor
    return hw


def test_on_battery_it_reports_the_battery_and_deep_sleeps(fw):
    fw.now_ms = fw.main.WEBUI_STARTUP_MS
    with pytest.raises(Slept):
        fw.main.main()
    assert fw.deepsleep is not None and not fw.sleeps
    assert "battery_v" in fw.sent[0][0]
    assert fw.main.load_state()["battery_elapsed_ms"] >= fw.main.WEBUI_STARTUP_MS


def test_on_usb_it_stays_awake_and_does_not_report_vsys_as_the_battery(fw):
    fw.vbus = 1
    with pytest.raises(Slept):
        fw.main.main()
    assert fw.deepsleep is None
    r = fw.sent[0][0]
    assert "temp_c" in r and "battery_v" not in r and "battery_pct" not in r


def test_usb_is_checked_after_the_battery_is_measured(fw):
    # GPIO29 shares the wireless chip's pins: VBUS sense (WL_GPIO2) must come after it.
    with pytest.raises(Slept):
        fw.main.main()
    assert 29 in fw.pins and "WL_GPIO2" in fw.pins
    assert fw.pins.index(29) < fw.pins.index("WL_GPIO2")


def test_usb_power_never_triggers_low_battery_mode(fw):
    fw.vbus, fw.vsys_raw = 1, 20000                  # would read as a flat cell
    with pytest.raises(Slept):
        fw.main.main()
    assert fw.sent and not fw.main.load_state().get("low")


def test_usb_starts_webui_server(fw, monkeypatch):
    fw.vbus = 1
    calls = []

    class Server:
        def __init__(self, *args, **kwargs):
            calls.append("created")

        def serve(self, deadline):
            calls.append("serving")
            raise Slept()

    webui = types.ModuleType("webui")
    webui.Server = Server
    monkeypatch.setitem(sys.modules, "webui", webui)
    monkeypatch.setattr(fw.main.time, "ticks_add", lambda a, b: a + b, raising=False)

    with pytest.raises(Slept):
        fw.main.main()

    assert calls == ["created", "serving"]


def test_usb_keeps_webui_available_after_battery_timeouts(fw, monkeypatch):
    fw.vbus = 1
    fw.now_ms = 20 * 60 * 1000
    fw.main.WEBUI_ALWAYS_ON = True
    fw.main.WEBUI_TIMEOUT_MINUTES = 1
    fw.main.DEBUG = True
    fw.main.DEBUG_TIMEOUT_MINUTES = 1
    deadlines = []

    class Server:
        def __init__(self, *args, **kwargs):
            pass

        def serve(self, deadline):
            deadlines.append(deadline)
            raise Slept()

    webui = types.ModuleType("webui")
    webui.Server = Server
    monkeypatch.setitem(sys.modules, "webui", webui)

    with pytest.raises(Slept):
        fw.main.main()

    assert fw.deepsleep is None
    assert fw.main.webui_awake()
    assert fw.main.awake_remaining_ms() is None
    assert deadlines == [fw.now_ms + fw.main.INTERVAL * 1000]


@pytest.mark.parametrize("mode, boot_age", [("startup", 450000), ("webui", 1300000), ("debug", 1300000)])
def test_awake_modes_are_available_until_their_deadline(fw, monkeypatch, mode, boot_age):
    fw.now_ms = boot_age
    if mode == "webui":
        fw.main.WEBUI_ALWAYS_ON = True
        fw.main.WEBUI_TIMEOUT_MINUTES = 15
    elif mode == "debug":
        fw.main.DEBUG = True
        fw.main.DEBUG_TIMEOUT_MINUTES = 15
    calls = []

    class Server:
        def __init__(self, *args, **kwargs):
            calls.append("created")

        def serve(self, deadline):
            calls.append(("serving", deadline))
            raise Slept()

    webui = types.ModuleType("webui")
    webui.Server = Server
    monkeypatch.setitem(sys.modules, "webui", webui)

    with pytest.raises(Slept):
        fw.main.main()

    assert calls[0] == "created"
    assert calls[1][0] == "serving"
    if mode == "startup":
        assert calls[1][1] == fw.main.WEBUI_STARTUP_MS
    else:
        assert calls[1][1] == fw.main.WEBUI_STARTUP_MS + 15 * 60 * 1000


@pytest.mark.parametrize("mode", ["webui", "debug"])
def test_battery_awake_modes_time_out(fw, mode):
    fw.now_ms = fw.main.WEBUI_STARTUP_MS + 15 * 60 * 1000
    if mode == "webui":
        fw.main.WEBUI_ALWAYS_ON = True
        fw.main.WEBUI_TIMEOUT_MINUTES = 15
    else:
        fw.main.DEBUG = True
        fw.main.DEBUG_TIMEOUT_MINUTES = 15

    with pytest.raises(Slept):
        fw.main.main()

    assert fw.deepsleep is not None
    assert fw.main.load_state()["battery_elapsed_ms"] >= 15 * 60 * 1000


@pytest.mark.parametrize("option", ["WEBUI_ALWAYS_ON", "DEBUG"])
def test_staying_awake_adds_time_at_the_default_timeout(fw, option):
    fw.now_ms = fw.main.WEBUI_STARTUP_MS + 60 * 1000   # 11 minutes after boot
    assert not fw.main.webui_awake()
    setattr(fw.main, option, True)
    assert fw.main.webui_awake()
    assert fw.main.awake_remaining_ms() == 9 * 60 * 1000


def test_time_on_usb_does_not_use_up_the_battery_timers(fw):
    fw.vbus, fw.now_ms = 1, 60 * 60 * 1000
    fw.main.run_once()
    fw.vbus, fw.now_ms = 0, fw.now_ms + 5 * 60 * 1000   # unplugged, noticed at the next reading
    fw.main.run_once()
    assert not fw.main.ON_USB and fw.main.webui_awake()
    assert fw.main.awake_remaining_ms() == fw.main.WEBUI_STARTUP_MS
    fw.now_ms += 5 * 60 * 1000                          # later readings don't restart them
    fw.main.run_once()
    assert fw.main.awake_remaining_ms() == 5 * 60 * 1000
    fw.now_ms += 5 * 60 * 1000
    fw.main.run_once()
    assert not fw.main.webui_awake()


def test_startup_and_awake_timeouts_persist_after_deep_sleep(fw):
    fw.now_ms = fw.main.WEBUI_STARTUP_MS
    fw.main.save_battery_elapsed(300000)
    fw.reset_cause = 3

    importlib.reload(fw.main)

    assert fw.main.ELAPSED_BASE_MS == fw.main.WEBUI_STARTUP_MS + 300000
    assert not fw.main.startup_window_active()


def test_waking_from_sleep_does_not_reopen_the_page(fw):
    fw.now_ms = fw.main.WEBUI_STARTUP_MS
    with pytest.raises(Slept):
        fw.main.main()
    assert fw.deepsleep is not None
    fw.reset_cause = 3
    importlib.reload(fw.main)
    assert not fw.main.webui_awake()
    # The mark is used once: a restart from the page or an update is a fresh start.
    importlib.reload(fw.main)
    assert fw.main.ELAPSED_BASE_MS == 0 and fw.main.webui_awake()


def test_reconnecting_the_battery_during_sleep_is_a_fresh_start(fw):
    fw.main.save_battery_elapsed(900000)
    fw.reset_cause = 1
    importlib.reload(fw.main)
    assert fw.main.ELAPSED_BASE_MS == 0 and fw.main.webui_awake()


def fresh_main(fw, monkeypatch, wlan_status):
    """A fresh main.py with the real wifi_up and a fake network module."""
    import importlib.util
    radios = {}

    class WLAN:
        def __init__(self, kind):
            self.kind = kind
            self.on = radios.get(kind, False)

        def active(self, on=None):
            if on is None:
                return radios.get(self.kind, False)
            radios[self.kind] = on

        def config(self, **kw):
            pass

        def isconnected(self):
            return False

        def connect(self, ssid, pw):
            radios["joined_with_ap_on"] = radios.get("ap", False)

        def status(self, *a):
            return wlan_status

        def disconnect(self):
            radios["disconnected"] = True

        def scan(self):
            return radios.get("nearby", [])

    network = types.ModuleType("network")
    network.STA_IF, network.AP_IF, network.WLAN = "sta", "ap", WLAN
    network.hostname = lambda h: None
    network.country = lambda c: radios.__setitem__("country", c)
    monkeypatch.setitem(sys.modules, "network", network)
    config = sys.modules["config"]
    config.WIFI_SSID, config.WIFI_PASSWORD, config.WIFI_COUNTRY = "home", "secret-pw", "gb"
    spec = importlib.util.spec_from_file_location("main_wifi", FIRMWARE / "main.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    clock = [0]
    monkeypatch.setattr(m, "ticks_ms", lambda: clock[0])
    monkeypatch.setattr(m, "ticks_diff", lambda a, b: a - b)
    monkeypatch.setattr(m, "ticks_add", lambda a, b: a + b)

    def sleep_ms(ms):
        clock[0] += ms
    monkeypatch.setattr(m, "time", types.SimpleNamespace(sleep_ms=sleep_ms))
    return m, radios


@pytest.mark.parametrize("code,words", [(1, "didn't let it join"), (-3, "wrong Wi-Fi password"),
                                        (-2, "not found")])
def test_wifi_leaves_the_setup_hotspot_and_says_why_it_failed(fw, monkeypatch, code, words):
    m, radios = fresh_main(fw, monkeypatch, code)
    radios["ap"] = True          # the hotspot from an earlier failed wake is still up
    with pytest.raises(OSError, match=words):
        m.wifi_up(0, keep_awake=True)
    assert radios["joined_with_ap_on"] is False and radios["country"] == "GB"
    assert radios["disconnected"]


@pytest.mark.parametrize("nearby,words", [
    ([(b"home", b"x", 6, -55, 5, 0)], "'home' is in range (channel 6, signal -55 dBm"),
    ([(b"Home ", b"x", 6, -55, 5, 0)], "but 'Home ' is: WIFI_SSID must match exactly"),
    ([(b"neighbour", b"x", 1, -80, 5, 0)], "'home' not seen (a 5 GHz-only or hidden network?). It can see: neighbour"),
    ([], "It can see: nothing"),
])
def test_a_failed_join_logs_whether_the_network_is_visible(fw, monkeypatch, nearby, words):
    m, radios = fresh_main(fw, monkeypatch, 1)
    radios["nearby"] = nearby
    with pytest.raises(OSError):
        m.wifi_up(0, keep_awake=True)
    assert any(words in line for line in m.LOGS), m.LOGS


def test_status_reports_firmware_topic_and_certificate(fw, tmp_path):
    m = fw.main
    m.gc = types.SimpleNamespace(mem_free=lambda: 1000, collect=lambda: None)
    sys.modules["config"].MQTT_TOPIC = "weather/outdoor/lite"
    s = m.get_status()
    # No version.txt (files copied without it): the version built into ota.py, not 0.0.0.
    version = (FIRMWARE.parents[1] / "VERSION").read_text().strip()
    assert s["firmware"] == version and s["ca"] is False and s["topic"] == "weather/outdoor/lite"
    (tmp_path / "version.txt").write_text("2.0.6\n")
    (tmp_path / "ca.py").write_text('CA = ""')
    s = m.get_status()
    assert s["firmware"] == "2.0.6" and s["ca"] is True


@pytest.mark.parametrize("vbus,checked", [(1, True), (0, False)])
def test_a_failed_send_still_checks_for_a_firmware_fix_on_usb(fw, monkeypatch, vbus, checked):
    """A node that can't send (no ca.py, old password) can be fixed by an update, on USB."""
    fw.vbus = vbus
    fw.vsys_raw = 65535    # a full battery: on battery it's the failed send that skips the check
    calls = []
    monkeypatch.setitem(sys.modules, "ota", types.SimpleNamespace(
        check=lambda host, port, reboot=True: calls.append(host), fetch_settings=lambda host, port: None))

    def no_ca(batch, rssi):
        raise OSError("ca.py missing")
    monkeypatch.setattr(fw.main, "send", no_ca)
    fw.main.ON_USB = bool(vbus)
    fw.main.run_once()
    assert bool(calls) is checked
    assert "ca.py missing" in fw.main.STATUS["error"]


@pytest.fixture
def station_link(fw, monkeypatch):
    """main.py with a fake ca.py and MQTT client: hosts listed in `down` can't be reached,
    and `refuse` makes the broker turn down the login."""
    m = fw.main
    cfgm = sys.modules["config"]
    cfgm.MQTT_HOST, cfgm.MQTT_SERVER_NAME, cfgm.MQTT_USER, cfgm.MQTT_PASSWORD = "10.0.0.9", "zero", "lite", "pw"
    monkeypatch.setitem(sys.modules, "ca", types.SimpleNamespace(CA="pem"))
    monkeypatch.setattr(m, "pem_to_der", lambda pem: b"der")
    link = types.SimpleNamespace(down=set(), refuse=False, tried=[])

    class Client:
        def __init__(self, cid, host, *a, **kw):
            self.host = host

        def connect(self):
            link.tried.append(self.host)
            if self.host in link.down:
                raise OSError("ECONNREFUSED")
            if link.refuse:
                raise OSError("broker refused the login (code 5)")

        def disconnect(self):
            pass
    monkeypatch.setattr(m, "Client", Client)
    return m, link


def test_station_is_found_by_name_when_its_ip_changed(station_link):
    m, link = station_link
    link.down = {"10.0.0.9"}
    assert m.connect_station().host == "zero" and m.STATION["host"] == "zero"
    assert any("reached at zero" in line for line in m.LOGS)
    link.down = {"10.0.0.9", "zero"}
    with pytest.raises(OSError, match="can't reach the station at 10.0.0.9 or zero:8883"):
        m.connect_station()


def test_full_name_first_then_the_ip_fallback(station_link):
    m, link = station_link
    cfgm = sys.modules["config"]
    cfgm.MQTT_HOST, cfgm.MQTT_FALLBACK = "zero.lan.example.net", "10.0.0.9"
    assert m.station_hosts() == ["zero.lan.example.net", "10.0.0.9", "zero"]
    link.down = {"zero.lan.example.net"}
    assert m.connect_station().host == "10.0.0.9"


def test_a_refused_login_is_reported_and_not_retried_by_name(station_link):
    m, link = station_link
    link.refuse = True
    with pytest.raises(OSError, match="refused the Pico's MQTT login"):
        m.connect_station()
    assert link.tried == ["10.0.0.9"]


def test_test_connection_button_says_what_happened(station_link, monkeypatch):
    m, link = station_link
    wlan = types.SimpleNamespace(isconnected=lambda: True)
    sys.modules["network"].STA_IF = 0
    sys.modules["network"].WLAN = lambda kind: wlan
    ok, msg = m.test_connection()
    assert ok and "Connected to the station at 10.0.0.9:8883 and logged in as lite" in msg
    link.refuse = True
    ok, msg = m.test_connection()
    assert not ok and "refused" in msg and m.STATUS["error"] == msg
    wlan.isconnected = lambda: False
    m.STATUS["mode"] = "setup"
    ok, msg = m.test_connection()
    assert not ok and "setup hotspot" in msg


def test_settings_from_the_station_are_saved_once(fw, monkeypatch, tmp_path):
    m = fw.main
    Path("config.py").write_text("INTERVAL = 300\n")
    served = {"id": "abc123", "settings": {"INTERVAL": 600, "WIFI_SSID": "x"}}
    ota = types.SimpleNamespace(fetch_settings=lambda host, port: served, SETTINGS_DONE="settings-applied.txt",
                                settings_applied=lambda: Path("settings-applied.txt").read_text()
                                if Path("settings-applied.txt").exists() else "")
    monkeypatch.setitem(sys.modules, "ota", ota)
    monkeypatch.syspath_prepend(str(FIRMWARE))
    monkeypatch.delitem(sys.modules, "webui")   # the real one (the fixture's is a stub)
    sys.modules["config"].INTERVAL = 300
    assert m.apply_remote_settings("station") is True
    assert "INTERVAL = 600" in Path("config.py").read_text()
    assert Path("settings-applied.txt").read_text() == "abc123"
    assert any("WIFI_SSID" in line and "ignored" in line for line in m.LOGS)
    assert m.apply_remote_settings("station") is False      # same id: nothing to do


def test_short_and_full_names_both_work(station_link, monkeypatch):
    """A short name is tried as it is, then with the local domain; the certificate is
    always checked against the short name, which is the one it has."""
    m, link = station_link
    cfgm = sys.modules["config"]
    names = []
    real_client = m.Client

    class Client(real_client):
        def __init__(self, cid, host, *a, server_name=None, **kw):
            super().__init__(cid, host)
            names.append((host, server_name))
    monkeypatch.setattr(m, "Client", Client)
    del cfgm.MQTT_SERVER_NAME
    cfgm.MQTT_DOMAIN, cfgm.MQTT_FALLBACK = "lan.example.net", "10.0.0.9"
    cfgm.MQTT_HOST = "zero"
    assert m.station_hosts() == ["zero", "zero.lan.example.net", "10.0.0.9"]
    link.down = {"zero"}                          # this router doesn't know bare names
    assert m.connect_station().host == "zero.lan.example.net"
    assert names[-1] == ("zero.lan.example.net", "zero")
    cfgm.MQTT_HOST = "zero.lan.example.net"       # the full name, no MQTT_SERVER_NAME set
    link.down = set()
    m.connect_station()
    assert names[-1] == ("zero.lan.example.net", "zero")
    cfgm.MQTT_HOST = "10.0.0.9"
    m.connect_station()
    assert names[-1] == ("10.0.0.9", "10.0.0.9")


def volts(v):
    """The ADC reading for a cell at v on VSYS (GPIO29 reads VSYS / 3)."""
    return int(v / (3 * 3.3) * 65535)


def test_low_battery_mode_still_sends_one_reading_an_hour(fw):
    fw.now_ms = fw.main.WEBUI_STARTUP_MS            # past the start-up window
    fw.vsys_raw = volts(3.2)
    seconds, _ = fw.main.run_once()
    assert seconds == 3600 and fw.sent, "sends, then sleeps an hour"
    assert fw.sent[-1][-1]["battery_v"] < 3.3
    assert fw.main.load_state()["low"] is True and not fw.main.webui_awake()


def test_below_the_cutoff_everything_stops_until_the_cell_recovers(fw, monkeypatch):
    fw.now_ms = 0                                   # even inside the start-up window
    readings = []
    monkeypatch.setattr(fw.main, "read_sensor", lambda: readings.append(1) or {"temp_c": 5.0})
    fw.vsys_raw = volts(2.9)
    seconds, wlan = fw.main.run_once()
    assert (seconds, wlan) == (3600, None) and not fw.sent and not readings
    assert fw.main.load_state()["cut"] is True and fw.main.webui_awake() is False
    assert "below 3.00 V" in fw.main.STATUS["error"]
    fw.vsys_raw = volts(3.4)                        # recovering, not yet at the 3.50 V resume level
    assert fw.main.run_once()[0] == 3600 and not fw.sent and not readings
    fw.vsys_raw = volts(3.6)                        # back: normal readings again
    seconds, _ = fw.main.run_once()
    assert seconds == 300 and fw.sent and readings
    assert not fw.main.load_state().get("cut")


def test_two_aas_have_no_cutoff(fw, monkeypatch):
    monkeypatch.setattr(fw.main, "CUTOFF_V", None)  # BATTERY = "aa2"
    fw.now_ms = fw.main.WEBUI_STARTUP_MS
    fw.vsys_raw = volts(2.4)
    fw.main.run_once()
    assert not fw.main.load_state().get("cut")


# ---- switched sensor power ------------------------------------------------------------
def test_sensor_is_powered_only_while_reading(fw, monkeypatch):
    sys.modules["config"].SENSOR_POWER_PIN = 7
    monkeypatch.setattr(fw.main.time, "sleep_ms", lambda ms: fw.sleeps.append(ms))
    seen = []

    def read():
        seen.append([c for c in fw.pin_calls if c[0] == 7][-1])   # power state while reading
        return {"temp_c": 1.0}
    monkeypatch.setattr(fw.main, "_read_sensor", read)
    assert fw.real_read_sensor() == {"temp_c": 1.0}
    assert seen == [(7, 1, 1)]                                      # on, output, high
    assert fw.sleeps == [20]                                        # settle before reading
    calls = fw.pin_calls
    assert calls[-1] == (7, 1, 0)                                   # off afterwards...
    assert (4, 0, None) in calls[-3:] and (5, 0, None) in calls[-3:]  # ...I2C pins let go first


def test_sensor_power_goes_off_even_when_the_reading_fails(fw, monkeypatch):
    sys.modules["config"].SENSOR_POWER_PIN = 6
    monkeypatch.setattr(fw.main.time, "sleep_ms", lambda ms: None)

    def broken():
        raise OSError("no BME688/BME680/BME280/BMP280 found")
    monkeypatch.setattr(fw.main, "_read_sensor", broken)
    with pytest.raises(OSError):
        fw.real_read_sensor()
    assert fw.pin_calls[-1] == (6, 1, 0)


@pytest.mark.parametrize("setting", ["unset", None, 6])
def test_sensor_power_is_switched_on_gp6_by_default(fw, monkeypatch, setting):
    """None is what earlier versions saved as the default, so it can't mean "off": the
    owner would move the wire and the sensor would never get power."""
    config = sys.modules["config"]
    if setting == "unset":
        monkeypatch.delattr(config, "SENSOR_POWER_PIN", raising=False)
    else:
        config.SENSOR_POWER_PIN = setting
    monkeypatch.setattr(fw.main.time, "sleep_ms", lambda ms: None)
    monkeypatch.setattr(fw.main, "_read_sensor", lambda: {"temp_c": 1.0})
    fw.real_read_sensor()
    assert [c for c in fw.pin_calls if c[1] == 1] == [(6, 1, 1), (6, 1, 0)]      # on, then off


def test_the_page_and_example_agree_on_the_default(fw):
    import importlib.util
    spec = importlib.util.spec_from_file_location("real_webui", FIRMWARE / "webui.py")
    webui = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(webui)
    default = next(f[3] for f in webui.fields() if f[0] == "SENSOR_POWER_PIN")
    choices = [v for v, _ in webui.CHOICES["SENSOR_POWER_PIN"]]
    example = {}
    exec((FIRMWARE / "config_example.py").read_text(), example)
    assert default == choices[0] == example["SENSOR_POWER_PIN"] == fw.main.SENSOR_POWER_PINS[0] == 6
    assert choices == [*fw.main.SENSOR_POWER_PINS, 0]


@pytest.mark.parametrize("pin", [0, 4, 22, 29, "6"])
def test_sensor_stays_always_on_when_asked_or_mistyped(fw, monkeypatch, pin):
    sys.modules["config"].SENSOR_POWER_PIN = pin
    monkeypatch.setattr(fw.main, "_read_sensor", lambda: {"temp_c": 1.0})
    fw.real_read_sensor()
    assert not [c for c in fw.pin_calls if c[1] == 1]               # nothing driven
