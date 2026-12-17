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
    assert b"Upload Firmware" in conn.response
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
