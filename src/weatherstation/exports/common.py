"""Shared helpers: secrets, unit conversions, HTTP and the status file."""
from __future__ import annotations

import http.client
import json
import math
import os
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from .. import __version__
from ..auth import _write_private
from ..config import read_credential

USER_AGENT = f"pi-weather-station/{__version__}"
SECRET_KEY_CHARS = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_")


# ---- secrets ----------------------------------------------------------------
def parse_secrets(text: str) -> dict[str, str]:
    """Parse KEY=value lines. Values are taken literally (no shell quoting)."""
    out: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if key and set(key) <= SECRET_KEY_CHARS:
            out[key] = value.strip()
    return out


def load_secrets() -> dict[str, str]:
    return parse_secrets(read_credential("exports.secrets"))


# ---- units ------------------------------------------------------------------
def c_to_f(c):
    return None if c is None else c * 9 / 5 + 32


def ms_to_mph(ms):
    return None if ms is None else ms * 2.23694


def hpa_to_inhg(hpa):
    return None if hpa is None else hpa * 0.0295299830714


def dew_point_c(temp_c, humidity):
    if temp_c is None or humidity is None or humidity <= 0:
        return None
    a, b = 17.62, 243.12
    g = math.log(humidity / 100) + a * temp_c / (b + temp_c)
    return b * g / (a - g)


def fmt(v, digits=1) -> str | None:
    if v is None or not isinstance(v, (int, float)) or not math.isfinite(v):
        return None
    out = f"{v:.{digits}f}"
    return out[1:] if out.startswith("-0") and float(out) == 0 else out


def compact(params: dict) -> dict:
    """Drop parameters whose value is missing."""
    return {k: v for k, v in params.items() if v is not None}


# ---- HTTP -------------------------------------------------------------------
class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Never follow redirects: a redirect could carry an API key to another host."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def http_fetch(method: str, url: str, *, params: dict | None = None, body: bytes | None = None,
               headers: dict | None = None, timeout: float = 20, cafile: str | None = None,
               max_bytes: int = 2048) -> tuple[int, bytes]:
    """Send a request; return (status, up to max_bytes of the reply body).

    Raises OSError on network failures. Never includes the URL in errors,
    because query strings may hold API keys. Never follows redirects.
    """
    if params:
        parts = urllib.parse.urlsplit(url)
        query = urllib.parse.parse_qsl(parts.query, keep_blank_values=True)
        query += [(k, str(v)) for k, v in params.items()]
        url = urllib.parse.urlunsplit(parts._replace(query=urllib.parse.urlencode(query)))
    scheme = urllib.parse.urlsplit(url).scheme
    if scheme not in ("http", "https"):
        raise OSError("unsupported URL scheme")
    ctx = ssl.create_default_context(cafile=cafile or None)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=ctx), _NoRedirect())
    req = urllib.request.Request(url, data=body, method=method,
                                 headers={"User-Agent": USER_AGENT, **(headers or {})})
    try:
        with opener.open(req, timeout=timeout) as resp:
            data = resp.read(max_bytes + 1)
            if len(data) > max_bytes:
                raise OSError("reply too large")
            return resp.status, data
    except urllib.error.HTTPError as e:
        return e.code, (e.read(2048) if e.fp else b"")
    except urllib.error.URLError as e:
        raise OSError(f"connection failed: {e.reason}") from None
    except http.client.HTTPException as e:      # cut off half way, or not HTTP
        raise OSError(f"bad reply ({type(e).__name__})") from None


def http_request(method: str, url: str, **kwargs) -> tuple[int, str]:
    """Like http_fetch, but returns the first 300 printable characters of the reply."""
    status, data = http_fetch(method, url, **kwargs)
    return status, _short(data)


def _short(raw: bytes) -> str:
    text = raw.decode("utf-8", "replace")
    text = "".join(ch if ch.isprintable() else " " for ch in text)
    return " ".join(text.split())[:300]


# ---- status file ------------------------------------------------------------
class StatusFile:
    """Small JSON file in the state directory that the dashboard reads."""

    def __init__(self, path: Path):
        self.path = path
        self.data: dict = self.read(path)

    @staticmethod
    def read(path: Path) -> dict:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def entry(self, name: str) -> dict:
        targets = self.data.setdefault("targets", {})
        return targets.setdefault(name, {"sent": 0, "failed": 0})

    def record(self, name: str, label: str, ok: bool, message: str = "") -> None:
        e = self.entry(name)
        now = int(time.time())
        e["label"] = label
        e["last_try"] = now
        e["message"] = message[:300]
        if ok:
            e["last_ok"] = now
            e["sent"] = e.get("sent", 0) + 1
            e["last_error"] = None
        else:
            e["failed"] = e.get("failed", 0) + 1
            e["last_error"] = message[:300]
        self.save()

    def set_enabled(self, labels: dict[str, str]) -> None:
        """Mark which targets are on; drop entries for targets turned off."""
        targets = self.data.setdefault("targets", {})
        for name in list(targets):
            if name not in labels:
                del targets[name]
        for name, label in labels.items():
            self.entry(name)["label"] = label
        self.save()

    def save(self) -> None:
        self.data["updated"] = int(time.time())
        _write_private(self.path, json.dumps(self.data, sort_keys=True).encode())


def env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()
