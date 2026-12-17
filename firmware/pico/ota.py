import gc
import hashlib
import json
import os
import socket
import machine

VERSION_FILE = "version.txt"
PROTECTED = ("config.py", "ca.py", "queue.json", "state.json")

def current_version():
    try:
        with open(VERSION_FILE) as f:
            return f.read().strip()
    except OSError:
        return "0.0.0"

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

def check(host, port=8080, base_path="/pico-ota"):
    """Check manifest.json on Pi Zero; download, verify SHA-256, swap, and reboot."""
    raw = _http_get(host, port, base_path + "/manifest.json")
    manifest = json.loads(raw.decode())
    ver = str(manifest.get("version", "")).strip()
    if not ver or ver == current_version():
        return False

    files = manifest.get("files", {})
    allow_config = manifest.get("overwrite_config") is True
    staged = []
    try:
        for name, expected_sha in files.items():
            if (name in PROTECTED and not (name == "config.py" and allow_config)) \
                    or "/" in name or not name.endswith(".py"):
                continue
            tmp = name + ".new"
            _http_get(host, port, base_path + "/" + name, dest_file=tmp)
            gc.collect()
            if sha256_file(tmp) != expected_sha.lower():
                raise ValueError("SHA256 mismatch for " + name)
            staged.append((tmp, name))

        if not staged:
            return False

        for tmp, name in staged:
            safe_replace(tmp, name)

        with open(VERSION_FILE, "w") as f:
            f.write(ver)
    except Exception:
        for tmp, _ in staged:
            try:
                os.remove(tmp)
            except OSError:
                pass
        raise

    machine.reset()
