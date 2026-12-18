"""How the indoor display reaches the station's MQTT broker, editable on the web page.

The installer's values (MQTT_* in /etc/weather/weather.conf and the mqtt_password
credential) are the starting point. Anything saved on the settings page goes to
STATE_DIR, owner-only, and overrides them:

  display_connection.json    host, port, TLS, username, topic, which CA to trust
  display_ca.crt             a CA certificate pasted on the page (PEM)
  display_mqtt_password      the password, if one was typed on the page

The display watches these files and reconnects by itself, so no restart (and no
root access for the web page) is needed. Reset deletes all three.
"""
from __future__ import annotations

import json
import os
import re
import ssl
from pathlib import Path

from .auth import _write_private
from .config import TOPIC_RE, MqttConfig, read_credential

FILE = "display_connection.json"
CA_FILE = "display_ca.crt"
PW_FILE = "display_mqtt_password"
HOST_RE = re.compile(r"^[A-Za-z0-9.:\-]{1,253}$")
USER_RE = re.compile(r"^[A-Za-z0-9_.@\-]{0,64}$")
CA_CHOICES = ("installer", "uploaded", "system")
PEM_MAX = 12_000


def check_pem(pem: str) -> str | None:
    """None if the text is a usable CA certificate (PEM), otherwise the problem."""
    if len(pem) > PEM_MAX:
        return "The certificate is too long."
    if "-----BEGIN CERTIFICATE-----" not in pem:
        return "Paste a certificate in PEM form (it starts with -----BEGIN CERTIFICATE-----)."
    if "PRIVATE KEY" in pem:
        return "That's a private key. Paste the CA certificate (ca.crt) instead."
    try:
        ssl.create_default_context(cadata=pem)
    except (ssl.SSLError, ValueError):
        return "That certificate couldn't be read."
    return None


class ConnectionStore:
    def __init__(self, state_dir: Path, env=os.environ, overrides: bool = True):
        """overrides=False ignores anything saved on the page and uses only the
        installer's values: for a Lite station's own display, whose page has no
        connection settings (files left from when the Pi was display-only would
        otherwise keep it pointed at the old station, with no way to reset them)."""
        self.dir = Path(state_dir)
        self.env = env
        self.overrides = overrides

    @property
    def paths(self) -> tuple[Path, Path, Path]:
        return self.dir / FILE, self.dir / CA_FILE, self.dir / PW_FILE

    def version(self) -> tuple:
        """Changes whenever any of the files does (for the display's reconnect check)."""
        out = []
        if not self.overrides:
            return ()
        for p in self.paths:
            try:
                st = p.stat()
                out.append((st.st_mtime_ns, st.st_size))
            except FileNotFoundError:
                out.append(None)
        return tuple(out)

    def overridden(self) -> bool:
        return self.overrides and any(p.exists() for p in self.paths)

    def _saved(self) -> dict:
        if not self.overrides:
            return {}
        try:
            raw = json.loads(self.paths[0].read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return raw if isinstance(raw, dict) else {}

    def settings(self) -> dict:
        """Current values for the form (never the password itself)."""
        env, saved = self.env, self._saved()
        tls_env = env.get("MQTT_TLS", "1").strip().lower() in ("1", "true", "yes", "on")
        out = {
            "host": env.get("MQTT_HOST", "").strip(),
            "tls": tls_env,
            "port": None,
            "username": env.get("MQTT_USERNAME", "").strip(),
            "topic": env.get("MQTT_TOPIC", "weather/outdoor").strip() or "weather/outdoor",
            "ca": "installer" if env.get("MQTT_CA_FILE", "").strip() else "system",
        }
        try:
            out["port"] = int(env.get("MQTT_PORT", ""))
        except ValueError:
            pass
        clean, _ = self.validate(saved)
        out.update(clean)
        if out["port"] is None:
            out["port"] = 8883 if out["tls"] else 1883
        if out["ca"] == "uploaded" and not self.paths[1].is_file():
            out["ca"] = "system"
        if out["ca"] == "installer" and not env.get("MQTT_CA_FILE", "").strip():
            out["ca"] = "system"
        out["has_password"] = bool(self._password())
        out["installer_ca"] = env.get("MQTT_CA_FILE", "").strip()
        return out

    def _password(self) -> str:
        if not self.overrides:
            return read_credential("mqtt_password")
        try:
            return self.paths[2].read_text(encoding="utf-8").strip()
        except OSError:
            return read_credential("mqtt_password")

    def load(self) -> MqttConfig:
        s = self.settings()
        ca = {"installer": s["installer_ca"], "uploaded": str(self.paths[1]), "system": ""}[s["ca"]]
        return MqttConfig(enabled=bool(s["host"]), host=s["host"], port=s["port"], tls=s["tls"],
                          ca_file=ca, username=s["username"], password=self._password(),
                          topic=s["topic"])

    @staticmethod
    def validate(raw: dict) -> tuple[dict, list[str]]:
        clean, errors = {}, []
        host = raw.get("host")
        if host is not None:
            host = str(host).strip()
            if host and not HOST_RE.match(host):
                errors.append("host")
            else:
                clean["host"] = host
        if "tls" in raw:
            v = raw["tls"]
            clean["tls"] = v.lower() in ("1", "on", "true", "yes") if isinstance(v, str) else bool(v)
        if raw.get("port") not in (None, ""):
            try:
                port = int(str(raw["port"]).strip())
                if not 1 <= port <= 65535:
                    raise ValueError
                clean["port"] = port
            except (TypeError, ValueError):
                errors.append("port")
        if "username" in raw:
            user = str(raw["username"]).strip()
            if USER_RE.match(user):
                clean["username"] = user
            else:
                errors.append("username")
        if "topic" in raw:
            topic = str(raw["topic"]).strip()
            if TOPIC_RE.match(topic) and "#" not in topic and "+" not in topic:
                clean["topic"] = topic
            else:
                errors.append("topic")
        if "ca" in raw:
            if raw["ca"] in CA_CHOICES:
                clean["ca"] = raw["ca"]
            else:
                errors.append("ca")
        return clean, errors

    def save(self, raw: dict, ca_pem: str = "", password: str = "") -> list[str]:
        """Validate and save. Blank password or certificate keeps the current one.
        Returns a list of messages; nothing is saved if there are any."""
        clean, bad = self.validate(raw)
        msgs = [f"Check the {name}." for name in bad]
        pem = ca_pem.strip()
        if pem:
            problem = check_pem(pem)
            if problem:
                msgs.append(problem)
        if clean.get("ca") == "uploaded" and not pem and not self.paths[1].is_file():
            msgs.append("Paste the station's CA certificate to use it.")
        if password and (len(password) > 256 or not password.isprintable()):
            msgs.append("The password has characters that can't be used.")
        if msgs:
            return msgs
        self.dir.mkdir(parents=True, exist_ok=True)
        if pem:
            _write_private(self.paths[1], (pem + "\n").encode())
        if password:
            _write_private(self.paths[2], password.encode())
        _write_private(self.paths[0], json.dumps(clean, indent=1, sort_keys=True).encode())
        return []

    def reset(self) -> None:
        for p in self.paths:
            try:
                p.unlink()
            except FileNotFoundError:
                pass
