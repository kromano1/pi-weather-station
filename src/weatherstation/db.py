"""SQLite storage for readings.

The publisher writes; the web dashboard reads. WAL mode lets both run at
once. All SQL uses bound parameters; the only interpolated values are column
names and bucket sizes taken from fixed lists in this module.
"""
from __future__ import annotations

import sqlite3
import time
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS readings (
    ts              INTEGER PRIMARY KEY,
    temp_c          REAL,
    humidity        REAL,
    pressure_hpa    REAL,
    pressure_sl_hpa REAL,
    gas_ohms        REAL,
    wind_ms         REAL,
    gust_ms         REAL,
    cpu_temp_c      REAL,
    throttled       INTEGER,
    battery_v       REAL,
    battery_pct     REAL
);
"""

# Columns added after the first release, created on older databases at startup.
MIGRATIONS = {"battery_v": "REAL", "battery_pct": "REAL"}

FIELDS = ("temp_c", "humidity", "pressure_hpa", "pressure_sl_hpa", "gas_ohms",
          "wind_ms", "gust_ms", "cpu_temp_c", "throttled", "battery_v", "battery_pct")

# Range name -> (seconds covered, bucket size in seconds)
RANGES = {
    "6h": (6 * 3600, 60),
    "24h": (24 * 3600, 300),
    "7d": (7 * 86400, 1800),
    "30d": (30 * 86400, 7200),
    "1y": (365 * 86400, 86400),
}


def connect(path: Path, readonly: bool = False) -> sqlite3.Connection:
    if readonly:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=10)
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(path, timeout=10)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.executescript(SCHEMA)
        have = {r[1] for r in conn.execute("PRAGMA table_info(readings)")}
        for col, kind in MIGRATIONS.items():
            if col not in have:
                conn.execute(f"ALTER TABLE readings ADD COLUMN {col} {kind}")
        conn.commit()
    conn.row_factory = sqlite3.Row
    return conn


def insert(conn: sqlite3.Connection, ts: int, values: dict) -> None:
    cols = ", ".join(("ts",) + FIELDS)
    marks = ", ".join("?" for _ in range(len(FIELDS) + 1))
    conn.execute(f"INSERT OR REPLACE INTO readings ({cols}) VALUES ({marks})",
                 [ts] + [values.get(f) for f in FIELDS])
    conn.commit()


def prune(conn: sqlite3.Connection, retention_days: int) -> int:
    cutoff = int(time.time()) - retention_days * 86400
    cur = conn.execute("DELETE FROM readings WHERE ts < ?", (cutoff,))
    conn.commit()
    return cur.rowcount


def latest(conn: sqlite3.Connection) -> dict | None:
    row = conn.execute("SELECT * FROM readings ORDER BY ts DESC LIMIT 1").fetchone()
    return dict(row) if row else None


def value_at_or_before(conn: sqlite3.Connection, ts: int, field: str):
    if field not in FIELDS:
        raise ValueError(field)
    row = conn.execute(
        f"SELECT {field} FROM readings WHERE ts <= ? AND {field} IS NOT NULL "
        "ORDER BY ts DESC LIMIT 1", (ts,)).fetchone()
    return row[0] if row else None


def pressure_trend_3h(conn: sqlite3.Connection, cur: dict) -> float | None:
    """Sea-level pressure change over the last 3 hours, or None without a reading from then.

    Uses the newest reading between 3.5 and 3 hours old, so a gap in the data
    can't turn into a bogus trend against something from days ago.
    """
    if not cur or cur.get("pressure_sl_hpa") is None:
        return None
    row = conn.execute(
        "SELECT pressure_sl_hpa FROM readings WHERE ts <= ? AND ts >= ? AND pressure_sl_hpa IS NOT NULL "
        "ORDER BY ts DESC LIMIT 1", (cur["ts"] - 3 * 3600, cur["ts"] - int(3.5 * 3600))).fetchone()
    return None if row is None else round(cur["pressure_sl_hpa"] - row[0], 1)


def summary_since(conn: sqlite3.Connection, since: int) -> dict:
    row = conn.execute(
        "SELECT MIN(temp_c) AS temp_min, MAX(temp_c) AS temp_max, "
        "MAX(gust_ms) AS gust_max, MIN(humidity) AS hum_min, MAX(humidity) AS hum_max "
        "FROM readings WHERE ts >= ?", (since,)).fetchone()
    return dict(row)


def history(conn: sqlite3.Connection, range_name: str, now: int | None = None) -> dict:
    if range_name not in RANGES:
        raise ValueError(range_name)
    span, bucket = RANGES[range_name]
    now = int(time.time()) if now is None else now
    since = now - span
    rows = conn.execute(
        f"SELECT (ts / {bucket}) * {bucket} AS t, "
        "AVG(temp_c) AS temp_c, MIN(temp_c) AS temp_min, MAX(temp_c) AS temp_max, "
        "AVG(humidity) AS humidity, AVG(pressure_sl_hpa) AS pressure_sl_hpa, "
        "AVG(wind_ms) AS wind_ms, MAX(gust_ms) AS gust_ms, AVG(gas_ohms) AS gas_ohms, "
        "AVG(cpu_temp_c) AS cpu_temp_c, AVG(battery_v) AS battery_v, AVG(battery_pct) AS battery_pct "
        "FROM readings WHERE ts >= ? GROUP BY t ORDER BY t", (since,)).fetchall()
    keys = ("t", "temp_c", "temp_min", "temp_max", "humidity", "pressure_sl_hpa",
            "wind_ms", "gust_ms", "gas_ohms", "cpu_temp_c", "battery_v", "battery_pct")
    out = {k: [] for k in keys}
    for r in rows:
        for k in keys:
            v = r[k]
            out[k].append(round(v, 2) if isinstance(v, float) else v)
    out["bucket_seconds"] = bucket
    return out


def export_rows(conn: sqlite3.Connection, since: int):
    cols = ", ".join(("ts",) + FIELDS)
    return conn.execute(f"SELECT {cols} FROM readings WHERE ts >= ? ORDER BY ts",
                        (since,))
