"""weather-admin: maintenance commands run by weatherctl (as the weather user)."""
from __future__ import annotations

import argparse
import getpass
import os
import sqlite3
import sys
from pathlib import Path

from .auth import AuthStore, validate_password, validate_username


def _read_new_password() -> str:
    # Allows the installer to pass a password without putting it on the
    # command line (where other users could see it in the process list).
    if not sys.stdin.isatty():
        return sys.stdin.readline().rstrip("\n")
    while True:
        pw = getpass.getpass("New dashboard password (12+ characters): ")
        err = validate_password(pw)
        if err:
            print(err)
            continue
        if getpass.getpass("Repeat password: ") != pw:
            print("Passwords don't match.")
            continue
        return pw


def cmd_set_password(args) -> int:
    err = validate_username(args.username)
    if err:
        print(err, file=sys.stderr)
        return 2
    pw = _read_new_password()
    err = validate_password(pw)
    if err:
        print(err, file=sys.stderr)
        return 2
    AuthStore(Path(args.state_dir)).set(args.username, pw)
    print(f"Dashboard login set for '{args.username}'. Existing sessions are signed out.")
    return 0


def cmd_backup(args) -> int:
    src = sqlite3.connect(f"file:{args.db}?mode=ro", uri=True)
    old = os.umask(0o077)
    try:
        dst = sqlite3.connect(args.dest)
        with dst:
            src.backup(dst)
        dst.close()
    finally:
        os.umask(old)
        src.close()
    print(f"Backed up {args.db} to {args.dest}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(prog="weather-admin")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("set-password", help="set the dashboard username and password")
    p.add_argument("username")
    p.add_argument("--state-dir", default=os.environ.get("STATE_DIR", "/var/lib/weather"))
    p.set_defaults(func=cmd_set_password)
    b = sub.add_parser("backup", help="copy the database safely while running")
    b.add_argument("dest")
    b.add_argument("--db", default=os.environ.get("DB_PATH", "/var/lib/weather/weather.db"))
    b.set_defaults(func=cmd_backup)
    args = ap.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
