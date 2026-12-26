"""Software updates from this project's GitHub releases, started from the web page.

The web service runs unprivileged, so it never installs anything itself:

1. "Check for updates" asks the GitHub API for the latest release (version + notes); the
   page also does this by itself once a day (UPDATE_CHECK=0 in weather.conf turns that off).
2. "Install" writes just that version number to STATE_DIR/update-request.
3. weather-update.path notices the file and starts weather-update.service (root), which
   runs `weatherctl update --from-web`: it reads and removes the request, downloads the
   release tarball and its .sha256 from GitHub, checks it, and runs install.sh --upgrade.
4. Progress goes to /var/lib/weather-update/status.json and update.log (root-owned,
   readable here), which the page shows.
"""
from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from pathlib import Path

from . import __version__
from .auth import _write_private
from .exports.common import http_fetch

log = logging.getLogger("weather-updates")

REPO = "kromano1/pi-weather-station"
API_LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES = f"https://github.com/{REPO}/releases"
VERSION_RE = re.compile(r"^[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,4}\Z")   # \Z: no trailing newline
REQUEST_FILE = "update-request"
STATES = ("running", "done", "problem", "failed", "current")   # problem: installed, but a service isn't running
NOTES_MAX = 4000
MAX_RUN = 3 * 3600 + 600     # weather-update.service is stopped after 3 hours
LOG_LINES = 300
CHECK_EVERY = 24 * 3600
RETRY_AFTER = 3600           # when GitHub couldn't be reached
_CONTROL = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|[^\n\t\x20-\x7e\xa0-\U0010ffff]")   # colours, progress bars


def parse_version(v: str) -> tuple[int, ...] | None:
    return tuple(int(x) for x in v.split(".")) if VERSION_RE.match(v or "") else None


def boot_time() -> float | None:
    """When this Pi started (Unix time), or None."""
    try:
        return time.time() - float(Path("/proc/uptime").read_text().split()[0])
    except (OSError, ValueError, IndexError):
        return None


def is_newer(candidate: str, installed: str) -> bool:
    a, b = parse_version(candidate), parse_version(installed)
    return a is not None and (b is None or a > b)


def latest_release(fetch=http_fetch) -> dict:
    """The latest GitHub release: {"version", "notes", "url"}. Raises OSError."""
    status, body = fetch("GET", API_LATEST, headers={"Accept": "application/vnd.github+json"},
                         timeout=15, max_bytes=500_000)
    if status == 404:
        raise OSError("no releases published yet")
    if status != 200:
        raise OSError(f"GitHub answered {status}")
    try:
        data = json.loads(body)
    except ValueError:
        raise OSError("GitHub's reply couldn't be read") from None
    tag = str(data.get("tag_name", "")) if isinstance(data, dict) else ""
    version = tag[1:] if tag.startswith("v") else tag
    if not VERSION_RE.match(version):
        raise OSError("the latest release has no version number")
    notes = str(data.get("body") or "").strip()[:NOTES_MAX]
    return {"version": version, "notes": notes, "url": f"{RELEASES}/tag/v{version}"}


class Checker:
    """The newest release GitHub has, kept in STATE_DIR so a restart doesn't forget it."""

    def __init__(self, state_dir: Path, auto: bool = True):
        self.path = Path(state_dir) / "update-check.json"
        self.auto = auto
        self._busy = threading.Lock()
        self._next = 0.0            # not before this time (time.monotonic), whatever happens
        self.latest, self.checked = None, None
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if VERSION_RE.match(str(raw["version"])) and isinstance(raw["checked"], int):
                self.latest = {"version": raw["version"], "notes": str(raw.get("notes", ""))[:NOTES_MAX],
                               "url": f"{RELEASES}/tag/v{raw['version']}"}
                self.checked = raw["checked"]
        except (OSError, ValueError, KeyError, TypeError):
            pass

    def check(self) -> dict:
        """Ask GitHub now. Raises OSError."""
        latest = latest_release()
        self.latest, self.checked = latest, int(time.time())
        try:
            _write_private(self.path, json.dumps({"version": latest["version"], "notes": latest["notes"],
                                                  "checked": self.checked}).encode())
        except OSError as e:
            log.warning("couldn't save the update check: %s", e)
        return latest

    def daily(self) -> None:
        """Called on every page request: checks in the background when a day has passed."""
        if not self.auto or time.monotonic() < self._next:
            return
        age = time.time() - (self.checked or 0)
        if 0 <= age < CHECK_EVERY:
            self._next = time.monotonic() + min(CHECK_EVERY - age, RETRY_AFTER)
            return
        if self._busy.acquire(blocking=False):
            self._next = time.monotonic() + RETRY_AFTER
            threading.Thread(target=self._background, name="update-check", daemon=True).start()

    def _background(self) -> None:
        try:
            log.info("latest release on GitHub: %s", self.check()["version"])
        except OSError as e:
            log.info("couldn't check for updates: %s", e)
        finally:
            self._busy.release()


class Updater:
    def __init__(self, state_dir: Path, status_dir: Path | None = None, installed: str = __version__,
                 app_dir: Path = Path("/opt/weather")):
        self.marker = Path(app_dir) / ".incomplete"
        self.state_dir = Path(state_dir)
        self.status_dir = Path(status_dir or os.environ.get("UPDATE_STATUS_DIR", "/var/lib/weather-update"))
        self.installed = installed

    @property
    def request_path(self) -> Path:
        return self.state_dir / REQUEST_FILE

    def offers(self, version: str) -> bool:
        """Whether this release can be installed: a newer one, or the same one again when
        its install stopped half way (install.sh leaves a marker until it's done)."""
        return is_newer(version, self.installed) or (version == self.installed and self.marker.exists())

    def pending(self) -> bool:
        """Requested, but the root service hasn't picked it up yet."""
        return self.request_path.exists()

    def status(self) -> dict | None:
        try:
            raw = json.loads((self.status_dir / "status.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if not isinstance(raw, dict) or raw.get("state") not in STATES:
            return None
        out = {k: str(raw.get(k, ""))[:300] for k in ("state", "version", "message", "installed")}
        out["time"] = raw.get("time") if isinstance(raw.get("time"), int) else None
        if out["state"] == "running" and self._interrupted(out["time"]):
            out.update(state="failed", message="The update was interrupted (a power cut or restart). "
                                               "Install it again to finish it.")
        return out

    @staticmethod
    def _interrupted(started: int | None) -> bool:
        """A "running" left behind by an update that was cut off: it started before this
        Pi did, or longer ago than an update may take. Without this, no other update
        could ever be started."""
        if started is None:
            return True
        booted = boot_time()
        return time.time() - started > MAX_RUN or (booted is not None and started < booted - 60)

    def full_log(self, limit: int = 2_000_000) -> str:
        """The last update's log as plain text: no colour codes or progress-bar characters."""
        try:
            with open(self.status_dir / "update.log", "rb") as f:
                f.seek(0, os.SEEK_END)
                f.seek(max(0, f.tell() - limit))
                text = f.read().decode("utf-8", "replace")
        except OSError:
            return ""
        return _CONTROL.sub("", text.replace("\r\n", "\n").replace("\r", "\n"))

    def log_tail(self) -> str:
        return "\n".join(self.full_log(60_000).splitlines()[-LOG_LINES:])

    def busy(self) -> bool:
        st = self.status()
        return self.pending() or (st is not None and st["state"] == "running")

    def request(self, version: str) -> None:
        """Ask the root service to install this release. Raises ValueError."""
        if not VERSION_RE.match(version or ""):
            raise ValueError("not a version number")
        if not self.offers(version):
            raise ValueError("not newer than the installed version")
        if self.busy():
            raise ValueError("an update is already in progress")
        _write_private(self.request_path, version.encode())
