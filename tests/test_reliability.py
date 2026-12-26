"""Things that go wrong in a real house: a sensor that stops answering, a power cut half
way through a write, a broker that hands over old messages, a connection that drops."""
import csv
import importlib
import io
import json
import os
import re
import socket
import sqlite3
import subprocess
import sys
import tarfile
import time
import types
from datetime import datetime
from pathlib import Path

import pytest

from weatherstation import db, display, fallback, lite, mqttutil, pico_ota, publisher, sdnotify, sensors, updates
from weatherstation.display_settings import DisplaySettings
from weatherstation.panels import HeadlessFeed

from conftest import login
from test_display_backup import STATION
from test_lite_main import fw  # noqa: F401 - fixture

ROOT = Path(__file__).resolve().parents[1]


class Store:
    def __init__(self, s=None):
        self.s = s or DisplaySettings(fallback="off")

    def load(self):
        return self.s


def message(topic, data, retain=False):
    return types.SimpleNamespace(topic=topic, payload=json.dumps(data).encode(), retain=retain)


# ---- sensors that come and go -----------------------------------------------------------
def test_a_sensor_is_opened_again_after_errors_and_the_log_stays_short(caplog):
    clock = types.SimpleNamespace(t=0.0)
    chip = types.SimpleNamespace(ok=False, opened=0)

    def open_():
        chip.opened += 1
        if not chip.ok:
            raise ValueError("No I2C device at address: 0x77")      # what the Adafruit driver raises
        return "chip"
    dev = sensors.Device("BME688", open_, clock=lambda: clock.t)
    for clock.t in range(0, 600):
        with pytest.raises(OSError):
            dev.read(str)
    assert chip.opened <= 600 / dev.RETRY + 2          # not hammered every second
    assert caplog.text.count("not answering") == 1     # said once, not 600 times
    chip.ok, clock.t = True, 700
    assert dev.read(str) == "chip"
    assert dev.read(lambda d: d.upper()) == "CHIP" and chip.opened <= 600 / dev.RETRY + 3


def test_one_bad_read_costs_one_sample_not_thirty_seconds():
    dev = sensors.Device("ADS1115", lambda: iter([1]), clock=lambda: 0.0)
    calls = []

    def flaky(_):
        calls.append(1)
        if len(calls) == 1:
            raise OSError("Remote I/O error")
        return 1.0
    with pytest.raises(OSError):
        dev.read(flaky)
    assert dev.read(flaky) == 1.0                       # the very next try, same second


def run_publisher(monkeypatch, tmp_path, fake, readings=2, speed=200.0):
    """The real publisher.main() with a fake Sensors, for a couple of intervals."""
    for k, v in dict(DB_PATH=str(tmp_path / "w.db"), STATE_DIR=str(tmp_path), PUBLISH_INTERVAL="10",
                     WIND_SAMPLE="0.5", MQTT_HOST="", SENSOR_SOURCE="local").items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(publisher, "Sensors", fake)
    monkeypatch.setattr(publisher.signal, "signal", lambda *a: None)
    start, real = time.monotonic(), time.monotonic
    monkeypatch.setattr(publisher, "time", types.SimpleNamespace(
        monotonic=lambda: start + (real() - start) * speed, sleep=lambda s: time.sleep(s / speed),
        time=lambda: 1_800_000_000 + (real() - start) * speed))
    stored = []

    class Done(Exception):
        pass

    def store(conn, client, cfg, ts, rec):
        stored.append(rec)
        if len(stored) == readings:
            raise Done()
    monkeypatch.setattr(publisher, "store_and_publish", store)
    with pytest.raises(Done):
        publisher.main()
    return stored


def test_wind_carries_on_when_the_bme688_dies(monkeypatch, tmp_path):
    """Its driver reports a timeout as RuntimeError, which used to end the publisher."""
    class Dead(sensors.Sensors):
        def _open_bme(self):
            raise RuntimeError("Timeout while reading sensor data")

        def _open_ads(self):
            return types.SimpleNamespace(voltage=1.2), None
    out = run_publisher(monkeypatch, tmp_path, Dead)
    assert all(r["wind_ms"] == pytest.approx(16.2, abs=0.1) and r["temp_c"] is None for r in out)


def test_temperature_carries_on_when_the_wind_input_dies(monkeypatch, tmp_path):
    class Dead(sensors.Sensors):
        def _open_bme(self):
            return types.SimpleNamespace(temperature=5.0, relative_humidity=50.0, pressure=1000.0, gas=1.0)

        def _open_ads(self):
            raise OSError(121, "Remote I/O error")
    out = run_publisher(monkeypatch, tmp_path, Dead)
    assert all(r["temp_c"] == 5.0 and r["wind_ms"] is None for r in out)


# ---- MQTT ------------------------------------------------------------------------------
def test_an_error_in_a_callback_does_not_end_the_network_thread(caplog):
    from weatherstation.config import MqttConfig
    client = mqttutil.make_client(MqttConfig(True, "h", 1883, False, "", "", "", "w/o"), "test")
    assert client.suppress_exceptions is True

    def broken(*_):
        raise RuntimeError("buzzer")
    assert mqttutil.safe(broken)(1, 2) is None
    assert "buzzer" in caplog.text


def test_an_old_message_kept_by_the_broker_is_shown_as_old():
    d = HeadlessFeed(None, Store())
    d.topic = "w/o"
    now = time.time()
    old = {**STATION, "ts": int(now) - 6 * 3600}
    d.on_message(None, None, message("w/o", old, retain=True))
    assert d.tick()["stale"] is True
    d.on_message(None, None, message("w/o", {**old, "ts": int(now) - 30}, retain=True))
    assert d.tick()["stale"] is False
    # a live message counts from now even if the station's clock is wrong
    d.rx = 0.0
    d.on_message(None, None, message("w/o", old))
    assert d.tick()["stale"] is False


def test_an_old_kept_message_sounds_no_alarm(monkeypatch):
    d = HeadlessFeed(None, Store(DisplaySettings(quiet_start=0, quiet_end=0)))
    d.topic, beeps = "w/o", []
    d.beep = beeps.append
    old = int(time.time()) - 5 * 3600
    alert = {"id": "abc", "event": "Tornado Warning", "severity": "Extreme", "warning": True}
    d.on_message(None, None, message("w/o", {**STATION, "gust_ms": 40.0, "ts": old}, retain=True))
    d.on_message(None, None, message("w/o/forecast", {"ts": old, "alerts": [alert]}, retain=True))
    assert beeps == []
    d.on_message(None, None, message("w/o/forecast", {"ts": int(time.time()), "alerts": [alert]}))
    d.on_message(None, None, message("w/o", {**STATION, "gust_ms": 40.0}))
    assert beeps == ["warning", "alert"]


def test_readings_a_lite_node_saved_up_are_stored_but_not_announced(tmp_path):
    sent = []
    client = types.SimpleNamespace(publish=lambda topic, payload, **k: sent.append((topic, json.loads(payload))))
    cfg = types.SimpleNamespace(mqtt=types.SimpleNamespace(topic="w/o"), db_path=tmp_path / "w.db")
    conn = db.connect(tmp_path / "w.db")
    now = 1_800_000_000
    for age in (7200, 3600, 300, 0):
        publisher.store_and_publish(conn, client, cfg, now - age, {"temp_c": 1.0}, now=now)
    assert conn.execute("SELECT COUNT(*) FROM readings").fetchone()[0] == 4
    assert [m["ts"] for t, m in sent if t == "w/o"] == [now]


def test_backup_source_waits_after_a_reply_it_cannot_read(monkeypatch, tmp_path):
    s = DisplaySettings(fallback="open-meteo", latitude=39.8, longitude=-89.6, backup_first=True)
    d = HeadlessFeed(types.SimpleNamespace(display_type="kiosk"), Store(s))
    sup = display.Supervisor(d, None, tmp_path)
    asked = []

    def odd(*a):
        asked.append(1)
        return fallback.parse_open_meteo({"current": {"temperature_2m": 1},
                                          "hourly": {"precipitation_probability": 5}})
    monkeypatch.setattr(fallback, "fetch", odd)
    for i in range(30):                   # 90 seconds of the supervisor's loop
        sup.check_backup(1000.0 + i * 3)
    assert len(asked) == 1 and sup.bk["error"]


def test_an_old_nws_observation_is_not_the_weather_now():
    def obs(hours):
        t = datetime.fromtimestamp(1_800_000_000 - hours * 3600).astimezone().isoformat()
        return {"properties": {"timestamp": t, "temperature": {"unitCode": "wmoUnit:degC", "value": 3}}}
    assert fallback.parse_nws_observation(obs(1), now=1_800_000_000)["temp_c"] == 3.0
    with pytest.raises(fallback.BackupError, match="9 h old"):
        fallback.parse_nws_observation(obs(9), now=1_800_000_000)


# ---- the Rainbow HAT -------------------------------------------------------------------
class Hat:
    """Counts writes; `fail` makes the display's next writes fail."""
    def __init__(self):
        self.leds, self.shown, self.fail = [], [], 0
        hat = self

        class Text:
            def clear(self): pass
            def set_brightness(self, n): pass

            def print_str(self, t):
                hat.shown.append(t)
            print_number_str = print_str

            def show(self):
                if hat.fail:
                    hat.fail -= 1
                    raise OSError(121, "Remote I/O error")

        class Leds:
            def __init__(self): self.px = {}
            def clear(self): self.px = {}
            def set_pixel(self, i, r, g, b, brightness): self.px[i] = (r, g, b)
            def show(self): hat.leds.append(self.px.get(0))
        pad = types.SimpleNamespace(press=lambda: (lambda fn: fn))
        self.display, self.rainbow = Text(), Leds()
        self.touch = types.SimpleNamespace(A=pad, B=pad, C=pad)


def hat_display(monkeypatch, **settings):
    clock = types.SimpleNamespace(t=1_800_000_000.0)

    def sleep(s):
        clock.t += s
    monkeypatch.setattr(display, "time", types.SimpleNamespace(
        time=lambda: clock.t, monotonic=lambda: clock.t, sleep=sleep))
    s = DisplaySettings(quiet_start=0, quiet_end=0, fallback="off", **settings)
    d = display.Display(None, Store(s), rh=Hat())
    d.data, d.rx, d.clock = display.sanitize(json.dumps(STATION).encode()), clock.t, clock
    return d


@pytest.mark.parametrize("page_seconds", [2, 3, 4, 5])
@pytest.mark.parametrize("pinned", [False, True])
def test_the_warning_led_blinks_whatever_the_page_time(monkeypatch, page_seconds, pinned):
    d = hat_display(monkeypatch, page_seconds=page_seconds)
    d.pinned = pinned
    d.forecast = {"local": None, "next12": None,
                  "alerts": [{"id": "a", "event": "Tornado Warning", "severity": "Extreme", "warning": True}]}
    start = d.clock.t
    while d.clock.t < start + 60:
        d.rx = d.clock.t
        d.cycle()
    on = [px == (255, 0, 0) for px in d.rh.leds]
    changes = sum(a != b for a, b in zip(on, on[1:], strict=False))
    assert changes >= 40                 # about once a second, for a minute


def test_the_display_rides_out_a_few_bus_errors(monkeypatch):
    d = hat_display(monkeypatch)
    d.rh.fail = 3
    cycles = []

    def cycle(orig=d.cycle):
        cycles.append(1)
        if len(cycles) > 4:
            raise KeyboardInterrupt
        d.rx = d.clock.t
        orig()
    d.cycle = cycle
    with pytest.raises(KeyboardInterrupt):
        d.run()
    d.rh.fail = 1000                     # but a display that's gone ends the program
    d.cycle = lambda: d.show("X")
    with pytest.raises(OSError):
        d.run()


def test_no_minus_zero():
    assert display.pages({**STATION, "temp_c": -0.3}, False, None)[0][1] == "0C"
    assert display.pages({**STATION, "temp_c": -17.9}, True, -0.2)[0][1] == "0F"
    assert display.whole(-1.0) == "-1" and display.whole(10.0) == "10"


def test_a_screen_that_did_not_start_gets_another_try(monkeypatch):
    from weatherstation import panels
    clock = types.SimpleNamespace(t=0.0)

    def sleep(s):
        clock.t += s
    monkeypatch.setattr(panels, "time", types.SimpleNamespace(
        monotonic=lambda: clock.t, sleep=sleep, time=time.time))
    feed = HeadlessFeed(None, Store())
    feed.screen_error = "OSError: no device"
    with pytest.raises(SystemExit) as e:
        feed.run()
    assert e.value.code == 1 and 890 < clock.t < 920      # systemd restarts it


def test_the_status_file_lives_in_memory_when_systemd_provides_a_folder(monkeypatch, tmp_path):
    monkeypatch.setenv("DISPLAY_RUN_DIR", str(tmp_path / "none"))
    assert display.status_file(tmp_path) == tmp_path / "display_status.json"
    (tmp_path / "run").mkdir()
    monkeypatch.setenv("DISPLAY_RUN_DIR", str(tmp_path / "run"))
    assert display.status_file(tmp_path) == tmp_path / "run" / "display_status.json"


def test_watchdog_messages_reach_systemd(monkeypatch, tmp_path):
    path = str(tmp_path / "notify")
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as s:
        s.bind(path)
        s.settimeout(2)
        monkeypatch.setattr(sdnotify, "_last", 0.0)
        assert sdnotify.alive(100.0) is False             # not run by systemd
        monkeypatch.setenv("NOTIFY_SOCKET", path)
        assert sdnotify.alive(100.0) and s.recv(64) == b"WATCHDOG=1"
        assert not sdnotify.alive(101.0) and sdnotify.alive(100.0 + sdnotify.EVERY)


def test_services_with_a_watchdog_report_often_enough():
    for unit, source in (("weather-publisher", "publisher.py"), ("weather-display", "display.py")):
        text = (ROOT / f"systemd/{unit}.service").read_text()
        assert int(re.search(r"^WatchdogSec=(\d+)$", text, re.M).group(1)) >= 5 * sdnotify.EVERY
        assert "sdnotify.alive()" in (ROOT / "src/weatherstation" / source).read_text()


# ---- power cuts --------------------------------------------------------------------------
def test_damaged_firmware_records_do_not_take_down_the_dashboard(tmp_path):
    store = pico_ota.PicoOTAStore(ROOT / "firmware/pico", tmp_path)
    store.stage_local()
    (tmp_path / "pico-ota/active.json").write_text("")            # cut off while saving
    st = store.status()
    assert st["staged_version"] is None and st["update_pending"] is False
    store.stage_local()                                          # staging again repairs it
    assert store.status()["staged_version"] == st["station_version"]


def test_the_same_pico_settings_can_be_sent_again(tmp_path):
    store = pico_ota.PicoOTAStore(ROOT / "firmware/pico", tmp_path)
    first = store.stage_settings({"INTERVAL": 600})
    time.sleep(0.01)
    assert store.stage_settings({"INTERVAL": 600}) != first


def test_an_update_cut_off_by_a_power_cut_does_not_block_the_next(tmp_path, monkeypatch):
    sd = tmp_path / "s"
    sd.mkdir()
    u = updates.Updater(tmp_path, sd, installed="2.0.12", app_dir=tmp_path)

    def running(started):
        (sd / "status.json").write_text(json.dumps(
            {"state": "running", "version": "2.0.13", "message": "Installing", "time": int(started)}))
    now = time.time()
    monkeypatch.setattr(updates, "boot_time", lambda: now - 3600)
    running(now - 600)
    assert u.busy() and u.status()["state"] == "running"          # really running
    running(now - 7200)                                           # started before this Pi did
    assert not u.busy() and "interrupted" in u.status()["message"]
    monkeypatch.setattr(updates, "boot_time", lambda: None)
    running(now - 4 * 3600)                                       # longer than an update may take
    assert not u.busy()
    u.request("2.0.13")
    assert (tmp_path / "update-request").read_text() == "2.0.13"


def test_a_half_installed_version_can_be_installed_again(tmp_path):
    u = updates.Updater(tmp_path, tmp_path, installed="2.0.12", app_dir=tmp_path)
    assert u.offers("2.0.13") and not u.offers("2.0.12") and not u.offers("2.0.11")
    (tmp_path / ".incomplete").touch()
    assert u.offers("2.0.12") and not u.offers("2.0.11")


# ---- the scripts, run for real with their folders moved ----------------------------------
@pytest.fixture
def ctl(tmp_path):
    """weatherctl working in tmp_path, with stand-ins for the commands that need root."""
    root, bin_ = tmp_path / "root", tmp_path / "bin"
    for d in (root / "etc", root / "state", root / "app/installer", root / "upd", bin_):
        d.mkdir(parents=True)
    text = (ROOT / "weatherctl").read_text()
    for a, b in (("/etc/weather/tls", root / "etc"), ("CONF=/etc/weather/weather.conf", f"CONF={root / 'weather.conf'}"), ("/etc/mosquitto", root / "mosquitto"),
                 ("STATE_DIR=/var/lib/weather\n", f"STATE_DIR={root / 'state'}\n"),
                 ("APP_DIR=/opt/weather\n", f"APP_DIR={root / 'app'}\n"),
                 ("UPDATE_DIR=/var/lib/weather-update ", f"UPDATE_DIR={root / 'upd'} "),
                 ("[[ $EUID -eq 0 ]]", "true"), ("/var/tmp/", f"{tmp_path}/")):
        assert a in text, a
        text = text.replace(a, str(b))
    script = tmp_path / "weatherctl"
    script.write_text(text)
    calls = tmp_path / "calls"
    stubs = {"systemctl": f'echo "systemctl $*" >> {calls}', "chown": "true",
             "install": 'a=(); while (($#)); do case $1 in -o|-g) shift 2;; *) a+=("$1"); shift;; esac; done; '
                        'exec /usr/bin/install "${a[@]}"',
             "curl": f'while (($#)); do case $1 in -o) out=$2; shift 2;; *) url=$1; shift;; esac; done; '
                     f'cp "{tmp_path}/release/${{url##*/}}" "$out"'}
    for name, body in stubs.items():
        (bin_ / name).write_text(f"#!/usr/bin/env bash\n{body}\n")
        (bin_ / name).chmod(0o755)

    def run(*args):
        return subprocess.run(["bash", str(script), *args], capture_output=True, text=True,
                              env={**os.environ, "UPDATE_SETTLE": "0", "PATH": f"{bin_}:{os.environ['PATH']}"})
    return types.SimpleNamespace(run=run, root=root, tmp=tmp_path, calls=calls)


def make_cert(d, days, ca=True):
    def ssl(*a):
        subprocess.run(["openssl", *a], check=True, capture_output=True, cwd=d)
    ssl("req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes", "-keyout", "ca.key",
        "-out", "ca.crt", "-subj", "/CN=CA", "-days", "3650")
    ssl("req", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes", "-keyout", "server.key",
        "-out", "s.csr", "-subj", "/CN=pi")
    if ca:
        ssl("x509", "-req", "-in", "s.csr", "-CA", "ca.crt", "-CAkey", "ca.key", "-CAcreateserial",
            "-out", "server.crt", "-days", str(days))
    else:
        ssl("req", "-x509", "-key", "server.key", "-out", "server.crt", "-subj", "/CN=mine", "-days", str(days))


@pytest.mark.parametrize("days, ca, renewed", [(400, True, False), (30, True, True), (30, False, False)])
def test_the_certificate_is_renewed_only_when_it_runs_out(ctl, days, ca, renewed):
    d = ctl.root / "etc"
    make_cert(d, days, ca)
    before = (d / "server.crt").read_text()
    r = ctl.run("renew-cert", "--if-due")
    assert r.returncode == 0, r.stderr
    assert ((d / "server.crt").read_text() != before) is renewed
    if renewed:
        chk = subprocess.run(["openssl", "verify", "-CAfile", "ca.crt", "server.crt"], cwd=d, capture_output=True)
        left = subprocess.run(["openssl", "x509", "-in", "server.crt", "-noout", "-checkend", str(800 * 86400)],
                              cwd=d, capture_output=True)
        assert chk.returncode == 0 and left.returncode == 0
        assert "try-restart weather-web" in ctl.calls.read_text()


def test_a_failed_upgrade_can_be_run_again(ctl):
    """The new files, VERSION included, are copied early on: if a later step fails, the
    next try used to answer "already up to date" for good."""
    app, rel = ctl.root / "app", ctl.tmp / "release"
    (app / "installer/VERSION").write_text("1.0.0\n")
    rel.mkdir()
    src = ctl.tmp / "pi-weather-station-1.0.1"
    src.mkdir()
    (src / "VERSION").write_text("1.0.1\n")
    # like the real one: marks the install unfinished, copies itself, and may then fail
    (src / "install.sh").write_text(f"""set -e
touch {app}/.incomplete; echo 1.0.1 > {app}/installer/VERSION
[[ -e {ctl.tmp}/online ]]; rm {app}/.incomplete
""")
    name = "pi-weather-station-1.0.1.tar.gz"
    with tarfile.open(rel / name, "w:gz") as t:
        t.add(src, arcname=src.name)
    digest = subprocess.run(["sha256sum", name], cwd=rel, capture_output=True, text=True).stdout
    (rel / f"{name}.sha256").write_text(digest)

    def state():
        return json.loads((ctl.root / "upd/status.json").read_text())["state"]
    assert ctl.run("update", "1.0.1").returncode != 0 and state() == "failed"
    (ctl.tmp / "online").touch()
    r = ctl.run("update", "1.0.1")
    assert r.returncode == 0 and state() == "done", r.stdout + r.stderr
    assert ctl.run("update", "1.0.1").returncode == 0 and state() == "current"      # and now it's really done


@pytest.mark.parametrize("display, result", [
    ("active", "done"), ("inactive", "done"), ("activating", "problem"), ("failed", "problem")])
def test_an_update_checks_that_the_services_run(ctl, display, result):
    """install.sh ending without an error isn't enough: a display that keeps crashing is
    reported, not called a success."""
    app, rel, name = ctl.root / "app", ctl.tmp / "release", "pi-weather-station-1.0.1"
    (app / "installer/VERSION").write_text("1.0.0\n")
    (ctl.root / "weather.conf").write_text("ROLE=display\n")
    (ctl.tmp / name).mkdir()
    (ctl.tmp / name / "VERSION").write_text("1.0.1\n")
    (ctl.tmp / name / "install.sh").write_text(f"echo 1.0.1 > {app}/installer/VERSION; echo installing\n")
    rel.mkdir()
    with tarfile.open(rel / f"{name}.tar.gz", "w:gz") as t:
        t.add(ctl.tmp / name, arcname=name)
    digest = subprocess.run(["sha256sum", f"{name}.tar.gz"], cwd=rel, capture_output=True, text=True).stdout
    (rel / f"{name}.tar.gz.sha256").write_text(digest)
    (ctl.tmp / "bin/systemctl").write_text(f'#!/bin/sh\n[ "$1" = is-active ] && echo {display}\n[ {display} = active ]\n')
    assert ctl.run("update", "1.0.1").returncode == 0
    status, text = json.loads((ctl.root / "upd/status.json").read_text()), (ctl.root / "upd/update.log").read_text()
    assert status["state"] == result and "installing" in text and f"weather-display: {display}" in text
    assert ("SUCCESS: updated to 1.0.1" in text) == (result == "done")
    assert ("weather-display isn't running properly" in status["message"]) == (result == "problem")


def test_the_installer_marks_an_unfinished_install():
    text = (ROOT / "install.sh").read_text()
    body = text[text.index("\ninstall_app() {"):]
    assert body.index('"$APP_DIR/.incomplete"') < body.index('rm -rf "$APP_DIR/src"')
    for fn in ("\nupgrade() {", "\nmain() {"):
        part = text[text.index(fn):]
        assert part.index("install_units") < part.index("install_done")


# ---- web page ----------------------------------------------------------------------------
def test_a_form_token_that_is_not_ascii_is_refused_not_an_error(client):
    assert client.post("/login", data={"csrf": "é"}).status_code == 400


def test_exports_are_sent_in_pieces_and_complete(client):
    login(client)
    r = client.get("/api/export.csv?range=24h")
    rows = list(csv.reader(io.StringIO(r.get_data(as_text=True))))
    assert rows[0][:3] == ["ts", "iso_time", "temp_c"] and len(rows) in (1440, 1441, 1442)
    j = client.get("/api/export.json?range=24h").get_json()
    assert j["range"] == "24h" and j["station"] == "Test <station>"
    assert [r["ts"] for r in j["readings"]] == [int(x[0]) for x in rows[1:]]
    r = client.get("/api/export.json?range=7d")
    assert r.is_streamed and len(r.get_json()["readings"]) == 48 * 60


def test_an_export_with_no_readings_is_still_valid(client, tmp_path):
    login(client)
    conn = db.connect(tmp_path / "weather.db")
    conn.execute("DELETE FROM readings")
    conn.commit()
    conn.close()
    assert client.get("/api/export.json").get_json()["readings"] == []
    assert client.get("/api/export.csv").get_data(as_text=True).count("\n") == 1


def test_the_downloaded_backup_opens_and_leaves_nothing_behind(client, tmp_path):
    login(client)
    data = client.get("/api/backup.db").get_data()
    (tmp_path / "copy.db").write_bytes(data)
    c = sqlite3.connect(tmp_path / "copy.db")
    assert c.execute("SELECT COUNT(*) FROM readings").fetchone()[0] == 48 * 60
    assert c.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert not list(tmp_path.glob(".backup-*"))


def test_nas_backup_and_csv(tmp_path):
    from datetime import date, timedelta
    from weatherstation.exports import nas
    conn = db.connect(tmp_path / "w.db")
    db.insert(conn, int(time.time()) - 86400, {"temp_c": 1.0, "wind_dir_deg": 90.0})
    conn.close()
    out = nas.run(tmp_path / "w.db", tmp_path / "share", "pi", {}, 14, today=date.today())
    assert out["csv_days"] == 1
    files = list((tmp_path / "share/pi/backups").iterdir())
    assert [f.suffix for f in files] == [".db"]
    c = sqlite3.connect(files[0])
    assert c.execute("SELECT temp_c FROM readings").fetchone()[0] == 1.0
    day = date.today() - timedelta(days=1)
    assert ",90.0" in (tmp_path / f"share/pi/csv/{day:%Y}/weather-{day}.csv").read_text()
    assert not list(tmp_path.glob(".nas-backup*"))


def test_the_year_chart_uses_local_days(tmp_path, monkeypatch):
    monkeypatch.setenv("TZ", "EST5EDT,M3.2.0,M11.1.0")
    time.tzset()
    try:
        conn = db.connect(tmp_path / "w.db")
        cold = int(datetime(2026, 1, 10, 21, 0).timestamp())      # 9 pm: already the 11th in UTC
        summer = int(datetime(2026, 7, 4, 15, 0).timestamp())
        db.insert(conn, cold, {"temp_c": -20.0})
        db.insert(conn, cold - 12 * 3600, {"temp_c": 0.0})
        db.insert(conn, summer, {"temp_c": 30.0})
        h = db.history(conn, "1y", now=int(datetime(2026, 12, 24, 12, 0).timestamp()))
        assert [datetime.fromtimestamp(t).date().isoformat() for t in h["t"]] == ["2026-01-10", "2026-07-04"]
        assert h["temp_min"][0] == -20.0 and h["temp_max"][0] == 0.0
    finally:
        monkeypatch.delenv("TZ")
        time.tzset()


def test_one_bad_upload_setting_does_not_stop_the_others(monkeypatch):
    from weatherstation.exports import uploader
    for k, v in dict(CWOP_ENABLED="1", CWOP_CALLSIGN="FW1234", CWOP_LAT="1", CWOP_LON="1", CWOP_PORT="abc",
                     WU_ENABLED="1", WU_STATION_ID="KXX1").items():
        monkeypatch.setenv(k, v)
    targets, errors = uploader.build_targets({"WU_KEY": "k"})
    assert [t.name for t in targets] == ["wu"] and "cwop" in errors


# ---- Lite node -----------------------------------------------------------------------------
@pytest.fixture
def real_send(fw, monkeypatch):                                                  # noqa: F811
    """main.send() itself, talking to a fake broker that can hang up."""
    main = importlib.reload(sys.modules["main"])
    main.config.MQTT_TOPIC = "w/lite"
    broker = types.SimpleNamespace(got=[], drop_at=None, bad_close=False)

    class Client:
        def publish(self, topic, payload):
            if broker.drop_at is not None and len(broker.got) >= broker.drop_at:
                raise OSError("timed out")
            broker.got.append(json.loads(payload))

        def disconnect(self):
            if broker.bad_close:
                raise OSError("ECONNRESET")
    monkeypatch.setattr(main, "connect_station", Client)
    monkeypatch.setattr(main, "wifi_up", lambda *a, **k: types.SimpleNamespace(status=lambda k: -60))
    monkeypatch.setattr(main, "wifi_down", lambda w: None)
    monkeypatch.setattr(main, "set_clock", lambda: None)
    monkeypatch.setattr(main, "battery_volts", lambda: 3.9)
    monkeypatch.setattr(main, "read_sensor", lambda: {"temp_c": 20.0})
    main.config.OTA_ENABLED = False
    return types.SimpleNamespace(main=main, broker=broker)


def test_pico_does_not_resend_what_got_through(real_send):
    main, broker = real_send.main, real_send.broker
    main.save_queue([{"temp_c": i, "age": 0} for i in range(4)])
    broker.drop_at = 2
    main.run_once()
    assert [q["temp_c"] for q in main.load_queue()] == [2, 3, 20.0]
    broker.drop_at, broker.bad_close = None, True          # all delivered, then the link breaks
    main.run_once()
    assert main.load_queue() == [] and main.STATUS["error"] is None


def test_pico_says_when_its_sensor_is_silent(real_send, monkeypatch, tmp_path):
    main, broker = real_send.main, real_send.broker

    def no_sensor():
        raise OSError("no BME688/BME680/BME280/BMP280 found")
    monkeypatch.setattr(main, "read_sensor", no_sensor)
    main.run_once()
    note = json.dumps(broker.got[-1]).encode()
    assert main.load_queue() == []                                     # a note isn't kept for later
    broker.drop_at = 0
    main.run_once()
    assert main.load_queue() == []
    # the station: no reading is stored, but it knows the node is there
    assert lite.parse_reading(note, 100) is None and lite.sensor_silent(note)
    pico_ota.record_device_version(tmp_path, note)
    store = pico_ota.PicoOTAStore(ROOT / "firmware/pico", tmp_path)
    assert store.status()["sensor_silent"] is True and store.status()["last_seen"]
    pico_ota.record_device_version(tmp_path, b'{"temp_c": 1.0, "firmware_version": "2.0.13"}')
    assert store.status()["sensor_silent"] is False
    assert not lite.sensor_silent(b'{"temp_c": 1.0}') and not lite.sensor_silent(b"nonsense")


def test_pico_queue_survives_losing_power_while_saving(real_send, monkeypatch):
    main = real_send.main
    main.save_queue([{"temp_c": 1.0}])

    def cut(*a):
        raise KeyboardInterrupt
    monkeypatch.setattr(main.json, "dump", cut)
    with pytest.raises(KeyboardInterrupt):
        main.save_queue([{"temp_c": 1.0}, {"temp_c": 2.0}])
    assert main.load_queue() == [{"temp_c": 1.0}]


@pytest.mark.parametrize("low, resume, cutoff", [(3.8, 3.5, None), (3.3, 3.5, 3.7)])
def test_pico_low_battery_mode_cannot_flap(fw, low, resume, cutoff):               # noqa: F811
    c = sys.modules["config"]
    c.LOW_BATTERY_V, c.RESUME_BATTERY_V, c.CUTOFF_V = low, resume, cutoff
    main = importlib.reload(sys.modules["main"])
    assert main.RESUME_BATTERY_V > main.LOW_BATTERY_V
    assert cutoff is None or main.RESUME_BATTERY_V > main.CUTOFF_V


def test_power_cut_during_a_pico_update_never_brings_back_an_older_version(monkeypatch, tmp_path):
    """2.0.1's files are still there as .bak when 2.0.3 replaces 2.0.2. If the power goes
    after the first file is swapped, 2.0.2 must come back, not a mix with 2.0.1."""
    monkeypatch.syspath_prepend(str(ROOT / "firmware/pico"))
    monkeypatch.setitem(sys.modules, "machine", types.ModuleType("machine"))
    monkeypatch.chdir(tmp_path)
    monkeypatch.delitem(sys.modules, "ota", raising=False)
    ota = importlib.import_module("ota")
    names = ["main.py", "ota.py", "webui.py"]
    for n in names:
        Path(n).write_text("2.0.2")
        Path(n + ".bak").write_text("2.0.1")
    Path("version.txt").write_text("2.0.2")
    import hashlib
    sha = hashlib.sha256(b"2.0.3").hexdigest()

    def get(host, port, path, dest_file=None, timeout=8):
        if dest_file is None:
            return json.dumps({"version": "2.0.3", "files": dict.fromkeys(names, sha)}).encode()
        Path(dest_file).write_bytes(b"2.0.3")
    monkeypatch.setattr(ota, "_http_get", get)
    swaps, real = [], ota.safe_replace

    def cut(new, target):
        if swaps:
            raise KeyboardInterrupt
        swaps.append(target)
        real(new, target)
    monkeypatch.setattr(ota, "safe_replace", cut)
    with pytest.raises(KeyboardInterrupt):
        ota.check("station", reboot=False)
    assert Path("ota-pending.json").exists()
    monkeypatch.delitem(sys.modules, "boot", raising=False)
    boot_src = (ROOT / "firmware/pico/boot.py").read_text().split("\ntry:\n    check()")[0]
    ns = {"__name__": "boot"}
    exec(compile(boot_src, "boot.py", "exec"), ns)
    ns["rollback"](json.loads(Path("ota-pending.json").read_text()), "test")
    assert {n: Path(n).read_text() for n in names} == dict.fromkeys(names, "2.0.2")


def test_a_failed_pico_download_leaves_no_half_files(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(ROOT / "firmware/pico"))
    monkeypatch.setitem(sys.modules, "machine", types.ModuleType("machine"))
    monkeypatch.chdir(tmp_path)
    monkeypatch.delitem(sys.modules, "ota", raising=False)
    ota = importlib.import_module("ota")

    def get(host, port, path, dest_file=None, timeout=8):
        if dest_file is None:
            return b'{"version": "99.0.0", "files": {"main.py": "00"}}'
        Path(dest_file).write_bytes(b"half")
        raise OSError("timed out")
    monkeypatch.setattr(ota, "_http_get", get)
    with pytest.raises(OSError):
        ota.check("station", reboot=False)
    assert not list(tmp_path.glob("*.new"))
