"""Stage Lite-node firmware and serve it to the Pico on its next check-in."""
from __future__ import annotations

import fcntl
import functools
import hashlib
import http.server
import json
import logging
import os
import re
import secrets
import threading
import time
import zipfile
import zlib
from io import BytesIO
from pathlib import Path, PurePosixPath

log = logging.getLogger("weather-pico-ota")

FILES = ("main.py", "webui.py", "ota.py", "bme688.py", "bme280.py", "mqtt_lite.py")
# Sent when present: the Pico installs boot.py (its update safety net) only if it has none.
OPTIONAL_FILES = ("boot.py",)
CONFIG_FILE = "config.py"
MAX_BUNDLE_BYTES = 2 * 1024 * 1024
MAX_FILE_BYTES = 512 * 1024
_VERSION_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9.+_-]{0,63}\Z")
_DIGEST_RE = re.compile(r"[0-9a-f]{64}\Z")
_BASE_PATH = "/pico-ota"


class PicoOTAError(ValueError):
    """A firmware bundle is invalid or can't be staged."""


class PicoOTAConfigConfirmation(PicoOTAError):
    """The uploaded ZIP includes config.py and requires explicit user approval."""


def _read_archive_file(archive, info, name: str) -> bytes:
    try:
        return archive.read(info)
    except (OSError, RuntimeError, NotImplementedError, zipfile.BadZipFile, zlib.error) as e:
        raise PicoOTAError("The ZIP's %s couldn't be read." % name) from e


def bundle_contains_config(raw: bytes) -> bool:
    if not raw or len(raw) > MAX_BUNDLE_BYTES:
        raise PicoOTAError("Choose a firmware ZIP no larger than 2 MB.")
    try:
        archive = zipfile.ZipFile(BytesIO(raw))
    except (OSError, zipfile.BadZipFile) as e:
        raise PicoOTAError("The uploaded file isn't a valid firmware ZIP.") from e
    with archive:
        for info in archive.infolist():
            if info.is_dir():
                continue
            parts = PurePosixPath(info.filename).parts
            if not parts or any(part in ("", ".", "..") for part in parts) or info.filename.startswith("/"):
                raise PicoOTAError("The ZIP contains an unsafe file path.")
            if parts[-1] == CONFIG_FILE:
                if len(parts) > 2:
                    raise PicoOTAError("Firmware files must be at the ZIP root or one folder below it.")
                if info.file_size > MAX_FILE_BYTES:
                    raise PicoOTAError("config.py is too large to stage.")
                return True
    return False


def upload_to_station(cfg, raw: bytes, timeout: float = 25.0, allow_config: bool = False) -> str:
    """Send a firmware bundle over the display's authenticated MQTT connection and
    wait until the station confirms it has staged the bundle."""
    if not cfg.enabled:
        raise PicoOTAError("Set up the station connection before uploading firmware.")
    if not raw or len(raw) > MAX_BUNDLE_BYTES:
        raise PicoOTAError("Choose a firmware ZIP no larger than 2 MB.")

    from .mqttutil import make_client

    request_id = secrets.token_hex(16)
    upload_path = "upload-config" if allow_config else "upload"
    upload_topic = f"{cfg.topic}/pico-ota/{upload_path}/{request_id}"
    ack_topic = f"{cfg.topic}/pico-ota/ack/{request_id}"
    subscribed = threading.Event()
    acknowledged = threading.Event()
    state = {}
    client = make_client(cfg, "pico-ota-upload")
    loop_started = False

    def on_connect(_client, _userdata, _flags, reason_code, _properties):
        if reason_code.is_failure:
            state["error"] = "The station refused the MQTT connection."
            subscribed.set()
            return
        result, _mid = client.subscribe(ack_topic, qos=1)
        if result != 0:
            state["error"] = "Couldn't subscribe for the station's upload confirmation."
            subscribed.set()

    def on_subscribe(_client, _userdata, _mid, reason_codes, _properties):
        if any(reason_code.is_failure for reason_code in reason_codes):
            state["error"] = "The station denied the upload confirmation subscription."
        subscribed.set()

    def on_message(_client, _userdata, message):
        if message.topic != ack_topic:
            return
        try:
            result = json.loads(message.payload.decode("utf-8"))
            if not isinstance(result, dict) or not isinstance(result.get("ok"), bool):
                raise ValueError("invalid upload confirmation")
        except (UnicodeError, ValueError):
            state["error"] = "The station returned an invalid upload confirmation."
        else:
            state["ack"] = result
        acknowledged.set()

    client.on_connect = on_connect
    client.on_subscribe = on_subscribe
    client.on_message = on_message
    deadline = time.monotonic() + timeout
    try:
        client.connect(cfg.host, cfg.port, keepalive=30)
        client.loop_start()
        loop_started = True
        if not subscribed.wait(max(0, deadline - time.monotonic())):
            raise PicoOTAError("Timed out connecting to the station for firmware upload.")
        if state.get("error"):
            raise PicoOTAError(state["error"])
        info = client.publish(upload_topic, raw, qos=1, retain=False)
        if info.rc != 0:
            raise PicoOTAError("Couldn't send the firmware ZIP to the station.")
        info.wait_for_publish(timeout=max(0, deadline - time.monotonic()))
        if not info.is_published():
            raise PicoOTAError("Timed out sending the firmware ZIP to the station.")
        if not acknowledged.wait(max(0, deadline - time.monotonic())):
            raise PicoOTAError("The station didn't confirm staging. Check its connection and try again.")
        if state.get("error"):
            raise PicoOTAError(state["error"])
        result = state["ack"]
        if not result["ok"]:
            raise PicoOTAError(str(result.get("error") or "The station couldn't stage this firmware ZIP."))
        version = result.get("version")
        if not isinstance(version, str) or not _VERSION_RE.fullmatch(version):
            raise PicoOTAError("The station returned an invalid staged firmware version.")
        return version
    except PicoOTAError:
        raise
    except (OSError, RuntimeError, TimeoutError, ValueError) as e:
        raise PicoOTAError("Couldn't reach the station for firmware upload: %s" % str(e)[:160]) from e
    finally:
        if loop_started:
            try:
                client.disconnect()
            except (OSError, RuntimeError) as e:
                log.debug("disconnecting after firmware upload: %s", e)
            finally:
                client.loop_stop()


def _save(path: Path, data: bytes) -> None:
    """Write a file so a power cut leaves the old one or the new one, never half of it."""
    tmp = path.with_name(path.name + ".new")
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def _numbers(version) -> tuple[int, ...] | None:
    parts = str(version or "").split(".")
    return tuple(map(int, parts)) if len(parts) == 3 and all(p.isascii() and p.isdigit() for p in parts) else None


def pico_takes(staged: str, installed: str | None) -> bool:
    """Whether the Pico installs this version: only a newer one (its own rule, see
    is_newer in firmware/pico/ota.py)."""
    a, b = _numbers(staged), _numbers(installed)
    return staged != installed if a is None or b is None else a > b


class PicoUpdateLog:
    """What happened to the last staged firmware, for the Updates page: a result and a
    log. Written by the web page (staging) and the publisher (the Pico's downloads and
    reports), so each change is made under a file lock.

    States: waiting (staged, not fetched yet), downloading, done (the Pico reported the
    new version), failed (it went back to the old one), refused (not newer than what it has)."""
    STATES = ("waiting", "downloading", "done", "failed", "refused")
    LINES = 60

    def __init__(self, root: Path):
        self.path = Path(root) / "update.json"
        self.lock = Path(root) / "update.lock"

    def read(self) -> dict | None:
        try:
            return clean_update(json.loads(self.path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            return None

    def _change(method):
        """The method gets the record as its first argument; it's saved if that changed it.
        A log that can't be written never gets in the way of the update itself."""
        @functools.wraps(method)
        def locked(self, *args):
            try:
                with open(self.lock, "w") as f:
                    fcntl.flock(f, fcntl.LOCK_EX)
                    rec = self.read() or {}
                    before = json.dumps(rec)
                    method(self, rec, *args)
                    if json.dumps(rec) != before:
                        rec["log"] = rec["log"][-self.LINES:]
                        _save(self.path, json.dumps(rec).encode())
            except FileNotFoundError:
                pass          # nothing was ever staged here
            except OSError as e:
                log.warning("couldn't write the Pico update log: %s", e)
        return locked

    @staticmethod
    def _add(rec: dict, text: str, state: str | None = None) -> None:
        now = int(time.time())
        rec["log"].append([now, text])
        if state:
            rec.update(state=state, time=now)

    @_change
    def staged(self, rec: dict, version: str, installed: str | None, with_config: bool = False) -> None:
        rec.clear()
        rec.update(version=version, previous=installed, files=[], log=[])
        self._add(rec, f"Firmware {version} is staged on the station{' (with config.py)' if with_config else ''}. "
                  + (f"The Pico has {installed}." if installed else "The Pico hasn't reported its version yet."),
                  "waiting")
        if installed and not pico_takes(version, installed):
            self._refused(rec, installed)

    def _refused(self, rec: dict, installed: str) -> None:
        self._add(rec, f"The Pico has {installed} and only installs newer versions, so it won't take {rec['version']}.",
                  "refused")

    @_change
    def checked(self, rec: dict) -> None:
        """The Pico asked which version is staged (it does so at every check: logged once)."""
        if rec.get("state") == "waiting" and not rec.get("asked"):
            rec["asked"] = True
            self._add(rec, "The Pico checked in and was offered this version.")

    @_change
    def sent(self, rec: dict, name: str, wanted: set[str]) -> None:
        if rec.get("state") not in ("waiting", "downloading") or name in rec["files"]:
            return
        if rec["state"] == "waiting":
            self._add(rec, "The Pico started downloading.", "downloading")
        rec["files"].append(name)
        self._add(rec, f"Sent {name}")
        if wanted - set(OPTIONAL_FILES) <= set(rec["files"]):      # boot.py: only a Pico without one
            if not rec.get("complete"):
                self._add(rec, "All files sent. The Pico checks them, then restarts on the new firmware.")
            rec["complete"] = True

    @_change
    def reported(self, rec: dict, installed: str, rolled_back: str | None) -> None:
        """A message from the Pico, which always says which version it's running."""
        if not rec:
            return
        version, state = rec["version"], rec["state"]
        if installed == version:
            if state != "done":
                self._add(rec, f"The Pico restarted and is running {version}: the update worked." if rec["files"]
                          else f"The Pico is running {version}.", "done")
        elif rolled_back == version:
            if state != "failed":
                self._add(rec, f"FAILED: {version} didn't work on the Pico, so it went back to {installed} by "
                               "itself. It won't try this version again.", "failed")
        elif state == "downloading":
            self._add(rec, f"The Pico reported in, still on {installed}: the download didn't finish or didn't "
                           "pass its check. It tries again at its next check-in.", "waiting")
            rec.update(files=[], asked=False)
            rec.pop("complete", None)
        elif state == "waiting" and not pico_takes(version, installed):
            self._refused(rec, installed)


def clean_update(raw) -> dict | None:
    """A PicoUpdateLog record with every field checked (a display Pi gets it over MQTT)."""
    if (not isinstance(raw, dict) or raw.get("state") not in PicoUpdateLog.STATES
            or not _VERSION_RE.fullmatch(str(raw.get("version") or ""))):
        return None

    def when(v):
        return v if isinstance(v, int) and not isinstance(v, bool) and 0 <= v < 2 ** 40 else 0
    lines = raw.get("log") if isinstance(raw.get("log"), list) else []
    previous = raw.get("previous")
    out = {"state": raw["state"], "version": raw["version"], "time": when(raw.get("time")),
           "previous": previous if isinstance(previous, str) and _VERSION_RE.fullmatch(previous) else None,
           "files": [n for n in (raw.get("files") if isinstance(raw.get("files"), list) else [])
                     if n in FILES + OPTIONAL_FILES + (CONFIG_FILE,)],
           "log": [[when(x[0]), "".join(c for c in x[1] if c.isprintable())[:300]] for x in lines[-PicoUpdateLog.LINES:]
                   if isinstance(x, list) and len(x) == 2 and isinstance(x[1], str)]}
    for flag in ("asked", "complete"):
        if raw.get(flag) is True:
            out[flag] = True
    return out


class PicoOTAStore:
    def __init__(self, firmware_dir: Path, state_dir: Path):
        self.firmware_dir = Path(firmware_dir)
        self.root = Path(state_dir) / "pico-ota"
        self.bundles = self.root / "bundles"
        self.bundles.mkdir(parents=True, exist_ok=True)
        self.updates = PicoUpdateLog(self.root)

    def bundled_version(self) -> str | None:
        path = self.firmware_dir.parent.parent / "VERSION"
        try:
            version = path.read_text(encoding="utf-8").strip()
        except OSError:
            return None
        return version if _VERSION_RE.fullmatch(version) else None

    def stage_local(self) -> str:
        version = self.bundled_version()
        if version is None:
            raise PicoOTAError("The station's firmware VERSION file is missing or invalid.")
        files = {}
        for name in FILES:
            path = self.firmware_dir / name
            try:
                if path.stat().st_size > MAX_FILE_BYTES:
                    raise PicoOTAError("%s is too large to stage." % name)
                files[name] = path.read_bytes()
            except OSError as e:
                raise PicoOTAError("Couldn't read station firmware file %s." % name) from e
        for name in OPTIONAL_FILES:
            path = self.firmware_dir / name
            if path.is_file() and path.stat().st_size <= MAX_FILE_BYTES:
                files[name] = path.read_bytes()
        return self._stage(version, files)

    def stage_upload(self, raw: bytes, allow_config: bool = False) -> str:
        if not raw or len(raw) > MAX_BUNDLE_BYTES:
            raise PicoOTAError("Choose a firmware ZIP no larger than 2 MB.")
        try:
            archive = zipfile.ZipFile(BytesIO(raw))
        except (OSError, zipfile.BadZipFile) as e:
            raise PicoOTAError("The uploaded file isn't a valid firmware ZIP.") from e

        files = {}
        version = None
        config_data = None
        total = 0
        with archive:
            for info in archive.infolist():
                if info.is_dir():
                    continue
                parts = PurePosixPath(info.filename).parts
                if not parts or any(part in ("", ".", "..") for part in parts) or info.filename.startswith("/"):
                    raise PicoOTAError("The ZIP contains an unsafe file path.")
                name = parts[-1]
                if name not in FILES and name not in OPTIONAL_FILES and name not in ("version.txt", CONFIG_FILE):
                    continue
                if len(parts) > 2:
                    raise PicoOTAError("Firmware files must be at the ZIP root or one folder below it.")
                if info.file_size > MAX_FILE_BYTES:
                    raise PicoOTAError("%s is too large to stage." % name)
                total += info.file_size
                if total > MAX_BUNDLE_BYTES:
                    raise PicoOTAError("The expanded firmware bundle is too large.")
                if name == "version.txt":
                    if version is not None:
                        raise PicoOTAError("The ZIP contains more than one version.txt.")
                    try:
                        version = _read_archive_file(archive, info, name).decode("utf-8").strip()
                    except UnicodeError as e:
                        raise PicoOTAError("The ZIP's version.txt isn't valid UTF-8.") from e
                elif name == CONFIG_FILE:
                    if config_data is not None:
                        raise PicoOTAError("The ZIP contains more than one config.py.")
                    config_data = _read_archive_file(archive, info, name)
                else:
                    if name in files:
                        raise PicoOTAError("The ZIP contains duplicate %s files." % name)
                    files[name] = _read_archive_file(archive, info, name)
        if version is None or not _VERSION_RE.fullmatch(version):
            raise PicoOTAError("The firmware ZIP must include a valid version.txt.")
        missing = [name for name in FILES if name not in files]
        if missing:
            raise PicoOTAError("The firmware ZIP is missing: " + ", ".join(missing))
        if config_data is not None and not allow_config:
            raise PicoOTAConfigConfirmation(
                "This ZIP contains config.py. Nothing was staged; confirm below to overwrite the Pico's settings.")
        if config_data is not None:
            files[CONFIG_FILE] = config_data
        return self._stage(version, files)

    def _stage(self, version: str, files: dict[str, bytes]) -> str:
        expected = set(FILES)
        if CONFIG_FILE in files:
            expected.add(CONFIG_FILE)
        if not _VERSION_RE.fullmatch(version) or set(files) - set(OPTIONAL_FILES) != expected:
            raise PicoOTAError("The firmware bundle is incomplete or has an invalid version.")
        digest = hashlib.sha256()
        hashes = {}
        for name in sorted(files):
            data = files[name]
            if not isinstance(data, bytes) or len(data) > MAX_FILE_BYTES:
                raise PicoOTAError("%s is not a valid firmware file." % name)
            digest.update(name.encode() + b"\0" + data)
            hashes[name] = hashlib.sha256(data).hexdigest()
        bundle_id = digest.hexdigest()
        bundle_dir = self.bundles / bundle_id
        bundle_dir.mkdir(exist_ok=True)
        for name, data in files.items():
            _save(bundle_dir / name, data)
        manifest = {"version": version, "files": hashes}
        if CONFIG_FILE in files:
            manifest["overwrite_config"] = True
        _save(bundle_dir / "manifest.json", json.dumps(manifest).encode())
        _save(self.root / "active.json", json.dumps({"bundle": bundle_id}).encode())
        self.updates.staged(version, self._device().get("version"), CONFIG_FILE in files)
        return version

    # ---- settings for the Pico (fetched at its update check, applied to config.py) ----
    def settings(self) -> dict | None:
        """{"id": ..., "settings": {...}} staged on the page, or None."""
        try:
            data = json.loads((self.root / "settings.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return data if isinstance(data, dict) and isinstance(data.get("settings"), dict) else None

    def stage_settings(self, settings: dict) -> str:
        """Check and save settings for the Pico. Returns their id. Raises PicoOTAError."""
        clean = validate_settings(settings)
        # A new id each time: the Pico skips one it has applied, and the same values may be
        # sent again after they were changed on the Pico's own page.
        sid = hashlib.sha256(json.dumps([clean, time.time()], sort_keys=True).encode()).hexdigest()[:16]
        _save(self.root / "settings.json", json.dumps({"id": sid, "settings": clean}).encode())
        return sid

    def manifest(self) -> dict | None:
        bundle = self._active_bundle()
        return bundle[1] if bundle else None

    def read_file(self, name: str) -> bytes | None:
        if name not in FILES and name not in OPTIONAL_FILES and name != CONFIG_FILE:
            return None
        bundle = self._active_bundle()
        if bundle is None or name not in bundle[1]["files"]:
            return None
        return (bundle[0] / name).read_bytes()

    def _device(self) -> dict:
        """What the Pico last reported (see record_device_version)."""
        try:
            device = json.loads((self.root.parent / "pico-status.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return device if isinstance(device, dict) else {}

    def status(self) -> dict:
        device = self._device()
        try:
            bundle = self._active_bundle()
        except PicoOTAError as e:   # damaged (a power cut while saving): as if nothing is staged
            log.warning("%s Stage the firmware again.", e)
            bundle = None
        staged_version = bundle[1]["version"] if bundle else None
        return {
            "installed_version": device.get("version"),
            "last_seen": device.get("last_seen"),
            "rssi": _rssi(device.get("rssi")),
            "settings_id": device.get("settings_id"),
            "staged_settings": self.settings(),
            "rolled_back": device.get("rolled_back"),
            "sensor_silent": device.get("sensor_silent") is True,
            "station_version": self.bundled_version(),
            "staged_version": staged_version,
            "update_pending": bool(staged_version and staged_version != device.get("version")),
            "update": self.updates.read(),
        }

    def _active_bundle(self) -> tuple[Path, dict] | None:
        try:
            pointer = json.loads((self.root / "active.json").read_text(encoding="utf-8"))
            bundle_id = pointer.get("bundle") if isinstance(pointer, dict) else None
            if not isinstance(bundle_id, str) or not _DIGEST_RE.fullmatch(bundle_id):
                raise ValueError("invalid bundle id")
            bundle_dir = self.bundles / bundle_id
            manifest = json.loads((bundle_dir / "manifest.json").read_text(encoding="utf-8"))
            if (not isinstance(manifest, dict) or not _VERSION_RE.fullmatch(str(manifest.get("version", "")))
                    or not isinstance(manifest.get("files"), dict)
                    or set(manifest["files"]) - set(OPTIONAL_FILES) not in
                    (set(FILES), set(FILES) | {CONFIG_FILE})
                    or (CONFIG_FILE in manifest["files"]) != (manifest.get("overwrite_config") is True)):
                raise ValueError("invalid manifest")
            return bundle_dir, manifest
        except FileNotFoundError:
            return None
        except (OSError, ValueError, TypeError) as e:
            raise PicoOTAError("The staged Pico firmware metadata is unreadable.") from e


# Settings the station may change on the Pico (the same rules as the Pico's own page;
# it checks them again). Nothing that could cut it off: no Wi-Fi, address or password.
SETTINGS = {
    "INTERVAL": ("int", 60, 3600, "Seconds between readings"),
    "TEMP_OFFSET": ("float", -20, 20, "Temperature offset (°C)"),
    "GAS": ("bool", None, None, "Read the gas sensor"),
    "LOW_BATTERY_V": ("float", 1.5, 4.5, "Low-battery mode below (V): one reading an hour"),
    "RESUME_BATTERY_V": ("float", 1.5, 4.5, "Back to normal at (V)"),
    "CUTOFF_V": ("float", 1.5, 4.5, "Stop everything below (V), to protect the cell"),
    "LOW_BATTERY_SLEEP": ("int", 60, 3600, "Seconds between readings in low-battery mode"),
    "BATTERY_OFFSET": ("float", -1, 1, "Battery voltage offset (V)"),
    "WEBUI_ALWAYS_ON": ("bool", None, None, "Keep the Pico's page on while on battery"),
    "WEBUI_TIMEOUT_MINUTES": ("int", 0, 1440, "…for this many minutes, after the usual 10 when it starts (0 = unlimited)"),
    "DEBUG": ("bool", None, None, "Stay awake on battery (DEBUG)"),
    "DEBUG_TIMEOUT_MINUTES": ("int", 0, 1440, "Stay-awake timeout (minutes)"),
}


def validate_settings(settings: dict) -> dict:
    clean = {}
    for key, value in settings.items():
        if key not in SETTINGS:
            raise PicoOTAError("%s can't be set from here." % key)
        kind, lo, hi, label = SETTINGS[key]
        if kind == "bool":
            if not isinstance(value, bool):
                raise PicoOTAError("%s must be on or off." % label)
        else:
            try:
                value = int(value) if kind == "int" else float(value)
            except (TypeError, ValueError):
                raise PicoOTAError("%s must be a number." % label) from None
            if not lo <= value <= hi:
                raise PicoOTAError("%s must be between %s and %s." % (label, lo, hi))
        clean[key] = value
    return clean


def _rssi(value) -> int | None:
    """A plausible Wi-Fi signal in dBm, or None."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return int(value) if -120 <= value <= 0 else None


def record_device_version(state_dir: Path, payload: bytes) -> str | None:
    try:
        message = json.loads(payload)
    except (ValueError, UnicodeDecodeError):
        return None
    version = message.get("firmware_version") if isinstance(message, dict) else None
    if not isinstance(version, str) or not _VERSION_RE.fullmatch(version):
        return None
    record = {"version": version, "last_seen": int(time.time())}
    rssi = _rssi(message.get("rssi"))
    if rssi is not None:
        record["rssi"] = rssi   # Wi-Fi signal, for the dashboard
    if message.get("error") == "sensor" and "temp_c" not in message:
        record["sensor_silent"] = True
    for key in ("settings_id", "rolled_back"):   # remote changes it has applied / undone
        value = message.get(key)
        if isinstance(value, str) and _VERSION_RE.fullmatch(value):
            record[key] = value
    path = Path(state_dir) / "pico-status.json"
    tmp = path.with_suffix(".json.new")
    tmp.write_text(json.dumps(record), encoding="utf-8")
    os.replace(tmp, path)
    PicoUpdateLog(Path(state_dir) / "pico-ota").reported(version, record.get("rolled_back"))
    return version


def sanitize_status(payload: bytes) -> dict | None:
    """Return only the public, validated firmware status fields from MQTT."""
    try:
        message = json.loads(payload)
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(message, dict):
        return None
    status = {}
    for key in ("installed_version", "station_version", "staged_version"):
        value = message.get(key)
        status[key] = value if isinstance(value, str) and _VERSION_RE.fullmatch(value) else None
    last_seen = message.get("last_seen")
    status["last_seen"] = (last_seen if isinstance(last_seen, int)
                           and not isinstance(last_seen, bool) and last_seen >= 0 else None)
    status["update_pending"] = message.get("update_pending") is True
    status["rssi"] = _rssi(message.get("rssi"))
    status["update"] = clean_update(message.get("update"))
    return status


def make_handler(store: PicoOTAStore):
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            try:
                self._get(self.path.split("?", 1)[0])
            except (PicoOTAError, OSError) as e:
                log.warning("couldn't serve %s: %s", self.path, e)
                self._respond(500, b"")

        def _get(self, path):
            if path == _BASE_PATH + "/manifest.json":
                manifest = store.manifest()
                if manifest is None:
                    self._respond(404, b"")
                else:
                    self._respond(200, json.dumps(manifest).encode(), "application/json")
                    store.updates.checked()
                return
            if path == _BASE_PATH + "/settings.json":
                settings = store.settings()
                if settings is None:
                    self._respond(404, b"")
                else:
                    self._respond(200, json.dumps(settings).encode(), "application/json")
                return
            prefix = _BASE_PATH + "/"
            name = path[len(prefix):] if path.startswith(prefix) else ""
            data = store.read_file(name)
            if data is None:
                self._respond(404, b"")
                return
            wanted = set((store.manifest() or {"files": {}})["files"])
            self._respond(200, data)
            store.updates.sent(name, wanted)

        def _respond(self, code: int, body: bytes, content_type: str = "application/octet-stream"):
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, fmt, *args):
            log.info("OTA client %s: %s", self.client_address[0], fmt % args)

    return Handler


def start_server(store: PicoOTAStore, host: str = "0.0.0.0", port: int = 8080):
    server = http.server.ThreadingHTTPServer((host, port), make_handler(store))
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, name="pico-ota-http", daemon=True).start()
    return server
