"""weather-uploader: send the latest reading to every enabled target.

Runs separately from the sensor service, so a slow or failing website can
never delay sensor readings. Opens the database read-only. Each target has
its own interval; after a failure it backs off (up to 8x its interval).
"""
from __future__ import annotations

import argparse
import logging
import signal
import time
from pathlib import Path

from .. import db
from .common import StatusFile, env, load_secrets
from .targets import ALL_TARGETS, Target

log = logging.getLogger("weather-uploader")
TICK = 10


def build_targets(secrets: dict[str, str]) -> tuple[list[Target], dict[str, str]]:
    """Enabled targets, plus {name: message} for those whose settings are wrong."""
    targets, errors = [], {}
    for cls in ALL_TARGETS:
        if not cls.enabled():
            continue
        try:
            targets.append(cls(secrets))
        except ValueError as e:      # ConfigError, or a number that isn't one
            errors[cls.name] = f"{cls.label}: {e}"
    return targets, errors


def attempt(target: Target, rec: dict, ts: int, status: StatusFile) -> bool:
    try:
        ok, msg = target.send(rec, ts)
    except OSError as e:  # network problems; never includes the URL or key
        ok, msg = False, f"network error: {e}"
    except Exception as e:  # noqa: BLE001 - one bad target must not stop the others
        log.exception("%s: unexpected error", target.label)
        ok, msg = False, f"unexpected error: {type(e).__name__}"
    status.record(target.name, target.label, ok, msg)
    (log.info if ok else log.warning)("%s: %s", target.label, msg)
    return ok


def main() -> None:
    ap = argparse.ArgumentParser(description="Upload weather readings to other services.")
    ap.add_argument("--once", action="store_true", help="send the latest reading to every target and exit")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    db_path = Path(env("DB_PATH", "/var/lib/weather/weather.db"))
    state_dir = Path(env("STATE_DIR", "/var/lib/weather"))
    status = StatusFile(state_dir / "exports-status.json")

    targets, errors = build_targets(load_secrets())
    for err in errors.values():
        log.error("not enabled - %s", err)
    status.set_enabled({t.name: t.label for t in targets})
    status.data["config_errors"] = errors
    status.save()

    if not targets:
        log.info("no exports enabled; configure them with 'sudo weatherctl exports'")
        if args.once:
            raise SystemExit(1 if errors else 0)
        # Stay idle instead of exiting, so systemd doesn't restart us in a loop.
        signal.sigwait({signal.SIGTERM, signal.SIGINT})
        return

    log.info("exporting to: %s", ", ".join(t.label for t in targets))
    if args.once:
        conn = db.connect(db_path, readonly=True)
        rec = db.latest(conn)
        conn.close()
        if rec is None:
            log.error("no readings in the database yet")
            raise SystemExit(1)
        ts = rec.pop("ts")
        results = [attempt(t, rec, ts, status) for t in targets]
        raise SystemExit(0 if all(results) and not errors else 1)

    running = True

    def stop(*_):
        nonlocal running
        running = False

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)

    last_sent_ts = {t.name: 0 for t in targets}
    next_try = {t.name: 0.0 for t in targets}
    failures = {t.name: 0 for t in targets}
    while running:
        now = time.time()
        due = [t for t in targets if now >= next_try[t.name]]
        if due:
            try:
                conn = db.connect(db_path, readonly=True)
                try:
                    rec = db.latest(conn)
                finally:
                    conn.close()
            except Exception as e:  # noqa: BLE001 - database may not exist yet
                log.warning("can't read the database: %s", e)
                rec = None
            if rec is not None:
                ts = rec.pop("ts")
                for t in due:
                    if t.needs_new_reading and ts <= last_sent_ts[t.name]:
                        next_try[t.name] = now + TICK  # wait for a new reading
                        continue
                    if attempt(t, rec, ts, status):
                        failures[t.name] = 0
                        last_sent_ts[t.name] = ts
                        next_try[t.name] = now + t.interval
                    else:
                        failures[t.name] += 1
                        backoff = min(2 ** (failures[t.name] - 1), 8)
                        next_try[t.name] = now + t.interval * backoff
        for _ in range(TICK):
            if not running:
                break
            time.sleep(1)
    log.info("stopped")


if __name__ == "__main__":
    main()
