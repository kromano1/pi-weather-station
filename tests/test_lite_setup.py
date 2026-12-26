"""pico-setup.json: made on the station's Display page, uploaded on the Pico's own page."""
import importlib
import json
import sys
import types
from pathlib import Path
from urllib.parse import urlencode

import pytest

from weatherstation import lite_setup
from weatherstation.config import WebConfig
from weatherstation.web import create_app

from conftest import PASSWORD, csrf_from, https_client
from test_webui import FIRMWARE, request

CA = ("-----BEGIN CERTIFICATE-----\nMIIBszCCAVmgAwIBAgIUQ2Ff\nAbCd+/xyz=\n"
      "-----END CERTIFICATE-----\n")
LITE = {"SENSOR_SOURCE": "lite", "MQTT_TOPIC": "weather/outdoor"}


@pytest.fixture(autouse=True)
def no_dns(monkeypatch):
    """No real DNS lookups: by default the network's DNS doesn't know this Pi."""
    monkeypatch.setattr(lite_setup, "station_name", lambda ip, hostname: "")


@pytest.fixture
def tls(tmp_path):
    d = tmp_path / "tls"
    d.mkdir()
    (d / "ca.crt").write_text(CA)
    return d


def test_build_has_everything_the_pico_needs(tls):
    s = lite_setup.build("10.1.50.20:8443", env=LITE, tls_dir=tls, password="pw-123", hostname="zero.lan")
    assert s == {"format": 1, "MQTT_HOST": "10.1.50.20", "MQTT_FALLBACK": None, "MQTT_DOMAIN": None, "MQTT_PORT": 8883, "MQTT_USER": "lite",
                 "MQTT_PASSWORD": "pw-123", "MQTT_TOPIC": "weather/outdoor/lite",
                 "MQTT_SERVER_NAME": "zero", "CA": CA}


def test_build_uses_the_lan_address_when_reached_by_name(tls, monkeypatch):
    monkeypatch.setattr(lite_setup, "primary_ip", lambda: "192.168.1.9")
    for host in ("raspi-weather-display-01.local:8443", "127.0.0.1:8443", "[::1]:8443"):
        assert lite_setup.build(host, env=LITE, tls_dir=tls, password="p", hostname="z")["MQTT_HOST"] == "192.168.1.9"


@pytest.mark.parametrize("env,password,ca,words", [
    ({"SENSOR_SOURCE": "local"}, "p", CA, "isn't set up for a Lite node"),
    (LITE, "", CA, "password isn't available"),
    (LITE, "p", None, "no local certificate authority"),
    (LITE, "p", CA + CA, "single PEM"),
])
def test_build_explains_what_is_missing(tmp_path, env, password, ca, words):
    if ca:
        (tmp_path / "ca.crt").write_text(ca)
    with pytest.raises(lite_setup.LiteSetupError, match=words):
        lite_setup.build("10.0.0.2", env=env, tls_dir=tmp_path, password=password, hostname="z")


@pytest.fixture
def lite_station(tmp_path, tls, monkeypatch):
    for k, v in LITE.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("WEATHER_TLS_DIR", str(tls))
    creds = tmp_path / "creds"
    creds.mkdir()
    (creds / "lite_password").write_text("lite-secret-pw\n")
    monkeypatch.setenv("CREDENTIALS_DIRECTORY", str(creds))
    monkeypatch.setenv("PICO_FIRMWARE_DIR", str(tmp_path / "fw"))
    from weatherstation.auth import AuthStore
    AuthStore(tmp_path).set("admin", PASSWORD)
    cfg = WebConfig(db_path=tmp_path / "weather.db", state_dir=tmp_path, units="metric",
                    session_hours=12, station_name="T", display_mode="local")
    c = https_client(create_app(cfg, testing=True))
    token = csrf_from(c.get("/login").get_data(as_text=True))
    c.post("/login", data={"csrf": token, "username": "admin", "password": PASSWORD})
    return c


def test_display_page_downloads_the_setup_file(lite_station, monkeypatch):
    monkeypatch.setattr(lite_setup, "primary_ip", lambda: "10.1.50.20")   # reached as "localhost"
    page = lite_station.get("/settings/pico").get_data(as_text=True)
    assert "Download pico-setup.json" in page
    assert lite_station.post("/display/pico-setup", data={"csrf": "wrong"}).status_code == 400
    r = lite_station.post("/display/pico-setup", data={"csrf": csrf_from(page)})
    assert r.status_code == 200 and "pico-setup.json" in r.headers["Content-Disposition"]
    assert r.headers["Cache-Control"] == "no-store"
    s = json.loads(r.get_data(as_text=True))
    assert s["MQTT_PASSWORD"] == "lite-secret-pw" and s["MQTT_HOST"] == "10.1.50.20" and s["CA"] == CA


@pytest.fixture
def webui(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(FIRMWARE))
    monkeypatch.delitem(sys.modules, "webui", raising=False)
    monkeypatch.chdir(tmp_path)
    Path("config.py").write_text('WIFI_SSID = "home"   # 2.4 GHz\nMQTT_HOST = "old-name"\n'
                                 'MQTT_PORT = 1883\nMQTT_PASSWORD = "from weatherctl lite"\n', encoding="utf-8")
    return importlib.import_module("webui")


def upload(webui, server, name, content):
    body = urlencode({"token": server.token, "filename": name, "content": content}).encode()
    conn = request(server, "POST", "/upload", body)
    server.handle(conn)
    return conn.response.decode()


def test_pico_applies_the_station_setup_file(webui, tls):
    setup = lite_setup.build("10.1.50.20", env=LITE, tls_dir=tls, password="pw-123", hostname="zero")
    config = types.SimpleNamespace(WIFI_SSID="home", MQTT_HOST="old-name")
    server = webui.Server(config, "password", lambda: {})
    out = upload(webui, server, "pico-setup.json", lite_setup.dumps(setup))
    assert "200 OK" in out and "Saved the station settings (10.1.50.20:8883" in out
    text = Path("config.py").read_text()
    assert 'MQTT_HOST = \'10.1.50.20\'' in text and "MQTT_PORT = 8883" in text
    assert "MQTT_PASSWORD = 'pw-123'" in text and "MQTT_TOPIC = 'weather/outdoor/lite'" in text
    assert "MQTT_SERVER_NAME = 'zero'" in text and 'WIFI_SSID = "home"   # 2.4 GHz' in text
    ns = {}
    exec(Path("ca.py").read_text(), ns)
    assert ns["CA"].strip() == CA.strip() and config.MQTT_HOST == "10.1.50.20"


def test_pico_accepts_ca_py_on_its_own_and_refuses_bad_files(webui):
    server = webui.Server(types.SimpleNamespace(), "password", lambda: {})
    good = '# CA\nCA = """\n%s"""\n' % CA
    assert "Saved the certificate (ca.py)" in upload(webui, server, "ca.py", good)
    for name, content, words in [
        ("ca.py", 'CA = """\n-----BEGIN CERTIFICATE-----\n"""\nimport os"""', "a PEM certificate"),
        ("ca.py", "import os", "has no CA"),
        ("pico-setup.json", "{not json", "(it isn&#39;t JSON)"),
        ("pico-setup.json", json.dumps({"format": 2}), "format 1"),
        ("pico-setup.json", json.dumps({"format": 1, "MQTT_HOST": "x"}), "MQTT_PORT is missing"),
        ("pico-setup.json", json.dumps({"format": 1, "MQTT_HOST": "a b", "MQTT_PORT": 8883, "MQTT_USER": "lite",
                                        "MQTT_PASSWORD": "p", "MQTT_TOPIC": "t", "MQTT_SERVER_NAME": None,
                                        "CA": CA}), "MQTT_HOST: no spaces"),
        ("pico-setup.json", json.dumps({"format": 1, "MQTT_HOST": "h", "MQTT_PORT": 8883, "MQTT_USER": "lite",
                                        "MQTT_PASSWORD": "p", "MQTT_TOPIC": "t", "MQTT_SERVER_NAME": None,
                                        "CA": 'x"""'}), "a PEM certificate"),
    ]:
        out = upload(webui, server, name, content)
        assert "400 Bad Request" in out and words in out, (name, content, out[-400:])
    assert Path("ca.py").read_text() == webui.ca_py(CA)   # the good one is still there


def test_setup_file_keeps_the_pico_login_when_it_has_no_web_password(webui, tls):
    """Without WEB_PASSWORD the login is the MQTT password, which the file replaces."""
    setup = lite_setup.build("10.1.50.20", env=LITE, tls_dir=tls, password="new-mqtt-pw", hostname="zero")
    # The test client signs in as admin:password, the login this Pico has now.
    config = types.SimpleNamespace(MQTT_PASSWORD="password")
    upload(webui, webui.Server(config, "password", lambda: {}), "pico-setup.json", lite_setup.dumps(setup))
    text = Path("config.py").read_text()
    assert "WEB_PASSWORD = 'password'" in text and "MQTT_PASSWORD = 'new-mqtt-pw'" in text
    Path("config.py").write_text('WEB_PASSWORD = "my-own-login"\n')
    config2 = types.SimpleNamespace(WEB_PASSWORD="my-own-login")
    upload(webui, webui.Server(config2, "password", lambda: {}), "pico-setup.json", lite_setup.dumps(setup))
    assert 'WEB_PASSWORD = "my-own-login"' in Path("config.py").read_text()   # its own login: left alone


def test_full_station_with_a_lite_node_offers_the_setup_file(tmp_path, tls, monkeypatch):
    """No Display page on a full station whose sensors are a Lite node: the card is on Account."""
    for k, v in LITE.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("WEATHER_TLS_DIR", str(tls))
    creds = tmp_path / "creds"
    creds.mkdir()
    (creds / "lite_password").write_text("pw")
    monkeypatch.setenv("CREDENTIALS_DIRECTORY", str(creds))
    monkeypatch.setattr(lite_setup, "primary_ip", lambda: "10.1.50.5")
    from weatherstation.auth import AuthStore
    AuthStore(tmp_path).set("admin", PASSWORD)
    cfg = WebConfig(db_path=tmp_path / "weather.db", state_dir=tmp_path, units="metric",
                    session_hours=12, station_name="T", display_mode="off")
    c = https_client(create_app(cfg, testing=True))
    token = csrf_from(c.get("/login").get_data(as_text=True))
    c.post("/login", data={"csrf": token, "username": "admin", "password": PASSWORD})
    page = c.get("/settings/pico").get_data(as_text=True)
    assert "Download pico-setup.json" in page
    r = c.post("/display/pico-setup", data={"csrf": csrf_from(page)})
    assert r.status_code == 200 and json.loads(r.get_data(as_text=True))["MQTT_HOST"] == "10.1.50.5"


def test_no_setup_file_without_a_lite_node(client):
    from conftest import login
    login(client)
    page = client.get("/account").get_data(as_text=True)
    assert "pico-setup" not in page and client.get("/settings/pico").status_code == 404
    assert client.post("/display/pico-setup", data={"csrf": csrf_from(page)}).status_code == 404


def test_build_uses_the_full_dns_name_with_the_ip_as_fallback(tls, monkeypatch):
    monkeypatch.setattr(lite_setup, "station_name", lambda ip, hostname: "zero.lan.example.net")
    s = lite_setup.build("10.1.50.20", env=LITE, tls_dir=tls, password="p", hostname="zero")
    assert (s["MQTT_HOST"], s["MQTT_FALLBACK"], s["MQTT_SERVER_NAME"]) == ("zero.lan.example.net", "10.1.50.20", "zero")
    assert s["MQTT_DOMAIN"] == "lan.example.net"


def test_station_name_is_found_from_the_routers_domain(tmp_path, monkeypatch):
    import socket
    monkeypatch.undo()   # the real station_name, not the autouse stub
    resolv = tmp_path / "resolv.conf"
    resolv.write_text("# from DHCP" + chr(10) + "search lan.example.net" + chr(10) + "nameserver 192.168.0.1" + chr(10))
    dns = {"zero.lan.example.net": "10.1.50.20", "zero.local": "10.1.50.20", "other.lan.example.net": "10.1.50.20"}

    def lookup(name):
        if name not in dns:
            raise OSError("NXDOMAIN")
        return name, [], [dns[name]]

    def no_ptr(ip):
        raise OSError("no PTR record")
    monkeypatch.setattr(socket, "gethostbyaddr", no_ptr)
    monkeypatch.setattr(socket, "gethostbyname_ex", lookup)
    assert lite_setup.station_name("10.1.50.20", "zero", resolv) == "zero.lan.example.net"
    assert lite_setup.station_name("10.1.50.99", "zero", resolv) == ""       # points elsewhere: not used
    resolv.write_text("nameserver 192.168.0.1" + chr(10))
    assert lite_setup.station_name("10.1.50.20", "zero", resolv) == ""       # no domain: just the IP
