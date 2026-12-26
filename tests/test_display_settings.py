"""Rainbow HAT display settings: the store, the night schedule and the web page."""
import io
import json
import random
import subprocess
import zipfile
from datetime import datetime
from pathlib import Path

import pytest
from conftest import PASSWORD, csrf_from, https_client, login

from weatherstation.auth import AuthStore
from weatherstation.config import ConfigError, DisplayConfig, WebConfig
from weatherstation.display import current_level
from weatherstation.display_settings import (DisplaySettings, SettingsStore, defaults_from_env,
                                             level_index, scheduled_level, validate)
from weatherstation.web import create_app


def at(hh, mm=0):
    return datetime(2026, 12, 6, hh, mm)


# ---- defaults and the store ---------------------------------------------------
def test_defaults_come_from_the_existing_quiet_hours():
    s = defaults_from_env({"QUIET_START": "21", "QUIET_END": "6", "UNITS": "metric",
                           "FROST_ALERT_F": "30", "GUST_ALERT_MPH": "bad"})
    assert (s.quiet_start, s.quiet_end, s.units, s.frost_alert_f) == ("21:00", "06:00", "metric", 30.0)
    assert s.gust_alert_mph == 40.0          # invalid value: default kept
    assert s.night_mode == "off" and s.dim_before == 60


def test_store_saves_reloads_and_resets(tmp_path):
    store = SettingsStore(tmp_path, DisplaySettings(quiet_start=22))
    s, errors = store.save({"night_mode": "dim", "brightness": "4", "buzzer": False})
    assert not errors and (s.night_mode, s.brightness, s.buzzer) == ("dim", 4, False)
    assert SettingsStore(tmp_path).load().night_mode == "dim"
    assert (tmp_path / "display_settings.json").stat().st_mode & 0o777 == 0o600
    assert store.reset().night_mode == "off"


def test_store_saves_nothing_if_any_field_is_invalid(tmp_path):
    store = SettingsStore(tmp_path, DisplaySettings())
    s, errors = store.save({"night_mode": "dim", "quiet_start": "25"})
    assert errors == ["quiet_start"] and s.night_mode == "off"
    assert not (tmp_path / "display_settings.json").exists()


@pytest.mark.parametrize("raw", [{"brightness": "1.5"}, {"page_seconds": "nan"}, {"units": "kelvin"},
                                 {"wake_seconds": "9"}, {"brightness": True}, {"dim_before": "-1"}])
def test_validate_rejects(raw):
    assert validate(raw)[1]


def test_unknown_keys_and_a_corrupt_file_are_ignored(tmp_path):
    (tmp_path / "display_settings.json").write_text('{"evil": 1, "brightness": 2}')
    assert SettingsStore(tmp_path, DisplaySettings()).load().brightness == 2
    (tmp_path / "display_settings.json").write_text("not json")
    assert SettingsStore(tmp_path, DisplaySettings(brightness=3)).load().brightness == 3


# ---- schedule -----------------------------------------------------------------
def test_schedule_dims_before_and_turns_off_in_quiet_hours():
    s = DisplaySettings(quiet_start=22, quiet_end=7, night_mode="off", dim_before=60)
    assert scheduled_level(s, at(20, 59)) == "normal"
    assert scheduled_level(s, at(21, 0)) == "dim"
    assert scheduled_level(s, at(21, 59)) == "dim"
    assert scheduled_level(s, at(22, 0)) == "off"
    assert scheduled_level(s, at(3)) == "off"
    assert scheduled_level(s, at(7)) == "normal"


def test_schedule_dim_window_wraps_past_midnight():
    s = DisplaySettings(quiet_start=0, quiet_end=6, dim_before=90)
    assert scheduled_level(s, at(22, 30)) == "dim" and scheduled_level(s, at(22, 29)) == "normal"


def test_no_quiet_hours_means_always_normal():
    s = DisplaySettings(quiet_start=7, quiet_end=7, dim_before=60)
    assert {scheduled_level(s, at(h)) for h in range(24)} == {"normal"}


def test_quiet_hours_to_the_minute():
    s = DisplaySettings(quiet_start="22:45", quiet_end="10:30", dim_before=30)
    for hh, mm, level in ((22, 14, "normal"), (22, 15, "dim"), (22, 44, "dim"), (22, 45, "off"),
                          (0, 0, "off"), (10, 29, "off"), (10, 30, "normal")):
        assert scheduled_level(s, at(hh, mm)) == level, (hh, mm)
    same_hour = DisplaySettings(quiet_start="13:10", quiet_end="13:40", dim_before=0)
    assert [scheduled_level(same_hour, at(13, m)) for m in (9, 10, 39, 40)] == ["normal", "off", "off", "normal"]
    all_but_a_moment = DisplaySettings(quiet_start="13:40", quiet_end="13:10")
    assert scheduled_level(all_but_a_moment, at(13, 20)) == "dim" and scheduled_level(all_but_a_moment, at(13, 9)) == "off"


@pytest.mark.parametrize("value, kept", [
    (22, "22:00"), ("7", "07:00"), ("07", "07:00"), ("10:30", "10:30"), ("0:05", "00:05"), (" 23:59 ", "23:59"),
    ("24:00", None), ("24", None), ("7:5", None), ("7:60", None), ("", None), ("10:30 pm", None), (True, None),
    (7.5, None), (None, None), ("-1", None), ("\u0667", None)])
def test_clock_values(value, kept):
    clean, errors = validate({"quiet_end": value})
    assert (clean, errors) == (({"quiet_end": kept}, []) if kept else ({}, ["quiet_end"]))


def test_settings_saved_as_whole_hours_still_work(tmp_path):
    (tmp_path / "display_settings.json").write_text('{"quiet_start": 21, "quiet_end": 6, "night_mode": "dim"}')
    s = SettingsStore(tmp_path).load()
    assert (s.quiet_start, s.quiet_end, s.night_mode) == ("21:00", "06:00", "dim")


def test_minutes_from_the_installer_reach_the_display(monkeypatch):
    monkeypatch.setenv("QUIET_START", "22")
    monkeypatch.setenv("QUIET_END", "10:30")
    cfg = DisplayConfig.from_env()           # the display won't start if this raises
    assert (cfg.quiet_start, cfg.quiet_end) == ("22:00", "10:30") and defaults_from_env().quiet_end == "10:30"
    monkeypatch.setenv("QUIET_END", "10:75")
    with pytest.raises(ConfigError, match="QUIET_END"):
        DisplayConfig.from_env()


@pytest.mark.parametrize("typed, ok", [
    ("7", 1), ("07", 1), ("0", 1), ("23", 1), ("10:30", 1), ("7:05", 1), ("23:59", 1), ("00:00", 1),
    ("24", 0), ("24:00", 0), ("10:3", 0), ("10:60", 0), ("10.30", 0), ("7am", 0), (":30", 0), ("123", 0)])
def test_installer_accepts_the_same_times(typed, ok):
    text = (Path(__file__).parent.parent / "install.sh").read_text()
    rule = next(line for line in text.splitlines() if line.startswith("RE_CLOCK="))
    r = subprocess.run(["bash", "-c", rule + '\n[[ $1 =~ $RE_CLOCK ]]', "-", typed])
    assert (r.returncode == 0) == bool(ok)


def test_button_c_wake_beats_the_schedule_and_dim_never_brighter_than_day():
    s = DisplaySettings(quiet_start=22, quiet_end=7, brightness=2, dim_brightness=4)
    assert current_level(s, at(23), manual=0, wake_until=100, t=50) == "normal"
    assert current_level(s, at(23), manual=0, wake_until=100, t=150) == "off"
    assert current_level(s, at(12), manual=2, wake_until=0, t=0) == "off"   # daytime manual off
    assert level_index(s, "dim") == 2 and level_index(s, "off") == 0


# ---- web page -------------------------------------------------------------------
def display_app(tmp_path, mode):
    AuthStore(tmp_path).set("admin", PASSWORD)
    cfg = WebConfig(db_path=tmp_path / "missing.db", state_dir=tmp_path, units="imperial",
                    session_hours=12, station_name="Test", display_mode=mode)
    return https_client(create_app(cfg, testing=True))


def form(c, **over):
    token = csrf_from(c.get("/display").get_data(as_text=True))
    data = {"csrf": token, "alert_units": "imperial", "units": "imperial", "brightness": "3",
            "dim_brightness": "1", "quiet_start": "22", "quiet_end": "7", "night_mode": "off",
            "dim_before": "60", "wake_seconds": "60", "page_seconds": "4",
            "gust_alert_mph": "40", "frost_alert_f": "32", "buzzer": "on"}
    data.update(over)
    return c.post("/display", data={k: v for k, v in data.items() if v is not None})


def test_display_page_needs_login_and_saves(tmp_path):
    c = display_app(tmp_path, "local")
    assert c.get("/display").status_code == 302
    login(c)
    assert b"Night schedule" in c.get("/display").data
    r = form(c, night_mode="dim", quiet_start="21", buzzer=None)
    assert r.status_code == 302
    s = SettingsStore(tmp_path).load()
    assert (s.night_mode, s.quiet_start, s.buzzer) == ("dim", "21:00", False)


def test_display_page_sets_minutes(tmp_path):
    c = display_app(tmp_path, "local")
    login(c)
    assert form(c, quiet_start="22:30", quiet_end="10:05").status_code == 302
    page = c.get("/display").get_data(as_text=True)
    assert 'name="quiet_start" type="time" value="22:30"' in page and 'value="10:05"' in page


def test_display_page_rejects_bad_input_and_forged_csrf(tmp_path):
    c = display_app(tmp_path, "local")
    login(c)
    assert form(c, quiet_start="99").status_code == 400
    assert not (tmp_path / "display_settings.json").exists()
    assert c.post("/display", data={"csrf": "forged", "night_mode": "dim"}).status_code == 400


def test_metric_alerts_are_converted_and_shown_back_in_metric(tmp_path):
    c = display_app(tmp_path, "local")
    login(c)
    form(c, units="metric", alert_units="metric", gust_alert_mph="20", frost_alert_f="0")
    s = SettingsStore(tmp_path).load()
    assert s.frost_alert_f == 32.0 and abs(s.gust_alert_mph - 44.7) < 0.1
    page = c.get("/display").get_data(as_text=True)
    assert 'value="0"' in page and 'value="20"' in page


def test_display_only_pi_has_just_the_settings_page(tmp_path):
    c = display_app(tmp_path, "only")
    login(c)
    r = c.get("/")
    assert r.status_code == 302 and r.headers["Location"].endswith("/display")
    for path in ("/customize", "/exports", "/api/latest", "/api/history"):
        assert c.get(path).status_code == 404
    page = c.get("/display").get_data(as_text=True)
    assert "Customize" not in page and "Night schedule" in page
    page = c.get("/settings/updates").get_data(as_text=True)
    assert "Upload and stage" in page and "to the Pico</span>" not in page
    (tmp_path / "display_status.json").write_text(json.dumps({
        "ts": 1,
        "pico_ota": {
            "installed_version": "1.0.0",
            "station_version": "2.0.0",
            "staged_version": "2.0.0",
            "last_seen": 100,
            "update_pending": True,
        },
    }), encoding="utf-8")
    page = c.get("/settings/updates").get_data(as_text=True)
    assert "<dd>1.0.0</dd>" in page and "Firmware 2.0.0 is waiting for the Pico." in page
    assert "Pico firmware" not in c.get("/display").get_data(as_text=True)      # moved, not repeated


def test_display_only_pi_uploads_bundle_to_station_and_requires_login_csrf(tmp_path, monkeypatch):
    from weatherstation import pico_ota

    c = display_app(tmp_path, "only")
    assert c.post("/display/pico-ota/upload").status_code == 302
    login(c)
    page = c.get("/display").get_data(as_text=True)
    assert c.post("/display/pico-ota/upload", data={"csrf": "forged"}).status_code == 400

    uploaded = {}

    def stage_on_station(config, raw):
        uploaded["host"] = config.host
        uploaded["raw"] = raw
        return "2.0.0"

    monkeypatch.setattr(pico_ota, "upload_to_station", stage_on_station)
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        archive.writestr("version.txt", "2.0.0")
        for name in ("main.py", "webui.py", "ota.py", "bme688.py", "bme280.py", "mqtt_lite.py"):
            archive.writestr(name, "firmware: " + name)

    response = c.post("/display/pico-ota/upload", data={
        "csrf": csrf_from(page),
        "firmware": (io.BytesIO(data.getvalue()), "lite-firmware.zip"),
    })
    assert response.status_code == 302
    assert uploaded["raw"] == data.getvalue()
    assert uploaded["host"] == ""
    assert "Firmware 2.0.0 staged" in c.get("/display").get_data(as_text=True)


def test_uploading_config_py_requires_confirmation_before_remote_staging(tmp_path, monkeypatch):
    from weatherstation import pico_ota

    c = display_app(tmp_path, "only")
    login(c)
    page = c.get("/settings/updates").get_data(as_text=True)
    staged = []
    monkeypatch.setattr(
        pico_ota,
        "upload_to_station",
        lambda config, raw, allow_config=False: staged.append((raw, allow_config)) or "2.0.0",
    )
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        archive.writestr("version.txt", "2.0.0")
        for name in ("main.py", "webui.py", "ota.py", "bme688.py", "bme280.py", "mqtt_lite.py"):
            archive.writestr(name, "firmware: " + name)
        archive.writestr("config.py", "MQTT_HOST = 'replacement'")

    response = c.post("/display/pico-ota/upload", data={
        "csrf": csrf_from(page),
        "firmware": (io.BytesIO(data.getvalue()), "lite-firmware.zip"),
    })
    assert response.status_code == 302 and staged == []
    page = c.get("/settings/updates").get_data(as_text=True)
    assert "Confirm config.py replacement" in page
    assert "Nothing has been staged yet." in page
    with c.session_transaction() as session:
        token = session["pico_ota_pending_upload"]
    response = c.post("/display/pico-ota/confirm", data={
        "csrf": csrf_from(page), "token": token, "confirm": "overwrite",
    })
    assert response.status_code == 302
    assert staged == [(data.getvalue(), True)]
    page = c.get("/settings/updates").get_data(as_text=True)
    assert "Firmware 2.0.0 staged, including config.py" in page
    assert "Confirm config.py replacement" not in page

    response = c.post("/display/pico-ota/upload", data={
        "csrf": csrf_from(page),
        "firmware": (io.BytesIO(data.getvalue()), "lite-firmware.zip"),
    })
    assert response.status_code == 302 and len(staged) == 1
    page = c.get("/settings/updates").get_data(as_text=True)
    with c.session_transaction() as session:
        token = session["pico_ota_pending_upload"]
    response = c.post("/display/pico-ota/confirm", data={
        "csrf": csrf_from(page), "token": token, "confirm": "cancel",
    })
    assert response.status_code == 302 and len(staged) == 1
    with c.session_transaction() as session:
        assert "pico_ota_pending_upload" not in session
        assert any("Upload cancelled" in message for _category, message in session["_flashes"])


def test_lite_display_can_stage_station_firmware(tmp_path, monkeypatch):
    root = tmp_path / "station"
    firmware_dir = root / "firmware" / "pico"
    firmware_dir.mkdir(parents=True)
    (root / "VERSION").write_text("1.3.0", encoding="utf-8")
    for name in ("main.py", "webui.py", "ota.py", "bme688.py", "bme280.py", "mqtt_lite.py"):
        (firmware_dir / name).write_text("firmware: " + name, encoding="utf-8")
    monkeypatch.setenv("SENSOR_SOURCE", "lite")
    monkeypatch.setenv("PICO_FIRMWARE_DIR", str(firmware_dir))

    c = display_app(tmp_path, "local")
    login(c)
    page = c.get("/settings/updates").get_data(as_text=True)
    assert "Pico firmware" in page and "Not reported yet" in page
    response = c.post("/display/pico-ota/local",
                      data={"csrf": csrf_from(page)})
    assert response.status_code == 302
    page = c.get("/settings/updates").get_data(as_text=True)
    assert "Firmware 1.3.0 staged" in page
    assert "is waiting for the Pico" in page and "is staged on the station" in page


def test_lite_display_upload_requires_login_csrf_and_valid_firmware_zip(tmp_path, monkeypatch):
    monkeypatch.setenv("SENSOR_SOURCE", "lite")
    c = display_app(tmp_path, "local")
    assert c.post("/display/pico-ota/upload").status_code == 302
    login(c)
    assert c.post("/display/pico-ota/upload", data={"csrf": "forged"}).status_code == 400

    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        archive.writestr("version.txt", "2.0.0")
        for name in ("main.py", "webui.py", "ota.py", "bme688.py", "bme280.py", "mqtt_lite.py"):
            archive.writestr(name, "firmware: " + name)
        archive.writestr("extra.bin", random.Random(0).randbytes(20 * 1024))
    page = c.get("/display").get_data(as_text=True)
    response = c.post("/display/pico-ota/upload", data={
        "csrf": csrf_from(page),
        "firmware": (io.BytesIO(data.getvalue()), "lite-firmware.zip"),
    })
    assert response.status_code == 302
    page = c.get("/display").get_data(as_text=True)
    assert "Firmware 2.0.0 staged" in page
    assert "2.0.0" in page


def test_station_without_a_display_has_no_display_page(client):
    login(client)
    assert client.get("/display").status_code == 404
    assert b">Display<" not in client.get("/").data
