"""Shared fixtures and helpers for the web tests."""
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
