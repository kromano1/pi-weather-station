import json
import os
import stat

import pytest

from weatherstation import db
from weatherstation.auth import AuthStore, LoginLimiter, load_or_create_secret
from weatherstation.config import ConfigError, MqttConfig, StationConfig
from weatherstation.display import fmt_num, in_quiet_hours, pages, sanitize, temp_colour
from weatherstation.publisher import build_record
from weatherstation.sensors import sea_level_hpa, volts_to_ms


def test_wind_conversion():
    assert volts_to_ms(0.4, 0.4, 2.0, 32.4) == 0
    assert volts_to_ms(0.1, 0.4, 2.0, 32.4) == 0
    assert volts_to_ms(2.0, 0.4, 2.0, 32.4) == pytest.approx(32.4)
    assert volts_to_ms(1.2, 0.4, 2.0, 32.4) == pytest.approx(16.2)
    assert volts_to_ms(float("nan"), 0.4, 2.0, 32.4) == 0


def test_sea_level_pressure():
    assert sea_level_hpa(1013.25, 15, 0) == pytest.approx(1013.25)
    assert sea_level_hpa(1001.3, 15, 100) == pytest.approx(1013.25, abs=0.3)


def test_build_record_handles_missing_and_nan():
    rec = build_record({"temp_c": float("nan"), "humidity": 50.0, "pressure_hpa": 1000.0},
                       [1.0, 3.0], 0)
    assert rec["temp_c"] is None and rec["pressure_sl_hpa"] is None
    assert rec["wind_ms"] == 2.0 and rec["gust_ms"] == 3.0
    assert build_record({}, [], 0)["wind_ms"] is None


def test_db_history_and_prune(tmp_path):
    conn = db.connect(tmp_path / "w.db")
    db.insert(conn, 1000, {"temp_c": 5})
    db.insert(conn, 2_000_000_000, {"temp_c": 6})
    assert db.prune(conn, 1) == 1
    with pytest.raises(ValueError):
        db.history(conn, "1; DROP TABLE readings")
    with pytest.raises(ValueError):
        db.value_at_or_before(conn, 0, "ts; --")


def test_auth_file_is_private_and_verifies(tmp_path):
    store = AuthStore(tmp_path)
    with pytest.raises(ValueError):
        store.set("admin", "short")
    with pytest.raises(ValueError):
        store.set("bad name!", "long enough password")
    store.set("admin", "long enough password")
    mode = stat.S_IMODE(os.stat(tmp_path / "auth.json").st_mode)
    assert mode == 0o600
    assert "long enough" not in (tmp_path / "auth.json").read_text()
    assert store.verify("admin", "long enough password")
    assert not store.verify("admin", "wrong password!!")
    assert not store.verify("Admin", "long enough password")
    key = load_or_create_secret(tmp_path)
    assert len(key) == 32 and load_or_create_secret(tmp_path) == key
    assert stat.S_IMODE(os.stat(tmp_path / "secret_key").st_mode) == 0o600


def test_limiter():
    lim = LoginLimiter(max_failures=3, window=60, lockout=60)
    for _ in range(3):
        lim.fail("1.2.3.4")
    assert lim.locked("1.2.3.4") and not lim.locked("5.6.7.8")


def test_config_validation(monkeypatch):
    monkeypatch.setenv("MQTT_TOPIC", "weather/#")
    with pytest.raises(ConfigError):
        MqttConfig.from_env()
    monkeypatch.setenv("MQTT_TOPIC", "weather/outdoor")
    monkeypatch.setenv("PUBLISH_INTERVAL", "5")
    with pytest.raises(ConfigError):
        StationConfig.from_env()
    monkeypatch.setenv("PUBLISH_INTERVAL", "60")
    monkeypatch.setenv("BME688_ADDRESS", "0x76")
    assert StationConfig.from_env().bme_address == 0x76


def test_mqtt_password_comes_from_credentials(tmp_path, monkeypatch):
    (tmp_path / "mqtt_password").write_text("s3cret\n")
    monkeypatch.setenv("CREDENTIALS_DIRECTORY", str(tmp_path))
    monkeypatch.setenv("MQTT_HOST", "broker")
    monkeypatch.delenv("MQTT_TOPIC", raising=False)
    cfg = MqttConfig.from_env()
    assert cfg.password == "s3cret" and cfg.tls and cfg.port == 8883


def test_display_sanitize():
    good = json.dumps({"temp_c": 4.2, "humidity": 70, "wind_ms": 3, "gust_ms": 8,
                       "pressure_sl_hpa": 1015}).encode()
    assert sanitize(good)["temp_c"] == 4.2
    assert sanitize(b"not json") is None
    assert sanitize(b"[1,2]") is None
    assert sanitize(json.dumps({"temp_c": 1e9}).encode()) is None
    assert sanitize(json.dumps({"temp_c": 5, "humidity": "<script>"}).encode())["humidity"] is None
    assert sanitize(json.dumps({"temp_c": True}).encode()) is None
    assert sanitize(b"x" * 5000) is None


def test_display_pages_fit_four_cells():
    d = sanitize(json.dumps({"temp_c": -18, "humidity": 100, "wind_ms": 44.7,
                             "gust_ms": 60, "pressure_sl_hpa": 1013.2}).encode())
    for fahrenheit in (True, False):
        for label, text, numeric in pages(d, fahrenheit, 21.0):
            cells = len(text.replace(".", "")) if numeric else len(text)
            assert len(label) <= 4 and cells <= 4, (label, text)
    assert fmt_num(None) == "----"


def test_quiet_hours_and_colour():
    assert in_quiet_hours(23, 22, 7) and in_quiet_hours(3, 22, 7) and not in_quiet_hours(12, 22, 7)
    assert not in_quiet_hours(5, 7, 7)
    assert temp_colour(0) == (0, 0, 255) and temp_colour(100) == (255, 0, 0)
