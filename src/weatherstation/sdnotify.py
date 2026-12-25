"""Tell systemd this service is still working.

The unit files set WatchdogSec: if a service stops calling alive() (its main loop is
stuck, not just failing), systemd restarts it. Does nothing when not run by systemd.
"""
from __future__ import annotations

import os
import socket
import time

EVERY = 20.0          # seconds between messages; the services call alive() far more often
_last = 0.0


def alive(now: float | None = None) -> bool:
    """Send WATCHDOG=1, at most every EVERY seconds. True if it was sent."""
    global _last
    addr = os.environ.get("NOTIFY_SOCKET", "")
    now = time.monotonic() if now is None else now
    if not addr or (_last and now - _last < EVERY):
        return False
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as s:
            s.sendto(b"WATCHDOG=1", "\0" + addr[1:] if addr.startswith("@") else addr)
    except OSError:
        return False
    _last = now
    return True
