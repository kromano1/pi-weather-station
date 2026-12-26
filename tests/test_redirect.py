"""http:// to https://: the redirect program, and how the installer sets it up."""
import http.client
import re
import socket
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from weatherstation import redirect

ROOT = Path(__file__).resolve().parent.parent
INSTALL = (ROOT / "install.sh").read_text()


@pytest.mark.parametrize("host, path, port, expected", [
    ("weather.local", "/", 443, "https://weather.local/"),
    ("weather.local", "/", 8443, "https://weather.local:8443/"),
    ("weather.local:80", "/display?x=1&y=a%20b", 443, "https://weather.local/display?x=1&y=a%20b"),
    ("192.168.1.20", "/api/history?range=24h", 443, "https://192.168.1.20/api/history?range=24h"),
    ("[fe80::1]:80", "/", 8443, "https://[fe80::1]:8443/"),
    # Not a plain host name: this Pi's own address instead
    (None, "/", 443, "https://10.0.0.5/"),
    ("", "/", 443, "https://10.0.0.5/"),
    ("user@evil.example", "/", 443, "https://10.0.0.5/"),
    ("evil.example/x", "/", 443, "https://10.0.0.5/"),
    ("weather.local\r\nSet-Cookie: a=b", "/", 443, "https://10.0.0.5/"),
    # The path can't leave the host or end the header
    ("w", "http://evil.example/", 443, "https://w/"),
    ("w", "@evil.example/", 443, "https://w/"),
    ("w", "//evil.example/", 443, "https://w//evil.example/"),
    ("w", "/a\r\nX: y", 443, "https://w/a%0D%0AX:%20y"),
    ("w", '/<b>"\xc3\xa9', 443, "https://w/%3Cb%3E%22%C3%A9"),
])
def test_target(host, path, port, expected):
    assert redirect.target(host, path, port, "10.0.0.5") == expected


@pytest.mark.parametrize("value, port", [
    ("443", 443), ("8443", 8443), (None, 443), ("", 443), ("x", 443), ("0", 443), ("70000", 443)])
def test_https_port(value, port):
    assert redirect.https_port(value) == port


@pytest.fixture
def server():
    """A redirect on a socket that is already open, as systemd hands it over."""
    made = []

    def start(port=443, idle=redirect.IDLE):
        sock = socket.create_server(("127.0.0.1", 0))
        srv = redirect.Server(sock, port, idle)
        thread = threading.Thread(target=srv.serve_forever, daemon=True)
        thread.start()
        made.append((srv, thread))
        return sock.getsockname()[1], thread

    yield start
    for srv, thread in made:
        if thread.is_alive():
            srv.shutdown()
        srv.server_close()


def ask(port, method="GET", path="/", host="weather.local"):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    conn.request(method, path, headers={"Host": host})
    r = conn.getresponse()
    return r.status, r.getheader("Location"), r.getheader("Cache-Control"), r.read()


def test_browser_is_sent_to_https(server):
    port, _ = server(8443)
    # 302, not 301: a browser would remember a permanent one after the port is changed
    assert ask(port, path="/login?next=/") == (302, "https://weather.local:8443/login?next=/", "no-store", b"")
    assert ask(port, "HEAD")[:2] == (302, "https://weather.local:8443/")
    assert ask(port, "POST")[0] == 501       # a password sent over http:// is never passed on


def test_bad_clients_do_not_stop_it(server, capfd):
    port, _ = server()
    for junk in (b"", b"\x16\x03\x01\x02\x00", b"GET\r\n\r\n", b"GET / HTTP/1.1\r\nHost"):
        with socket.create_connection(("127.0.0.1", port), timeout=5) as s:
            s.sendall(junk)
    silent = socket.create_connection(("127.0.0.1", port), timeout=5)    # says nothing, holds on
    assert ask(port)[0] == 302
    silent.close()
    assert "Traceback" not in capfd.readouterr().err


def test_stops_when_quiet(server):
    port, thread = server(idle=1)
    assert ask(port)[0] == 302
    thread.join(8)
    assert not thread.is_alive()


def test_only_started_by_systemd(monkeypatch, capsys):
    monkeypatch.delenv("LISTEN_FDS", raising=False)
    monkeypatch.delenv("LISTEN_PID", raising=False)
    assert redirect.main() == 2
    assert "systemd" in capsys.readouterr().err


def test_as_systemd_starts_it():
    """The whole program, given an open socket as file descriptor 3."""
    sock = socket.create_server(("127.0.0.1", 0))
    code = ("import os, sys; os.dup2(int(sys.argv[1]), 3); os.environ['LISTEN_PID'] = str(os.getpid()); "
            "from weatherstation.redirect import main; sys.exit(main())")
    proc = subprocess.Popen([sys.executable, "-c", code, str(sock.fileno())], pass_fds=[sock.fileno()],
                            env={"PYTHONPATH": str(ROOT / "src"), "LISTEN_FDS": "1", "WEB_PORT": "8443"})
    try:
        assert ask(sock.getsockname()[1])[:2] == (302, "https://weather.local:8443/")
    finally:
        proc.kill()
        proc.wait()
        sock.close()


# --- the installer ---

def function(name):
    m = re.search(rf"^{name}\(\) \{{\n.*?^\}}\n", INSTALL, re.S | re.M)
    assert m, name
    return m.group(0)


OLD = re.search(r"^old\(\) .*$", INSTALL, re.M).group(0)


def run(tmp_path, conf="", port=443, bind="0.0.0.0", taken=False, call="setup_redirect", ufw=""):
    """setup_redirect or open_redirect_port with stand-ins for systemctl, ss and ufw."""
    calls = tmp_path / "calls"
    calls.write_text("")
    script = f"""set -Eeuo pipefail
declare -A OLD=({conf})
WEB_PORT={port} WEB_BIND={bind} SRC_DIR=/src
info() {{ echo "info: $*"; }}
warn() {{ echo "warn: $*"; }}
install() {{ :; }}
hostname() {{ echo weather; }}
ss() {{ echo 'LISTEN 0 511 0.0.0.0:80 0.0.0.0:* users:(("nginx",pid=812,fd=6))'; }}
systemctl() {{
  echo "systemctl $*" >> {calls}
  case "$*" in is-active*) {'return 3' if taken else 'return 0'} ;; esac    # enable --now returns 0 either way
}}
ufw() {{ if [[ $1 == status ]]; then printf '%b' '{ufw}'; else echo "ufw $*" >> {calls}; fi; }}
{OLD}
{function('web_url')}{function('redirect_wanted')}{function('setup_redirect')}{function('open_redirect_port')}
{call}
"""
    r = subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=20)
    assert r.returncode == 0, r.stderr
    return r.stdout, calls.read_text()


ON = "systemctl enable --now weather-redirect.socket"


def test_new_installs_use_443_and_redirect(tmp_path):
    assert 'ask WEB_PORT "HTTPS port" "$(old WEB_PORT 443)" "$RE_PORT"' in INSTALL
    assert INSTALL.count('echo "HTTP_REDIRECT=$(old HTTP_REDIRECT 1)"') == 2     # station and display
    out, calls = run(tmp_path)
    assert ON in calls and "lead to the HTTPS page" in out


@pytest.mark.parametrize("args", [
    {"conf": "[HTTP_REDIRECT]=0"},       # turned off by hand
    {"bind": "127.0.0.1"},               # behind a reverse proxy, which has port 80 itself
    {"port": 80},
])
def test_not_wanted(tmp_path, args):
    out, calls = run(tmp_path, **args)
    assert ON not in calls and out == ""
    assert "systemctl disable --now weather-redirect.socket" in calls     # an earlier one is stopped


def test_port_80_already_used(tmp_path):
    out, calls = run(tmp_path, port=8443, taken=True)
    assert "warn: Port 80 is used by nginx" in out and "https://weather.local:8443" in out
    assert calls.rstrip().splitlines()[-2:] == ["systemctl disable weather-redirect.socket",
                                                "systemctl reset-failed weather-redirect.socket"]


UFW = ("Status: active\\n\\n22/tcp  ALLOW  Anywhere\\n8443/tcp  ALLOW  192.168.1.0/24\\n"
       "8443/tcp  ALLOW  10.0.0.0/8\\n18443/tcp  ALLOW  172.16.0.0/12\\n8443/tcp (v6)  ALLOW  Anywhere (v6)\\n")


def test_firewall_follows_the_https_port(tmp_path):
    _, calls = run(tmp_path, port=8443, call="open_redirect_port", ufw=UFW)
    assert [c for c in calls.splitlines() if c.startswith("ufw")] == [
        "ufw allow from 10.0.0.0/8 to any port 80 proto tcp",
        "ufw allow from 192.168.1.0/24 to any port 80 proto tcp"]
    _, calls = run(tmp_path, port=443, call="open_redirect_port", ufw="Status: active\\n443/tcp  ALLOW  Anywhere\\n")
    assert "ufw allow from any to any port 80 proto tcp" in calls


def test_firewall_left_alone(tmp_path):
    # Off, or port 80 belongs to another program
    assert "ufw allow" not in run(tmp_path, port=8443, call="open_redirect_port", ufw="Status: inactive\\n")[1]
    assert "ufw allow" not in run(tmp_path, port=8443, call="open_redirect_port", ufw=UFW, taken=True)[1]


def test_upgrade_and_uninstall_know_about_it():
    upgrade = function("upgrade")
    assert "WEB_BIND=$(old WEB_BIND" in upgrade and "open_redirect_port" in upgrade
    assert upgrade.index("install_units") < upgrade.index("open_redirect_port")
    assert "  setup_redirect\n" in function("install_units")
    ctl = (ROOT / "weatherctl").read_text()
    assert re.search(r"for u in [^;]*weather-redirect\.socket weather-redirect ", ctl.replace("\\\n", ""))


def test_service_is_boxed_in():
    unit = (ROOT / "systemd" / "weather-redirect.service").read_text()
    for line in ("DynamicUser=yes", "PrivateNetwork=yes", "CapabilityBoundingSet=", "ProtectSystem=strict"):
        assert f"\n{line}\n" in unit
    assert "LoadCredential" not in unit and "StateDirectory" not in unit
