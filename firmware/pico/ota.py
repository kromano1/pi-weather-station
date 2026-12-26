import gc
import hashlib
import json
import os
import socket
import machine

VERSION_FILE = "version.txt"
# This firmware's own version, for a Pico whose version.txt went missing (e.g. files
# copied without it): without it the node would look like 0.0.0 and accept any update,
# even an older one. Kept equal to VERSION by the tests.
FIRMWARE_VERSION = "2.0.15"
PROTECTED = ("config.py", "ca.py", "queue.json", "state.json", "boot.py")
PENDING = "ota-pending.json"          # checked by boot.py; main.py removes it after a good wake
ROLLED_BACK = "ota-rolled-back.json"  # written by boot.py when an update didn't work
SETTINGS_DONE = "settings-applied.txt"

def current_version():
    try:
        with open(VERSION_FILE) as f:
            return f.read().strip() or FIRMWARE_VERSION
    except OSError:
        return FIRMWARE_VERSION


def _parse(v):
    try:
        parts = tuple(int(x) for x in v.split("."))
        return parts if len(parts) == 3 else None
    except (ValueError, AttributeError):
        return None


def is_newer(candidate, installed):
    """Only ever move forward: an older station (or a stale staged bundle) mustn't
    downgrade the node. Versions that aren't x.y.z fall back to 'different'."""
    a, b = _parse(candidate), _parse(installed)
    if a is None or b is None:
        return candidate != installed
    return a > b

def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(512)
            if not chunk:
                break
            h.update(chunk)
    return "".join("%02x" % b for b in h.digest())

def _http_get(host, port, path, dest_file=None, timeout=8):
    addr = socket.getaddrinfo(host, port, 0, socket.SOCK_STREAM)[0][-1]
    s = socket.socket()
    s.settimeout(timeout)
    s.connect(addr)
    try:
        req = "GET %s HTTP/1.0\r\nHost: %s\r\nConnection: close\r\n\r\n" % (path, host)
        s.sendall(req.encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = s.recv(512)
            if not chunk:
                raise OSError("incomplete HTTP headers")
            buf += chunk
        head, rest = buf.split(b"\r\n\r\n", 1)
        status_line = head.split(b"\r\n", 1)[0]
        if b" 200 " not in status_line:
            raise OSError("HTTP error: " + status_line.decode())

        if dest_file:
            with open(dest_file, "wb") as f:
                if rest:
                    f.write(rest)
                while True:
                    chunk = s.recv(512)
                    if not chunk:
                        break
                    f.write(chunk)
            return None

        chunks = [rest]
        while True:
            chunk = s.recv(512)
            if not chunk:
                break
            chunks.append(chunk)
        return b"".join(chunks)
    finally:
        s.close()

def safe_replace(new_path, target_path):
    bak = target_path + ".bak"
    try:
        os.remove(bak)
    except OSError:
        pass
    try:
        os.rename(target_path, bak)
    except OSError:
        pass
    os.rename(new_path, target_path)

def rolled_back_version():
    try:
        with open(ROLLED_BACK) as f:
            return str(json.load(f).get("version", ""))
    except (OSError, ValueError, AttributeError):
        return ""


def confirm():
    """main.py calls this after a good wake: the update worked. Returns the version
    if one was just confirmed."""
    try:
        with open(PENDING) as f:
            ver = json.load(f).get("version")
        os.remove(PENDING)
        return ver
    except (OSError, ValueError, AttributeError):
        return None


def fetch_settings(host, port=8080, base_path="/pico-ota"):
    """Settings staged on the station's page: {"id": ..., "settings": {...}}, or None."""
    try:
        raw = _http_get(host, port, base_path + "/settings.json")
    except OSError as e:
        if "404" in str(e):
            return None
        raise
    data = json.loads(raw.decode())
    if not isinstance(data, dict) or not isinstance(data.get("settings"), dict):
        return None
    return data


def settings_applied():
    try:
        with open(SETTINGS_DONE) as f:
            return f.read().strip()
    except OSError:
        return ""


def check(host, port=8080, base_path="/pico-ota", reboot=True):
    """Check manifest.json on the station; download, verify SHA-256 and swap. Returns
    True when new firmware is in place: the node then needs a restart (done here
    unless reboot=False, when the caller saves its queue first)."""
    raw = _http_get(host, port, base_path + "/manifest.json")
    manifest = json.loads(raw.decode())
    ver = str(manifest.get("version", "")).strip()
    if not ver or not is_newer(ver, current_version()) or ver == rolled_back_version():
        return False   # never older, and a version that was rolled back isn't tried again

    files = manifest.get("files", {})
    allow_config = manifest.get("overwrite_config") is True
    staged, started = [], []
    try:
        for name, expected_sha in files.items():
            if name == "boot.py":
                # The update safety net is installed once, never replaced by an update.
                try:
                    os.stat("boot.py")
                    continue
                except OSError:
                    pass
            elif (name in PROTECTED and not (name == "config.py" and allow_config)) \
                    or "/" in name or not name.endswith(".py"):
                continue
            tmp = name + ".new"
            started.append(tmp)
            _http_get(host, port, base_path + "/" + name, dest_file=tmp)
            gc.collect()
            if sha256_file(tmp) != expected_sha.lower():
                raise ValueError("SHA256 mismatch for " + name)
            staged.append((tmp, name))

        if not staged:
            return False

        # The .bak files of the update before this one go first: if the power fails while
        # the new files are put in place, boot.py must not put those back.
        for _, name in staged:
            try:
                os.remove(name + ".bak")
            except OSError:
                pass
        # boot.py puts the .bak files back if the new firmware doesn't work.
        with open(PENDING, "w") as f:
            json.dump({"version": ver, "old_version": current_version(),
                       "files": [name for _, name in staged], "starts": 0}, f)
        for tmp, name in staged:
            safe_replace(tmp, name)

        with open(VERSION_FILE, "w") as f:
            f.write(ver)
    except Exception:
        for tmp in started:      # the half-downloaded one too
            try:
                os.remove(tmp)
            except OSError:
                pass
        raise

    if reboot:
        machine.reset()
    return True
