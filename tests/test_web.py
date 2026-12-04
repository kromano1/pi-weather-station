import re
import time

import pytest

from weatherstation import db
from weatherstation.auth import AuthStore
from weatherstation.config import WebConfig
from weatherstation.web import create_app

PASSWORD = "correct horse battery"


@pytest.fixture
def app(tmp_path):
    conn = db.connect(tmp_path / "weather.db")
    now = int(time.time())
    for i in range(0, 48 * 60, 1):  # 48 h of 1-minute readings
        ts = now - i * 60
        db.insert(conn, ts, {"temp_c": 10 + (i % 60) / 10, "humidity": 60, "pressure_hpa": 1010,
                             "pressure_sl_hpa": 1013 + i / 1000, "gas_ohms": 50000, "wind_ms": 3,
                             "gust_ms": 7, "cpu_temp_c": 45, "throttled": 0})
    conn.close()
    AuthStore(tmp_path).set("admin", PASSWORD)
    cfg = WebConfig(db_path=tmp_path / "weather.db", state_dir=tmp_path, units="imperial",
                    session_hours=12, station_name="Test <station>")
    return create_app(cfg, testing=True)


def https_client(app):
    c = app.test_client()
    c.environ_base["wsgi.url_scheme"] = "https"  # Secure cookies need HTTPS
    return c


@pytest.fixture
def client(app):
    return https_client(app)


def csrf_from(html: str) -> str:
    return re.search(r'name="csrf" value="([^"]+)"', html).group(1)


def login(client, user="admin", pw=PASSWORD):
    token = csrf_from(client.get("/login").get_data(as_text=True))
    return client.post("/login", data={"csrf": token, "username": user, "password": pw})


def test_requires_login(client):
    assert client.get("/").status_code == 302
    assert client.get("/api/latest").status_code == 401
    assert client.get("/api/export.csv").status_code == 401


def test_login_flow_and_api(client):
    r = login(client)
    assert r.status_code == 302 and r.headers["Location"].endswith("/")
    r = client.get("/api/latest")
    assert r.status_code == 200
    body = r.get_json()
    assert body["latest"]["temp_c"] is not None
    assert body["pressure_trend_3h"] is not None
    h = client.get("/api/history?range=24h").get_json()
    assert len(h["t"]) > 200 and h["bucket_seconds"] == 300
    assert client.get("/api/history?range=bogus").status_code == 400
    csv = client.get("/api/export.csv?range=6h")
    assert csv.status_code == 200 and csv.data.startswith(b"ts,iso_time,temp_c")


def test_wrong_password(client):
    assert login(client, pw="wrong password here").status_code == 401
    assert login(client, user="nobody").status_code == 401


def test_csrf_required(client):
    client.get("/login")
    r = client.post("/login", data={"username": "admin", "password": PASSWORD})
    assert r.status_code == 400
    r = client.post("/login", data={"csrf": "forged", "username": "admin", "password": PASSWORD})
    assert r.status_code == 400


def test_lockout_after_failures(client):
    for _ in range(5):
        login(client, pw="wrong password here")
    assert login(client).status_code == 429  # even the right password is refused


def test_cookie_and_security_headers(client):
    r = login(client)
    cookie = r.headers.get("Set-Cookie")
    assert cookie.startswith("__Host-weather=")
    for flag in ("Secure", "HttpOnly", "SameSite=Strict", "Path=/"):
        assert flag in cookie
    r = client.get("/")
    csp = r.headers["Content-Security-Policy"]
    assert "script-src 'self'" in csp and "unsafe-inline" not in csp
    assert r.headers["X-Frame-Options"] == "DENY"
    assert r.headers["Cache-Control"] == "no-store"


def test_output_is_escaped(client):
    login(client)
    html = client.get("/").get_data(as_text=True)
    assert "Test &lt;station&gt;" in html and "Test <station>" not in html


def test_password_change_signs_out_other_sessions(app):
    a = https_client(app)
    b = https_client(app)
    login(a)
    login(b)
    token = csrf_from(a.get("/account").get_data(as_text=True))
    r = a.post("/account/password", data={"csrf": token, "current": PASSWORD,
                                          "new": "another long passphrase", "confirm": "another long passphrase"})
    assert r.status_code == 302
    assert a.get("/api/latest").status_code == 200   # this session continues
    assert b.get("/api/latest").status_code == 401   # the other one is signed out


def test_logout_requires_post_with_csrf(client):
    login(client)
    assert client.get("/logout").status_code == 405
    assert client.post("/logout", data={}).status_code == 400
    token = csrf_from(client.get("/").get_data(as_text=True))
    client.post("/logout", data={"csrf": token})
    assert client.get("/api/latest").status_code == 401


def test_oversized_request_rejected(client):
    client.get("/login")
    r = client.post("/login", data={"csrf": "x", "username": "a" * 20000, "password": "b"})
    assert r.status_code == 413
