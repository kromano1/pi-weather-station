import base64
import importlib
import sys
import types
from pathlib import Path
from urllib.parse import urlencode

import pytest

FIRMWARE = Path(__file__).resolve().parents[1] / "firmware" / "pico"


@pytest.fixture
def webui(monkeypatch):
    monkeypatch.syspath_prepend(str(FIRMWARE))
    monkeypatch.delitem(sys.modules, "webui", raising=False)
    return importlib.import_module("webui")


class FakeConnection:
    def __init__(self, request):
        self.request = request
        self.response = bytearray()

    def recv(self, size):
        chunk, self.request = self.request[:size], self.request[size:]
        return chunk

    def send(self, data):
        self.response.extend(data)
        return len(data)


def request(server, method, path, body=b""):
    auth = base64.b64encode(b"admin:password").decode()
    headers = (
        "%s %s HTTP/1.0\r\nAuthorization: Basic %s\r\nContent-Length: %d\r\n\r\n"
        % (method, path, auth, len(body))
    ).encode()
    if method == "POST":
        body = body or urlencode({"token": server.token}).encode()
    return FakeConnection(headers + body)


def test_upload_page_is_served(webui):
    server = webui.Server(types.SimpleNamespace(), "password", lambda: {})
    conn = request(server, "GET", "/upload")

    server.handle(conn)

    assert b"HTTP/1.0 200 OK" in conn.response
    assert b"<title>Upload" in conn.response or b"<h1>Upload</h1>" in conn.response
    assert b"action=/upload" in conn.response


def test_upload_post_saves_allowed_file_and_keeps_backup(webui, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    Path("webui.py").write_text("old firmware", encoding="utf-8")

    def safe_replace(source, target):
        Path(target + ".bak").write_bytes(Path(target).read_bytes())
        Path(target).write_bytes(Path(source).read_bytes())
        Path(source).unlink()

    monkeypatch.setitem(sys.modules, "ota", types.SimpleNamespace(safe_replace=safe_replace))
    server = webui.Server(types.SimpleNamespace(), "password", lambda: {})
    body = urlencode({
        "token": server.token,
        "filename": "webui.py",
        "content": "new firmware",
    }).encode()
    conn = request(server, "POST", "/upload", body)

    server.handle(conn)

    assert b"HTTP/1.0 200 OK" in conn.response
    assert Path("webui.py").read_text(encoding="utf-8") == "new firmware"
    assert Path("webui.py.bak").read_text(encoding="utf-8") == "old firmware"


def test_settings_page_shows_always_on_option(webui):
    config = types.SimpleNamespace(WEBUI_ALWAYS_ON=True)
    server = webui.Server(config, "password", lambda: {})
    conn = request(server, "GET", "/settings")

    server.handle(conn)

    assert b"Keep Web UI on while battery-powered" in conn.response
    assert b'name="WEBUI_ALWAYS_ON" value=1 checked' in conn.response


def test_always_on_setting_is_saved_by_settings_form(webui, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    Path("config.py").write_text("WIFI_SSID = 'network'\nMQTT_HOST = 'station'\n", encoding="utf-8")
    config = types.SimpleNamespace(WIFI_SSID="network", MQTT_HOST="station")
    form = {"WIFI_SSID": "network", "MQTT_HOST": "station", "WEBUI_ALWAYS_ON": "1"}
    for key, kind, _, default, _ in webui.fields():
        if kind == "choice":
            value = getattr(config, key, default)
            form[key] = str(next(i for i, (choice, _) in enumerate(webui.CHOICES[key]) if choice == value))
        elif kind == "bool" and default:
            form[key] = "1"
        elif kind not in ("bool", "secret", "auto"):
            form.setdefault(key, str(getattr(config, key, default)))

    server = webui.Server(config, "password", lambda: {})
    body = urlencode({"token": server.token, **form}).encode()
    conn = request(server, "POST", "/settings", body)

    server.handle(conn)

    assert b"Saved " in conn.response
    assert config.WEBUI_ALWAYS_ON is True
    assert "WEBUI_ALWAYS_ON = True" in Path("config.py").read_text(encoding="utf-8")
