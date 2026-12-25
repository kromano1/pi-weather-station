"""weather-nas-export: copy daily CSV files and database backups to a NAS.

Run hourly by a systemd timer. The share is mounted by systemd (NFS or SMB,
on demand via an automount), so the NAS can be switched off at night: a run
that can't reach it fails cleanly and the next run catches up on every day
that was missed.

Layout on the share (under NAS_SUBDIR, default the Pi's hostname):
    csv/2026/weather-2026-12-03.csv     one file per finished day
    backups/weather-20261203.db         daily SQLite snapshot (NAS_KEEP_BACKUPS kept)
    latest.json                         most recent reading
"""
from __future__ import annotations

import csv
import io
import json
import logging
import os
import re
import shutil
import socket
import sqlite3
import tempfile
import time
from datetime import date, datetime, timedelta
from pathlib import Path

from .. import db
from .common import StatusFile, env

log = logging.getLogger("weather-nas-export")
SUBDIR_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
MAX_CATCH_UP_DAYS = 400


class NasError(RuntimeError):
    pass


def atomic_write(path: Path, data: bytes) -> None:
    """Write to a temporary file beside the target, then rename into place."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".part")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def day_csv(conn: sqlite3.Connection, day: date) -> tuple[bytes, int]:
    start = int(datetime.combine(day, datetime.min.time()).timestamp())
    end = int(datetime.combine(day + timedelta(days=1), datetime.min.time()).timestamp())
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(("ts", "iso_time") + db.FIELDS)
    rows = 0
    for row in db.export_rows(conn, start, end):
        w.writerow((row[0], datetime.fromtimestamp(row[0]).isoformat()) + tuple(row[1:]))
        rows += 1
    return buf.getvalue().encode(), rows


def write_backup(conn: sqlite3.Connection, path: Path, work_dir: Path) -> None:
    """Snapshot the database to a local file, then copy it to `path` on the share.
    (Not straight to the share: SQLite needs file locking a NAS may not have.)"""
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=work_dir, prefix=".nas-backup.") as d:
        snap = Path(d) / "weather.db"
        db.snapshot(conn, snap)
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".part")
        try:
            with os.fdopen(fd, "wb") as out, open(snap, "rb") as src:
                shutil.copyfileobj(src, out, 1024 * 1024)
                out.flush()
                os.fsync(out.fileno())
            os.replace(tmp, path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise


def check_target(root: Path) -> None:
    """Make sure we write to the NAS, never to the empty local mount point."""
    try:
        os.listdir(root)  # triggers the automount
    except OSError as e:
        raise NasError(f"can't reach the NAS share at {root}: {e.strerror or e}") from None
    if env("NAS_REQUIRE_MOUNT", "1") == "1" and not os.path.ismount(root):
        raise NasError(f"{root} is not a mounted share (is the NAS on?)")


def run(db_path: Path, root: Path, subdir: str, state: dict, keep_backups: int,
        do_csv: bool = True, do_backup: bool = True, today: date | None = None) -> dict:
    """Do one export pass. Returns a summary; updates `state` in place."""
    today = today or date.today()
    base = root / subdir
    conn = db.connect(db_path, readonly=True)
    summary = {"csv_days": 0, "backup": None}
    try:
        if do_csv:
            first = conn.execute("SELECT MIN(ts) FROM readings").fetchone()[0]
            if first is not None:
                start = date.fromisoformat(state["csv_done"]) + timedelta(days=1) if state.get("csv_done") \
                    else datetime.fromtimestamp(first).date()
                start = max(start, today - timedelta(days=MAX_CATCH_UP_DAYS))
                day = start
                while day < today:  # only finished days
                    data, rows = day_csv(conn, day)
                    if rows:
                        atomic_write(base / "csv" / f"{day:%Y}" / f"weather-{day:%Y-%m-%d}.csv", data)
                        summary["csv_days"] += 1
                    state["csv_done"] = day.isoformat()
                    day += timedelta(days=1)
        if do_backup and state.get("backup_done") != today.isoformat():
            name = f"weather-{today:%Y%m%d}.db"
            write_backup(conn, base / "backups" / name, Path(db_path).parent)
            state["backup_done"] = today.isoformat()
            summary["backup"] = name
            backups = sorted((base / "backups").glob("weather-*.db"))
            for old in backups[:-keep_backups] if keep_backups > 0 else []:
                old.unlink()
        latest = db.latest(conn)
        if latest is not None:
            atomic_write(base / "latest.json", json.dumps(latest, sort_keys=True).encode())
    finally:
        conn.close()
    return summary


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    state_dir = Path(env("STATE_DIR", "/var/lib/weather"))
    status = StatusFile(state_dir / "nas-status.json")
    label = "NAS export"
    if env("NAS_ENABLED", "0") != "1":
        log.info("NAS export is off; turn it on with 'sudo weatherctl exports'")
        return
    root = Path(env("NAS_PATH", "/mnt/weathernas"))
    subdir = env("NAS_SUBDIR") or socket.gethostname()
    if not SUBDIR_RE.match(subdir):
        log.error("NAS_SUBDIR may only contain letters, digits, '.', '_' and '-'")
        raise SystemExit(2)
    try:
        keep = max(0, min(int(env("NAS_KEEP_BACKUPS", "14")), 3650))
    except ValueError:
        keep = 14
    state_path = state_dir / "nas-export-state.json"
    state = StatusFile.read(state_path)
    started = time.monotonic()
    try:
        check_target(root)
        summary = run(Path(env("DB_PATH", "/var/lib/weather/weather.db")), root, subdir, state, keep,
                      do_csv=env("NAS_CSV", "1") == "1", do_backup=env("NAS_BACKUP", "1") == "1")
    except (NasError, OSError, sqlite3.Error) as e:
        msg = str(e) if isinstance(e, NasError) else f"{type(e).__name__}: {e}"
        log.error("%s", msg)
        status.record("nas", label, False, msg)
        raise SystemExit(1)
    finally:
        from ..auth import _write_private
        _write_private(state_path, json.dumps(state).encode())
    parts = [f"{summary['csv_days']} day file(s)"]
    if summary["backup"]:
        parts.append(f"backup {summary['backup']}")
    msg = f"wrote {', '.join(parts)} to {root / subdir} in {time.monotonic() - started:.1f}s"
    log.info("%s", msg)
    status.record("nas", label, True, msg)
    status.data["targets"]["nas"]["path"] = str(root / subdir)
    status.save()


if __name__ == "__main__":
    main()
