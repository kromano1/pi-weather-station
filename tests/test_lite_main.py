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
                               reset_cause=1)

    class Pin:
        IN, OUT, PULL_UP = 0, 1, 2

        def __init__(self, id, mode=None, pull=None, value=None):
            self.id = id
            hw.pins.append(id)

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
    machine.PWRON_RESET, machine.DEEPSLEEP_RESET = 1, 4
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

    monkeypatch.setattr(main, "read_sensor", lambda: {"temp_c": 20.0, "humidity": 50.0, "pressure_hpa": 1013.0})
    sent = []
    monkeypatch.setattr(main, "wifi_up", lambda start: types.SimpleNamespace(status=lambda k: -60))
    monkeypatch.setattr(main, "wifi_down", lambda w: None)
    monkeypatch.setattr(main, "set_clock", lambda: None)
    monkeypatch.setattr(main, "send", lambda batch, rssi: sent.append(batch) or len(batch))
    monkeypatch.setattr(main, "ticks_ms", lambda: hw.now_ms)
    monkeypatch.setattr(main, "ticks_add", lambda a, b: a + b, raising=False)
    main.BOOT_MS = 0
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


@pytest.mark.parametrize("mode, boot_age", [("startup", 450000), ("webui", 700000), ("debug", 700000)])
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
        assert calls[1][1] == 15 * 60 * 1000


@pytest.mark.parametrize("mode", ["webui", "debug"])
def test_battery_awake_modes_time_out(fw, mode):
    fw.now_ms = 15 * 60 * 1000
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


def test_startup_and_awake_timeouts_persist_after_deep_sleep(fw):
    fw.now_ms = fw.main.WEBUI_STARTUP_MS
    fw.main.save_battery_elapsed(300000)
    fw.reset_cause = 4

    importlib.reload(fw.main)

    assert fw.main.ELAPSED_BASE_MS == fw.main.WEBUI_STARTUP_MS + 300000
    assert not fw.main.startup_window_active()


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
    assert s["firmware"] == "0.0.0" and s["ca"] is False and s["topic"] == "weather/outdoor/lite"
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
    monkeypatch.setitem(sys.modules, "ota", types.SimpleNamespace(check=lambda host, port: calls.append(host)))

    def no_ca(batch, rssi):
        raise OSError("ca.py missing")
    monkeypatch.setattr(fw.main, "send", no_ca)
    fw.main.ON_USB = bool(vbus)
    fw.main.run_once()
    assert bool(calls) is checked
    assert "ca.py missing" in fw.main.STATUS["error"]
