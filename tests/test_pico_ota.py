"""Station-side staging and delivery of Pico firmware updates."""
import hashlib
import importlib.util
import io
import json
import sys
import types
from pathlib import Path
from types import SimpleNamespace
import urllib.error
import urllib.request
import zipfile

import pytest

from weatherstation.pico_ota import (CONFIG_FILE, FILES, PicoOTAConfigConfirmation, PicoOTAError,
                                     PicoOTAStore, record_device_version, sanitize_status, start_server)
from weatherstation.config import MqttConfig


def firmware_zip(version="1.3.0"):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        archive.writestr("version.txt", version)
        for name in FILES:
            archive.writestr(name, "firmware: " + name)
    return data.getvalue()


def test_upload_stages_firmware_and_http_serves_manifest_and_files(tmp_path):
    store = PicoOTAStore(tmp_path / "missing", tmp_path)
    assert store.stage_upload(firmware_zip()) == "1.3.0"
    manifest = store.manifest()
    assert manifest["version"] == "1.3.0"
    assert manifest["files"]["main.py"] == hashlib.sha256(b"firmware: main.py").hexdigest()

    server = start_server(store, host="127.0.0.1", port=0)
    try:
        root = "http://127.0.0.1:%d/pico-ota/" % server.server_address[1]
        with urllib.request.urlopen(root + "manifest.json") as response:
            assert json.load(response) == manifest
        with urllib.request.urlopen(root + "main.py") as response:
            assert response.read() == b"firmware: main.py"
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(root + "config.py")
        assert error.value.code == 404
    finally:
        server.shutdown()
        server.server_close()


def test_upload_rejects_invalid_and_unsafe_bundles(tmp_path):
    store = PicoOTAStore(tmp_path / "missing", tmp_path)
    with pytest.raises(PicoOTAError, match="valid firmware ZIP"):
        store.stage_upload(b"not a zip")

    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        archive.writestr("version.txt", "1.3.0")
        archive.writestr("../main.py", "unsafe")
    with pytest.raises(PicoOTAError, match="unsafe file path"):
        store.stage_upload(data.getvalue())

    with pytest.raises(PicoOTAError, match="Choose a firmware ZIP"):
        store.stage_upload(b"")


def test_uploaded_config_file_requires_confirmation_before_staging(tmp_path):
    store = PicoOTAStore(tmp_path / "missing", tmp_path)
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        archive.writestr("version.txt", "1.3.0")
        for name in FILES:
            archive.writestr(name, "firmware: " + name)
        archive.writestr("config.py", "MQTT_PASSWORD = 'must stay local'")

    with pytest.raises(PicoOTAConfigConfirmation, match="Nothing was staged"):
        store.stage_upload(data.getvalue())
    assert store.manifest() is None

    store.stage_upload(data.getvalue(), allow_config=True)
    manifest = store.manifest()
    assert CONFIG_FILE in manifest["files"]
    assert manifest["overwrite_config"] is True
    assert store.read_file(CONFIG_FILE) == b"MQTT_PASSWORD = 'must stay local'"


@pytest.mark.parametrize("confirm_config", [False, True])
def test_pico_ota_only_replaces_config_when_manifest_confirms_it(tmp_path, monkeypatch, confirm_config):
    machine = types.ModuleType("machine")
    machine.reset = lambda: None
    monkeypatch.setitem(sys.modules, "machine", machine)
    firmware_ota = Path(__file__).resolve().parents[1] / "firmware" / "pico" / "ota.py"
    spec = importlib.util.spec_from_file_location("pico_ota_client", firmware_ota)
    ota = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ota)
    monkeypatch.chdir(tmp_path)
    Path("version.txt").write_text("1.0.0", encoding="utf-8")
    Path("main.py").write_bytes(b"old main")
    Path("config.py").write_bytes(b"old settings")

    files = {"main.py": b"new main", "config.py": b"new settings"}
    manifest = {
        "version": "2.0.0",
        "files": {name: hashlib.sha256(data).hexdigest() for name, data in files.items()},
    }
    if confirm_config:
        manifest["overwrite_config"] = True

    def fake_http_get(_host, _port, path, dest_file=None, **_kwargs):
        if path.endswith("/manifest.json"):
            return json.dumps(manifest).encode()
        Path(dest_file).write_bytes(files[path.rsplit("/", 1)[-1]])

    monkeypatch.setattr(ota, "_http_get", fake_http_get)
    ota.check("station")

    assert Path("main.py").read_bytes() == b"new main"
    assert Path("config.py").read_bytes() == (b"new settings" if confirm_config else b"old settings")


def test_local_staging_and_device_version_status(tmp_path):
    station_root = tmp_path / "station"
    firmware_dir = station_root / "firmware" / "pico"
    firmware_dir.mkdir(parents=True)
    (station_root / "VERSION").write_text("1.3.0", encoding="utf-8")
    for name in FILES:
        (firmware_dir / name).write_text("firmware: " + name, encoding="utf-8")

    store = PicoOTAStore(firmware_dir, tmp_path)
    assert store.stage_local() == "1.3.0"
    assert store.status()["update_pending"]
    assert record_device_version(tmp_path, b'{"firmware_version":"1.3.0"}') == "1.3.0"
    status = store.status()
    assert status["installed_version"] == "1.3.0"
    assert status["last_seen"] > 0
    assert not status["update_pending"]


def test_local_staging_reports_missing_files(tmp_path):
    firmware_dir = tmp_path / "station" / "firmware" / "pico"
    firmware_dir.mkdir(parents=True)
    (firmware_dir.parent.parent / "VERSION").write_text("1.3.0", encoding="utf-8")
    store = PicoOTAStore(firmware_dir, tmp_path)
    with pytest.raises(PicoOTAError, match="Couldn't read station firmware file"):
        store.stage_local()


def test_sanitize_pico_status_accepts_only_expected_value_shapes():
    status = sanitize_status(
        b'{"installed_version":"1.0.0","station_version":"2.0.0",'
        b'"staged_version":"2.1.0","last_seen":1234,"update_pending":true,"secret":"hidden","rssi":-61}')
    assert status == {
        "installed_version": "1.0.0",
        "station_version": "2.0.0",
        "staged_version": "2.1.0",
        "last_seen": 1234,
        "update_pending": True,
        "rssi": -61,
    }
    assert sanitize_status(b'{"rssi": 5}')["rssi"] is None and sanitize_status(b'{"rssi": true}')["rssi"] is None
    assert sanitize_status(b"not-json") is None


@pytest.mark.parametrize("allow_config,upload_path", [(False, "upload/"), (True, "upload-config/")])
def test_upload_to_station_waits_for_staging_confirmation(monkeypatch, allow_config, upload_path):
    from weatherstation import mqttutil, pico_ota

    class ReasonCode:
        is_failure = False

    class PublishInfo:
        rc = 0

        def wait_for_publish(self, timeout):
            assert timeout > 0

        def is_published(self):
            return True

    class Client:
        def connect(self, host, port, keepalive):
            assert (host, port, keepalive) == ("station.local", 1883, 30)

        def loop_start(self):
            self.on_connect(self, None, None, ReasonCode(), None)

        def subscribe(self, topic, qos):
            self.ack_topic = topic
            self.on_subscribe(self, None, 1, [ReasonCode()], None)
            return 0, 1

        def publish(self, topic, raw, qos, retain):
            assert topic.startswith("weather/outdoor/pico-ota/" + upload_path)
            assert raw == b"firmware zip"
            assert (qos, retain) == (1, False)
            self.on_message(self, None, SimpleNamespace(
                topic=self.ack_topic,
                payload=b'{"ok":true,"version":"2.0.0"}'))
            return PublishInfo()

        def disconnect(self):
            pass

        def loop_stop(self):
            pass

    client = Client()
    monkeypatch.setattr(mqttutil, "make_client", lambda _cfg, _role: client)
    config = MqttConfig(True, "station.local", 1883, False, "", "display", "secret",
                        "weather/outdoor")
    assert pico_ota.upload_to_station(config, b"firmware zip", allow_config=allow_config) == "2.0.0"


def test_upload_to_station_reports_station_rejection(monkeypatch):
    from weatherstation import mqttutil, pico_ota

    class ReasonCode:
        is_failure = False

    class PublishInfo:
        rc = 0

        def wait_for_publish(self, timeout):
            pass

        def is_published(self):
            return True

    class Client:
        def connect(self, *_args, **_kwargs):
            pass

        def loop_start(self):
            self.on_connect(self, None, None, ReasonCode(), None)

        def subscribe(self, topic, qos):
            self.ack_topic = topic
            self.on_subscribe(self, None, 1, [ReasonCode()], None)
            return 0, 1

        def publish(self, *_args, **_kwargs):
            self.on_message(self, None, SimpleNamespace(
                topic=self.ack_topic,
                payload=b'{"ok":false,"error":"Not a Lite station"}'))
            return PublishInfo()

        def disconnect(self):
            pass

        def loop_stop(self):
            pass

    monkeypatch.setattr(mqttutil, "make_client", lambda _cfg, _role: Client())
    config = MqttConfig(True, "station.local", 1883, False, "", "display", "secret",
                        "weather/outdoor")
    with pytest.raises(PicoOTAError, match="Not a Lite station"):
        pico_ota.upload_to_station(config, b"firmware zip")
