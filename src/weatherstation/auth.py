"""Dashboard login: one admin account, stored hashed in the state directory."""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import tempfile
import threading
import time
from pathlib import Path

from werkzeug.security import check_password_hash, generate_password_hash

MIN_PASSWORD = 12
MAX_PASSWORD = 256
USERNAME_CHARS = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._-")
# Compared against when the username is wrong, so timing doesn't reveal it.
_DUMMY_HASH = generate_password_hash(secrets.token_hex(16))


def validate_username(name: str) -> str | None:
    if not 1 <= len(name) <= 32 or not set(name) <= USERNAME_CHARS:
        return "Username must be 1-32 letters, digits, '.', '_' or '-'."
    return None


def validate_password(pw: str) -> str | None:
    if len(pw) < MIN_PASSWORD:
        return f"Password must be at least {MIN_PASSWORD} characters."
    if len(pw) > MAX_PASSWORD:
        return f"Password must be at most {MAX_PASSWORD} characters."
    return None


def _write_private(path: Path, data: bytes) -> None:
    """Atomically write a file readable only by its owner."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass
        raise


class AuthStore:
    def __init__(self, state_dir: Path):
        self.path = state_dir / "auth.json"
        self._lock = threading.Lock()

    def _load(self) -> dict | None:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None

    def configured(self) -> bool:
        return self._load() is not None

    def username(self) -> str | None:
        d = self._load()
        return d["username"] if d else None

    def set(self, username: str, password: str) -> None:
        for err in (validate_username(username), validate_password(password)):
            if err:
                raise ValueError(err)
        rec = {"username": username,
               "hash": generate_password_hash(password),  # scrypt by default
               "changed": int(time.time())}
        with self._lock:
            _write_private(self.path, json.dumps(rec).encode())

    def verify(self, username: str, password: str) -> bool:
        d = self._load()
        if not d or len(password) > MAX_PASSWORD:
            check_password_hash(_DUMMY_HASH, password[:MAX_PASSWORD])
            return False
        user_ok = secrets.compare_digest(username.encode(), d["username"].encode())
        pw_ok = check_password_hash(d["hash"] if user_ok else _DUMMY_HASH, password)
        return user_ok and pw_ok

    def fingerprint(self) -> str:
        """Changes whenever the password changes; invalidates old sessions."""
        d = self._load() or {}
        return hashlib.sha256(d.get("hash", "").encode()).hexdigest()[:16]


def load_or_create_secret(state_dir: Path) -> bytes:
    path = state_dir / "secret_key"
    try:
        key = path.read_bytes()
        if len(key) >= 32:
            return key
    except FileNotFoundError:
        pass
    key = secrets.token_bytes(32)
    _write_private(path, key)
    return key


class LoginLimiter:
    """Lock out an address after repeated failed logins."""

    def __init__(self, max_failures: int = 5, window: int = 900, lockout: int = 900):
        self.max_failures, self.window, self.lockout = max_failures, window, lockout
        self._fails: dict[str, list[float]] = {}
        self._locked: dict[str, float] = {}
        self._lock = threading.Lock()

    def locked(self, addr: str) -> bool:
        with self._lock:
            until = self._locked.get(addr, 0)
            if until and time.time() < until:
                return True
            self._locked.pop(addr, None)
            return False

    def fail(self, addr: str) -> None:
        now = time.time()
        with self._lock:
            recent = [t for t in self._fails.get(addr, []) if now - t < self.window]
            recent.append(now)
            self._fails[addr] = recent
            if len(recent) >= self.max_failures:
                self._locked[addr] = now + self.lockout
                self._fails.pop(addr, None)
            if len(self._fails) > 10000:  # bound memory under a scan
                self._fails.clear()

    def success(self, addr: str) -> None:
        with self._lock:
            self._fails.pop(addr, None)
