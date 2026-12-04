"""Tests for dashboard customisation and exports."""
import hashlib
import hmac
import json
import sqlite3
import time
from datetime import date, datetime, timedelta

import pytest
from werkzeug.datastructures import MultiDict

from weatherstation import db, ui_prefs
from weatherstation.config import ConfigError, WebConfig
from weatherstation.exports import common, homeassistant, nas, targets, uploader
from weatherstation.web import create_app

from conftest import csrf_from, https_client, login


# ---- settings ---------------------------------------------------------------
def test_prefs_clean_rejects_bad_values():
    raw = {"theme": "<script>", "accent": "rose", "refresh": 7, "title": "  My\nstation\x00 ",
           "card_order": ["air", "air", "bogus", "now"], "card_hidden": ["health", "nope"],
           "frost_alert_c": float("nan"), "gust_alert_ms": 999, "chart_fill": "yes", "extra": 1}
    out = ui_prefs.clean(raw)
    assert out["theme"] == "auto" and out["accent"] == "rose" and out["refresh"] == 60
    assert out["title"] == "My station"
    assert out["card_order"][:2] == ["air", "now"] and set(out["card_order"]) == set(ui_prefs.CARDS)
    assert out["card_hidden"] == ["health"]
    assert out["frost_alert_c"] == 0.0  # NaN ignored -> default
    assert out["gust_alert_ms"] == 80.0  # clamped
    assert out["chart_fill"] is True and "extra" not in out


def test_prefs_from_form_converts_units():
    form = MultiDict([("theme", "dark"), ("accent", "violet"), ("alert_units", "imperial"),
                      ("frost_alert_c", "32"), ("heat_alert_c", ""), ("gust_alert_ms", "22.37"),
                      ("card_order", "wind,now"), ("card_show", "now"), ("chart_show", "temp")])
    out, errors = ui_prefs.from_form(form, "imperial")
    assert not errors
    assert out["theme"] == "dark" and out["frost_alert_c"] == 0.0 and out["heat_alert_c"] is None
    assert abs(out["gust_alert_ms"] - 10.0) < 0.01
    assert out["card_order"][:2] == ["wind", "now"]
    assert "wind" in out["card_hidden"] and "now" not in out["card_hidden"]
    assert out["chart_hidden"] == [k for k in ui_prefs.CHARTS if k != "temp"]
    _, errors = ui_prefs.from_form(MultiDict([("frost_alert_c", "cold")]), "metric")
    assert errors


def test_customize_requires_csrf_and_saves(client):
    login(client)
    page = client.get("/customize").get_data(as_text=True)
    assert client.post("/customize", data={"theme": "dark"}).status_code == 400
    r = client.post("/customize", data={
        "csrf": csrf_from(page), "theme": "dark", "accent": "sunset", "background": "gradient",
        "title": "Back <yard>", "card_order": "pressure,now", "card_show": ["pressure", "now"],
        "chart_show": ["wind"], "chart_order": "wind,temp", "alert_units": "metric", "frost_alert_c": "-2"})
    assert r.status_code == 302
    html = client.get("/").get_data(as_text=True)
    assert 'data-theme="dark"' in html and 'data-accent="sunset"' in html
    assert "Back &lt;yard&gt;" in html and "<yard>" not in html
    assert html.index('data-card="pressure"') < html.index('data-card="now"')
    assert 'data-card="wind"' not in html and 'data-chart="wind"' in html and 'data-chart="temp"' not in html
    assert 'data-frost="-2.0"' in html
    # reset
    token = csrf_from(client.get("/customize").get_data(as_text=True))
    client.post("/customize/reset", data={"csrf": token})
    assert 'data-theme="auto"' in client.get("/").get_data(as_text=True)


def test_saved_prefs_file_is_private(app, client, tmp_path):
    login(client)
    token = csrf_from(client.get("/customize").get_data(as_text=True))
    client.post("/customize", data={"csrf": token, "theme": "light"})
    f = tmp_path / "ui.json"
    assert f.exists() and (f.stat().st_mode & 0o777) == 0o600


def test_exports_page_and_downloads(client, tmp_path):
    (tmp_path / "exports-status.json").write_text(json.dumps({"targets": {
        "wu": {"label": "Weather Underground", "sent": 3, "failed": 1, "last_ok": int(time.time()),
               "last_error": "HTTP 401: <b>bad key</b>"}}, "config_errors": {"windy": "Windy: WINDY_STATION_ID is not set"}}))
    login(client)
    html = client.get("/exports").get_data(as_text=True)
    assert "Failing" in html and "&lt;b&gt;bad key" in html and "WINDY_STATION_ID is not set" in html
    r = client.get("/api/export.json?range=24h")
    data = json.loads(r.get_data())
    assert r.status_code == 200 and len(data["readings"]) > 1000 and "temp_c" in data["readings"][0]
    r = client.get("/api/backup.db")
    assert r.status_code == 200 and r.data[:16] == b"SQLite format 3\x00"
    assert client.get("/api/export.json?range=bad").status_code == 400


def test_downloads_need_login(client):
    for url in ("/api/export.json", "/api/backup.db", "/exports", "/customize"):
        assert client.get(url).status_code in (302, 401)


def test_metrics_endpoint(tmp_path, monkeypatch):
    conn = db.connect(tmp_path / "weather.db")
    db.insert(conn, int(time.time()), {"temp_c": 5.5, "humidity": 70, "pressure_hpa": 1000,
                                       "pressure_sl_hpa": 1013, "gas_ohms": 1, "wind_ms": 2,
                                       "gust_ms": 3, "cpu_temp_c": 40, "throttled": 0})
    conn.close()
    cfg = WebConfig(db_path=tmp_path / "weather.db", state_dir=tmp_path, units="metric",
                    session_hours=1, station_name="x")
    assert https_client(create_app(cfg, testing=True)).get("/metrics").status_code == 404
    creds = tmp_path / "creds"
    creds.mkdir()
    (creds / "metrics_token").write_text("s3cret-token-0123456789")
    monkeypatch.setenv("CREDENTIALS_DIRECTORY", str(creds))
    monkeypatch.setenv("METRICS_ENABLED", "1")
    c = https_client(create_app(cfg, testing=True))
    assert c.get("/metrics").status_code == 401
    assert c.get("/metrics", headers={"Authorization": "Bearer wrong"}).status_code == 401
    r = c.get("/metrics", headers={"Authorization": "Bearer s3cret-token-0123456789"})
    assert r.status_code == 200 and "weather_temperature_celsius 5.5" in r.get_data(as_text=True)


# ---- export targets ----------------------------------------------------------
REC = {"temp_c": 0.0, "humidity": 100.0, "pressure_hpa": 1000.0, "pressure_sl_hpa": 1013.25,
       "gas_ohms": 50000.0, "wind_ms": 4.4704, "gust_ms": 8.9408, "cpu_temp_c": 45.0, "throttled": 0}
TS = int(datetime(2026, 12, 3, 14, 5, 0).timestamp())


def test_wu_params():
    p = targets.wu_params(REC, TS)
    assert p["tempf"] == "32.0" and p["humidity"] == "100" and p["baromin"] == "29.921"
    assert p["windspeedmph"] == "10.0" and p["windgustmph"] == "20.0" and p["dewptf"] == "32.0"
    assert targets.wu_params({"temp_c": None, "humidity": None}, TS).keys() == {"dateutc", "softwaretype"}


def test_cwop_packet():
    assert targets.aprs_position(39.7392, -104.9903) == "3944.35N/10459.42W"
    pkt = targets.cwop_packet("FW1234", 39.7392, -104.9903, REC, 1764770700)
    assert pkt.startswith("FW1234>APWXPI,TCPIP*:@") and "z3944.35N/10459.42W_.../010g020t032h00b10132" in pkt
    cold = dict(REC, temp_c=-20, humidity=None, pressure_sl_hpa=None, wind_ms=None)
    assert "_.../...g020t-04h..b....." in targets.cwop_packet("FW1234", 1, 1, cold, 0)


def test_influx_line_escapes_tags():
    line = targets.influx_line("weather", "Back yard,1", REC, 100)
    assert line.startswith("weather,station=Back\\ yard\\,1 temp_c=0.000,") and "throttled=0i" in line
    assert line.endswith(" 100")
    assert targets.influx_line("w", "s", {}, 1) is None


def test_webhook_signature(monkeypatch):
    monkeypatch.setenv("WEBHOOK_URL", "https://example.invalid/hook")
    hook = targets.Webhook({"WEBHOOK_SECRET": "k"})
    body = hook.payload(REC, TS)
    sig = hook.signature(body, "123")
    assert sig == "sha256=" + hmac.new(b"k", b"123." + body, hashlib.sha256).hexdigest()


def test_target_validation(monkeypatch):
    monkeypatch.setenv("WU_STATION_ID", "KMAWAKEF1; rm")
    with pytest.raises(ConfigError):
        targets.WeatherUnderground({"WU_KEY": "x"})
    monkeypatch.setenv("WU_STATION_ID", "KMAWAKEF1")
    with pytest.raises(ConfigError):
        targets.WeatherUnderground({})
    monkeypatch.setenv("INFLUX_URL", "ftp://x")
    with pytest.raises(ConfigError):
        targets.InfluxDB({"INFLUX_TOKEN": "t"})
    monkeypatch.setenv("WOW_SITE_ID", "abc")
    monkeypatch.setenv("WOW_URL", "http://insecure.example/send")
    with pytest.raises(ConfigError):  # keys only over https
        targets.WowBe({"WOW_KEY": "k"})


def test_build_targets_reports_errors(monkeypatch):
    monkeypatch.setenv("WU_ENABLED", "1")
    monkeypatch.delenv("WU_STATION_ID", raising=False)
    monkeypatch.setenv("KUMA_ENABLED", "1")
    ts, errors = uploader.build_targets({"KUMA_PUSH_URL": "http://kuma.lan:3001/api/push/abc?status=up&msg=OK"})
    assert [t.name for t in ts] == ["kuma"] and "wu" in errors
    assert ts[0].url == "http://kuma.lan:3001/api/push/abc"


def test_parse_secrets():
    s = common.parse_secrets("# c\nWU_KEY = abc=def \nbad key=1\nINFLUX_TOKEN=x y\n\n")
    assert s == {"WU_KEY": "abc=def", "INFLUX_TOKEN": "x y"}


def test_http_refuses_odd_schemes():
    with pytest.raises(OSError):
        common.http_request("GET", "file:///etc/passwd")


def test_ha_discovery():
    msgs = homeassistant.discovery_messages("weather/outdoor", "homeassistant", "Weather-Pi", "Back yard")
    topics = [t for t, _ in msgs]
    assert "homeassistant/sensor/weather_pi/temp_c/config" in topics
    cfg = json.loads(msgs[0][1])
    assert cfg["state_topic"] == "weather/outdoor" and cfg["value_template"] == "{{ value_json.temp_c }}"
    with pytest.raises(ValueError):
        homeassistant.discovery_messages("w", "home/#", "h", "n")


# ---- NAS ---------------------------------------------------------------------
def make_db(path, days=3):
    conn = db.connect(path)
    start = datetime.combine(date.today() - timedelta(days=days), datetime.min.time()).timestamp()
    for i in range(days * 24 + 5):
        db.insert(conn, int(start + i * 3600), dict(REC, temp_c=float(i)))
    conn.close()


def test_nas_export_catches_up_and_prunes(tmp_path):
    make_db(tmp_path / "w.db", days=3)
    share = tmp_path / "share"
    share.mkdir()
    state = {}
    s = nas.run(tmp_path / "w.db", share, "pi", state, keep_backups=2)
    assert s["csv_days"] == 3 and s["backup"]
    files = sorted(p.name for p in (share / "pi" / "csv").rglob("*.csv"))
    assert len(files) == 3 and files[-1] == f"weather-{date.today() - timedelta(days=1):%Y-%m-%d}.csv"
    text = (share / "pi" / "csv" / f"{date.today():%Y}").glob("*.csv")
    assert all(f.read_text().startswith("ts,iso_time,temp_c") for f in text)
    # Second run the same day: nothing new.
    assert nas.run(tmp_path / "w.db", share, "pi", state, keep_backups=2) == {"csv_days": 0, "backup": None}
    # Simulate later days: backups pruned to 2.
    for d in (1, 2, 3):
        nas.run(tmp_path / "w.db", share, "pi", state, keep_backups=2, today=date.today() + timedelta(days=d))
    assert len(list((share / "pi" / "backups").glob("*.db"))) == 2
    backup = sorted((share / "pi" / "backups").glob("*.db"))[-1]
    assert sqlite3.connect(backup).execute("SELECT COUNT(*) FROM readings").fetchone()[0] == 3 * 24 + 5
    assert json.loads((share / "pi" / "latest.json").read_text())["temp_c"] == 3 * 24 + 4


def test_nas_refuses_unmounted_target(tmp_path, monkeypatch):
    monkeypatch.setenv("NAS_REQUIRE_MOUNT", "1")
    with pytest.raises(nas.NasError):
        nas.check_target(tmp_path)  # a plain directory, not a mount
    with pytest.raises(nas.NasError):
        nas.check_target(tmp_path / "missing")
