"""The setup file for a Lite node (pico-setup.json), downloaded from the web page.

It carries everything the Pico needs to reach this station: address, port, login,
topic and the broker's CA certificate. Uploading it on the Pico's own Upload page
fills in config.py and writes ca.py, so there's nothing to copy by hand.

The Lite password reaches the web service through systemd's LoadCredential= (a
drop-in the installer adds on a Lite station), like the other secrets.
"""
from __future__ import annotations

import ipaddress
import json
import os
import re
import socket
from pathlib import Path

from .config import TOPIC_RE, read_credential

FILENAME = "pico-setup.json"
FORMAT = 1
PEM_RE = re.compile(r"-----BEGIN CERTIFICATE-----\n[A-Za-z0-9+/=\n]+-----END CERTIFICATE-----\n?\Z")
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{0,62}\Z")


class LiteSetupError(Exception):
    """Why the setup file can't be made (shown on the page)."""


def _ipv4(text: str) -> str:
    """text if it's a usable IPv4 address, else ''."""
    try:
        ip = ipaddress.IPv4Address(text)
    except ValueError:
        return ""
    return "" if ip.is_loopback or ip.is_unspecified else str(ip)


def primary_ip() -> str:
    """This Pi's LAN address (the one its default route uses). Sends nothing."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))
            return _ipv4(s.getsockname()[0])
    except OSError:
        return ""


def station_host(request_host: str = "") -> str:
    """The address the Pico should use. The Pico has no mDNS, so an IP address: the one
    the browser reached this page at, if it used one, else this Pi's LAN address."""
    host = request_host.rsplit(":", 1)[0] if request_host.count(":") == 1 else request_host
    return _ipv4(host) or primary_ip()


def build(request_host: str = "", env=os.environ, tls_dir: Path | None = None,
          password: str | None = None, hostname: str | None = None) -> dict:
    if env.get("SENSOR_SOURCE", "local").strip() != "lite":
        raise LiteSetupError("this station isn't set up for a Lite node")
    password = read_credential("lite_password") if password is None else password
    if not password:
        raise LiteSetupError("the Lite node's MQTT password isn't available to the web page. "
                             "Run sudo ./install.sh --upgrade from this version, or use sudo weatherctl lite")
    tls_dir = Path(tls_dir or env.get("WEATHER_TLS_DIR", "/etc/weather/tls"))
    try:
        ca = (tls_dir / "ca.crt").read_text(encoding="ascii").replace("\r\n", "\n")
    except (OSError, UnicodeError):
        raise LiteSetupError("no local certificate authority (with your own certificate, "
                             "put its CA in ca.py by hand)") from None
    if not PEM_RE.match(ca):
        raise LiteSetupError("the CA certificate isn't a single PEM certificate")
    host = station_host(request_host)
    if not host:
        raise LiteSetupError("couldn't work out this Pi's IP address")
    topic = env.get("MQTT_TOPIC", "weather/outdoor").strip().rstrip("/") + "/lite"
    if not TOPIC_RE.match(topic):
        raise LiteSetupError("the station's MQTT topic isn't valid")
    # The certificate always names this Pi's hostname; the IP in it can go stale if the
    # router hands out a new address, so the Pico checks the name instead.
    name = (hostname or socket.gethostname()).split(".")[0]
    return {
        "format": FORMAT,
        "MQTT_HOST": host,
        "MQTT_PORT": 8883,
        "MQTT_USER": "lite",
        "MQTT_PASSWORD": password,
        "MQTT_TOPIC": topic,
        "MQTT_SERVER_NAME": name if NAME_RE.match(name) else None,
        "CA": ca if ca.endswith("\n") else ca + "\n",
    }


def dumps(setup: dict) -> str:
    return json.dumps(setup, indent=1) + "\n"
