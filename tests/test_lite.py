"""Lite build: the station-side receiver and the Pico firmware's pure-Python parts."""
import json
import socket
import sqlite3
import struct
import sys
import threading
from pathlib import Path

import pytest

from weatherstation import db
from weatherstation.display import pages, sanitize
from weatherstation.lite import parse_reading
from weatherstation.publisher import build_record

FIRMWARE = Path(__file__).resolve().parents[1] / "firmware" / "pico"
sys.path.insert(0, str(FIRMWARE))
import bme280  # noqa: E402
import bme688  # noqa: E402
import mqtt_lite  # noqa: E402


# ---- receiver -----------------------------------------------------------------

def test_parse_reading_accepts_a_normal_message():
    ts, env = parse_reading(json.dumps({"temp_c": 12.5, "humidity": 55, "pressure_hpa": 1011.2,
                                        "gas_ohms": 85000, "battery_v": 3.9, "age": 0,
                                        "rssi": -60}).encode(), 1000)
    assert ts == 1000
    assert env == {"temp_c": 12.5, "humidity": 55.0, "pressure_hpa": 1011.2,
                   "gas_ohms": 85000.0, "battery_v": 3.9}


def test_parse_reading_backdates_queued_readings():
    ts, _ = parse_reading(b'{"temp_c": 1, "age": 600}', 10_000)
    assert ts == 9_400


@pytest.mark.parametrize("payload", [
    b"not json", b"[]", b'"x"', b"{}",
    b'{"temp_c": 500}',                     # out of range
    b'{"temp_c": NaN}',
    b'{"temp_c": true}',
    b'{"battery_v": 3.9}',                  # battery alone isn't a weather reading
    b'{"temp_c": 1, "pad": "' + b"x" * 2000 + b'"}',   # too big
])
def test_parse_reading_rejects_bad_messages(payload):
    assert parse_reading(payload, 1000) is None


def test_parse_reading_drops_bad_fields_and_ages():
    ts, env = parse_reading(b'{"temp_c": 5, "humidity": 150, "battery_v": "3.9", "age": -5}', 100)
    assert env == {"temp_c": 5.0} and ts == 100
    ts, _ = parse_reading(b'{"temp_c": 5, "age": 99999999}', 100)
    assert ts == 100


def test_lite_record_has_no_host_health_and_keeps_battery():
    rec = build_record({"temp_c": 10.0, "humidity": 50.0, "pressure_hpa": 1000.0,
                        "battery_v": 3.8}, [], 30, host_health=False)
    assert rec["cpu_temp_c"] is None and rec["throttled"] is None
    assert rec["wind_ms"] is None and rec["gust_ms"] is None
    assert rec["battery_v"] == 3.8
    assert rec["pressure_sl_hpa"] is not None


def test_db_adds_battery_column_to_an_old_database(tmp_path):
    path = tmp_path / "old.db"
    old = sqlite3.connect(path)
    old.execute("CREATE TABLE readings (ts INTEGER PRIMARY KEY, temp_c REAL, humidity REAL,"
                " pressure_hpa REAL, pressure_sl_hpa REAL, gas_ohms REAL, wind_ms REAL,"
                " gust_ms REAL, cpu_temp_c REAL, throttled INTEGER)")
    old.execute("INSERT INTO readings (ts, temp_c) VALUES (1, 5)")
    old.commit()
    old.close()
    conn = db.connect(path)
    db.insert(conn, 2, {"temp_c": 6, "battery_v": 3.7})
    rows = conn.execute("SELECT ts, temp_c, battery_v FROM readings ORDER BY ts").fetchall()
    assert [tuple(r) for r in rows] == [(1, 5.0, None), (2, 6.0, 3.7)]
    db.connect(path).close()     # second open: nothing left to migrate


def test_display_hides_wind_and_shows_battery_for_a_lite_node():
    d = sanitize(json.dumps({"temp_c": 10, "humidity": 50, "pressure_sl_hpa": 1013,
                             "battery_v": 3.85}).encode())
    labels = [p[0] for p in pages(d, False, None)]
    assert "WIND" not in labels and "GUST" not in labels
    assert ("BATT", "3.9V", False) in pages(d, False, None)
    full = sanitize(b'{"temp_c": 10, "wind_ms": 2, "gust_ms": 3}')
    assert "WIND" in [p[0] for p in pages(full, False, None)]


def test_a_lite_node_on_usb_is_still_a_lite_node():
    # On USB power the node leaves its battery reading out; it must not look like a
    # full station (empty WIND/GUST pages, 5-minute stale limit).
    from weatherstation.display import is_lite
    d = sanitize(b'{"temp_c": 10, "humidity": 50, "pressure_sl_hpa": 1013}')
    labels = [p[0] for p in pages(d, False, None)]
    assert is_lite(d) and "WIND" not in labels and "BATT" not in labels
    full = sanitize(b'{"temp_c": 10, "wind_ms": null, "gust_ms": null, "cpu_temp_c": 48}')
    assert not is_lite(full)    # a full station whose anemometer dropped out


# ---- firmware: BME688 compensation ----------------------------------------------

class FakeBME688Bus:
    """Register map of a BME688 with known calibration and one fixed measurement."""

    def __init__(self, t_adc=520000, p_adc=330000, h_adc=25000):
        r = self.regs = bytearray(256)
        r[0xD0], r[0xF0] = 0x61, 0x01

        def put16(lo, val):
            val &= 0xFFFF
            r[lo], r[lo + 1] = val & 0xFF, val >> 8
        put16(0xE9, 26200); put16(0x8A, 26400); r[0x8C] = 3                      # T1-T3
        put16(0x8E, 36300); put16(0x90, -10340); r[0x92] = 88                     # P1-P3
        put16(0x94, 6600); put16(0x96, -150); r[0x99] = 30; r[0x98] = 37          # P4-P7
        put16(0x9C, -1620); put16(0x9E, -3500); r[0xA0] = 30                      # P8-P10
        h1, h2 = 780, 1010
        r[0xE3] = h1 >> 4; r[0xE2] = (h1 & 0x0F) | ((h2 & 0x0F) << 4); r[0xE1] = h2 >> 4
        r[0xE4], r[0xE5], r[0xE6], r[0xE7], r[0xE8] = 0, 45, 20, 120, (-100) & 0xFF
        r[0xED] = 50; put16(0xEB, -10000); r[0xEE] = 18
        r[0x02], r[0x00] = 1 << 4, 30
        self.adc = (t_adc, p_adc, h_adc)

    def _fill(self):
        t, p, h = self.adc
        r = self.regs
        r[0x1D] = 0x80
        r[0x1F], r[0x20], r[0x21] = p >> 12 & 0xFF, p >> 4 & 0xFF, (p & 0xF) << 4
        r[0x22], r[0x23], r[0x24] = t >> 12 & 0xFF, t >> 4 & 0xFF, (t & 0xF) << 4
        r[0x25], r[0x26] = h >> 8, h & 0xFF
        r[0x2C], r[0x2D] = 0x80, 0x40 | 0x20 | 0x10 | 5      # gas adc 513, range 5, valid + heat stable

    def readfrom_mem(self, addr, reg, n):
        if reg == 0x1D:
            self._fill()
        return bytes(self.regs[reg:reg + n])

    def writeto_mem(self, addr, reg, data):
        if reg not in (0xE0, 0x74):
            self.regs[reg] = data[0]


def bosch_integer_reference(t_adc, h_adc):
    """Temperature and humidity from Bosch's integer BME68x-Sensor-API code."""
    t1, t2, t3 = 26200, 26400, 3
    h1, h2, h3, h4, h5, h6, h7 = 780, 1010, 0, 45, 20, 120, -100
    var1 = (t_adc >> 3) - (t1 << 1)
    var2 = (var1 * t2) >> 11
    var3 = ((((var1 >> 1) * (var1 >> 1)) >> 12) * (t3 << 4)) >> 14
    temp = ((var2 + var3) * 5 + 128) >> 8
    var1 = h_adc - (h1 * 16) - (((temp * h3) // 100) >> 1)
    var2 = (h2 * (((temp * h4) // 100) + (((temp * ((temp * h5) // 100)) >> 6) // 100)
                  + (1 << 14))) >> 10
    var3 = var1 * var2
    var4 = ((h6 << 7) + ((temp * h7) // 100)) >> 4
    var5 = ((var3 >> 14) * (var3 >> 14)) >> 10
    var6 = (var4 * var5) >> 1
    hum = ((((var3 + var6) >> 10) * 1000) >> 12) / 1000
    return temp / 100, max(0.0, min(100.0, hum))   # Bosch clamps to 0-100 too


@pytest.mark.parametrize("t_adc,h_adc", [(520000, 25000), (470000, 20000), (560000, 30000), (500000, 22000)])
def test_bme688_matches_bosch_reference(t_adc, h_adc):
    r = bme688.BME688(FakeBME688Bus(t_adc=t_adc, h_adc=h_adc)).read()
    temp, hum = bosch_integer_reference(t_adc, h_adc)
    assert r["temp_c"] == pytest.approx(temp, abs=0.02)
    assert r["humidity"] == pytest.approx(hum, abs=0.1)
    assert 300 < r["pressure_hpa"] < 1100
    assert r["gas_ohms"] == pytest.approx(1e6 * (262144 >> 5) / ((513 - 512) * 3 + 4096))


def test_bme680_gas_uses_the_low_variant_formula():
    bus = FakeBME688Bus()
    bus.regs[0xF0] = 0x00                       # BME680
    bus.regs[0x04] = 0xF0                       # range_sw_err = -1
    fill = bus._fill

    def fill680():
        fill()
        bus.regs[0x2C], bus.regs[0x2D] = 0, 0
        bus.regs[0x2A], bus.regs[0x2B] = 0x80, 0x40 | 0x20 | 0x10 | 5   # adc 513, range 5, BME680 regs
    bus._fill = fill680
    s = bme688.BME688(bus)
    assert s.name == "bme680" and s.range_sw_err == -1
    r = s.read()
    var2 = (1340.0 + 5.0 * -1) * (1.0 - 1.0 / 100.0)          # k1[5] = -1.0
    var3 = 1.0 + 0.7 / 100.0                                  # k2[5] = 0.7
    expect = 1.0 / (var3 * 0.000000125 * 32 * ((513 - 512.0) / var2 + 1.0))
    assert r["gas_ohms"] == pytest.approx(expect)
    assert 50_000 < r["gas_ohms"] < 500_000


def test_bme688_rejects_wrong_chip():
    bus = FakeBME688Bus()
    bus.regs[0xD0] = 0x60      # BME280
    with pytest.raises(OSError):
        bme688.BME688(bus)


def test_heater_duration_encoding():
    assert bme688.BME688.heater_duration(150) == 0x65    # 37 x 4 ms (Bosch example: 100 ms -> 0x59)
    assert bme688.BME688.heater_duration(100) == 0x59
    assert bme688.BME688.heater_duration(5000) == 0xFF


# ---- firmware: MQTT client --------------------------------------------------------

def _fake_broker(results, refuse=False):
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)

    def read_packet(c):
        hdr = c.recv(1)
        if not hdr:
            return None, None
        n, mult = 0, 1
        while True:
            b = c.recv(1)[0]
            n += (b & 0x7F) * mult
            mult *= 128
            if not b & 0x80:
                break
        body = b""
        while len(body) < n:
            body += c.recv(n - len(body))
        return hdr[0], body

    def run():
        c, _ = srv.accept()
        typ, body = read_packet(c)
        results.append(("connect", body))
        c.sendall(bytes([0x20, 2, 0, 5 if refuse else 0]))
        while True:
            typ, body = read_packet(c)
            if typ is None or typ == 0xE0:
                break
            tl = struct.unpack("!H", body[:2])[0]
            topic = body[2:2 + tl].decode()
            pid = body[2 + tl:4 + tl]
            results.append(("publish", typ, topic, body[4 + tl:]))
            c.sendall(b"\x40\x02" + pid)
        c.close()
        srv.close()
    threading.Thread(target=run, daemon=True).start()
    return srv.getsockname()[1]


def test_mqtt_client_publishes_qos1_with_login():
    got = []
    port = _fake_broker(got)
    c = mqtt_lite.Client("node", "127.0.0.1", port, "lite", "secret")
    c.connect()
    big = json.dumps({"temp_c": 1.5, "pad": "x" * 300})     # >127 bytes: two-byte length
    c.publish("weather/outdoor/lite", big)
    c.publish("weather/outdoor/lite", b"{}")
    c.disconnect()
    for _ in range(50):
        if len(got) == 3:
            break
        threading.Event().wait(0.02)
    connect = got[0][1]
    assert connect[:6] == b"\x00\x04MQTT" and connect[6] == 4 and connect[7] == 0xC2
    assert b"lite" in connect and b"secret" in connect
    assert got[1] == ("publish", 0x32, "weather/outdoor/lite", big.encode())
    assert got[2][3] == b"{}"


def test_mqtt_client_reports_refused_login():
    port = _fake_broker([], refuse=True)
    c = mqtt_lite.Client("node", "127.0.0.1", port, "lite", "wrong")
    with pytest.raises(mqtt_lite.MQTTError, match="refused"):
        c.connect()


def test_pem_to_der_round_trip():
    import base64
    der = bytes(range(200))
    pem = "-----BEGIN CERTIFICATE-----\n" + "\n".join(
        base64.b64encode(der).decode()[i:i + 64] for i in range(0, 268, 64)) + "\n-----END CERTIFICATE-----\n"
    assert mqtt_lite.pem_to_der(pem) == der


def test_battery_percent_flows_through_and_shows_on_the_display():
    ts, env = parse_reading(b'{"temp_c": 4, "battery_v": 2.97, "battery_pct": 50}', 100)
    assert env["battery_pct"] == 50.0
    rec = build_record(env, [], 0, host_health=False)
    assert rec["battery_pct"] == 50.0
    d = sanitize(json.dumps(rec).encode())
    assert ("BATT", "50%", False) in pages(d, False, None)
    assert parse_reading(b'{"temp_c": 4, "battery_pct": 150}', 100)[1] == {"temp_c": 4.0}


def test_home_assistant_discovery_matches_the_station_type():
    from weatherstation.exports import homeassistant as ha
    full = {t.split("/")[-2] for t, _ in ha.discovery_messages("w", "homeassistant", "pi", "n")}
    lite = {t.split("/")[-2] for t, _ in ha.discovery_messages("w", "homeassistant", "pi", "n", lite=True)}
    assert "wind_ms" in full and "battery_pct" not in full
    assert "wind_ms" not in lite and "cpu_temp_c" not in lite
    assert {"battery_v", "battery_pct", "temp_c"} <= lite


# ---- firmware: BME280 / BMP280 ----------------------------------------------------

# Bosch's worked example (BMP280 datasheet, section 3.12) plus typical humidity trims.
BME280_CAL = dict(t1=27504, t2=26435, t3=-1000, p1=36477, p2=-10685, p3=3024, p4=2855, p5=140,
                  p6=-7, p7=15500, p8=-14600, p9=6000, h1=75, h2=362, h3=0, h4=313, h5=50, h6=30)


class FakeBME280Bus:
    def __init__(self, chip=0x60, t_adc=519888, p_adc=415148, h_adc=30000):
        c = BME280_CAL
        r = self.regs = bytearray(256)
        r[0xD0] = chip

        def put16(lo, val):
            val &= 0xFFFF
            r[lo], r[lo + 1] = val & 0xFF, val >> 8
        for i, k in enumerate(("t1", "t2", "t3", "p1", "p2", "p3", "p4", "p5", "p6", "p7", "p8", "p9")):
            put16(0x88 + 2 * i, c[k])
        r[0xA1] = c["h1"]
        put16(0xE1, c["h2"])
        r[0xE3] = c["h3"]
        r[0xE4] = (c["h4"] >> 4) & 0xFF
        r[0xE5] = (c["h4"] & 0x0F) | ((c["h5"] & 0x0F) << 4)
        r[0xE6] = (c["h5"] >> 4) & 0xFF
        r[0xE7] = c["h6"] & 0xFF
        r[0xF7], r[0xF8], r[0xF9] = p_adc >> 12 & 0xFF, p_adc >> 4 & 0xFF, (p_adc & 0xF) << 4
        r[0xFA], r[0xFB], r[0xFC] = t_adc >> 12 & 0xFF, t_adc >> 4 & 0xFF, (t_adc & 0xF) << 4
        r[0xFD], r[0xFE] = h_adc >> 8, h_adc & 0xFF
        self.writes = []

    def readfrom_mem(self, addr, reg, n):
        return bytes(self.regs[reg:reg + n])

    def writeto_mem(self, addr, reg, data):
        self.writes.append((reg, data[0]))


def bme280_integer_reference(t_adc, p_adc, h_adc):
    """Bosch's integer compensation (BME280 datasheet 4.2.3 / 8.2)."""
    c = BME280_CAL
    var1 = (((t_adc >> 3) - (c["t1"] << 1)) * c["t2"]) >> 11
    var2 = (((((t_adc >> 4) - c["t1"]) * ((t_adc >> 4) - c["t1"])) >> 12) * c["t3"]) >> 14
    t_fine = var1 + var2
    temp = ((t_fine * 5 + 128) >> 8) / 100
    var1 = t_fine - 128000
    var2 = var1 * var1 * c["p6"]
    var2 = var2 + ((var1 * c["p5"]) << 17)
    var2 = var2 + (c["p4"] << 35)
    var1 = ((var1 * var1 * c["p3"]) >> 8) + ((var1 * c["p2"]) << 12)
    var1 = (((1 << 47) + var1) * c["p1"]) >> 33
    p = 1048576 - p_adc
    p = (((p << 31) - var2) * 3125) // var1
    var1 = (c["p9"] * (p >> 13) * (p >> 13)) >> 25
    var2 = (c["p8"] * p) >> 19
    press = (((p + var1 + var2) >> 8) + (c["p7"] << 4)) / 256
    v = t_fine - 76800
    v = (((((h_adc << 14) - (c["h4"] << 20) - (c["h5"] * v)) + 16384) >> 15)
         * (((((((v * c["h6"]) >> 10) * (((v * c["h3"]) >> 11) + 32768)) >> 10) + 2097152)
             * c["h2"] + 8192) >> 14))
    v = v - (((((v >> 15) * (v >> 15)) >> 7) * c["h1"]) >> 4)
    v = max(0, min(v, 419430400))
    return temp, press, (v >> 12) / 1024


@pytest.mark.parametrize("t_adc,p_adc,h_adc", [(519888, 415148, 30000), (480000, 400000, 25000),
                                               (540000, 430000, 35000)])
def test_bme280_matches_bosch_reference(t_adc, p_adc, h_adc):
    s = bme280.BME280(FakeBME280Bus(t_adc=t_adc, p_adc=p_adc, h_adc=h_adc))
    assert s.name == "bme280"
    r = s.read()
    temp, press, hum = bme280_integer_reference(t_adc, p_adc, h_adc)
    assert r["temp_c"] == pytest.approx(temp, abs=0.02)
    assert r["pressure_hpa"] == pytest.approx(press / 100, abs=0.02)
    assert r["humidity"] == pytest.approx(hum, abs=0.1)
    assert r["gas_ohms"] is None


def test_bme280_datasheet_example():
    r = bme280.BME280(FakeBME280Bus()).read()
    assert r["temp_c"] == pytest.approx(25.08, abs=0.01)          # datasheet: 25.08 C
    assert r["pressure_hpa"] == pytest.approx(1006.53, abs=0.01)   # datasheet: 100653 Pa


def test_bmp280_has_no_humidity():
    bus = FakeBME280Bus(chip=0x58)
    s = bme280.BME280(bus)
    assert s.name == "bmp280" and not s.has_humidity
    r = s.read()
    assert r["humidity"] is None and r["temp_c"] == pytest.approx(25.08, abs=0.01)
    assert 0xF2 not in [reg for reg, _ in bus.writes]              # no humidity control register


def test_bme280_rejects_wrong_chip():
    with pytest.raises(OSError):
        bme280.BME280(FakeBME280Bus(chip=0x61))


# ---- firmware: sensor detection in main.py ------------------------------------------

@pytest.fixture
def lite_main(monkeypatch):
    """Import main.py with stand-ins for the MicroPython-only modules."""
    import types
    for name in ("machine", "network"):
        monkeypatch.setitem(sys.modules, name, types.ModuleType(name))
    cfg = types.ModuleType("config")
    monkeypatch.setitem(sys.modules, "config", cfg)
    monkeypatch.delitem(sys.modules, "main", raising=False)
    import main
    return main, cfg


class TwoAddressBus:
    """An I2C bus with one sensor at one address and nothing at the other."""

    def __init__(self, addr, dev):
        self.addr, self.dev = addr, dev

    def readfrom_mem(self, addr, reg, n):
        if addr != self.addr:
            raise OSError(19)   # ENODEV, as MicroPython raises for no ACK
        return self.dev.readfrom_mem(addr, reg, n)

    def writeto_mem(self, addr, reg, data):
        if addr != self.addr:
            raise OSError(19)
        self.dev.writeto_mem(addr, reg, data)


@pytest.mark.parametrize("addr,dev,name", [
    (0x77, FakeBME688Bus(), "bme688"),
    (0x76, FakeBME688Bus(), "bme688"),
    (0x76, FakeBME280Bus(chip=0x60), "bme280"),
    (0x77, FakeBME280Bus(chip=0x58), "bmp280"),
])
def test_open_sensor_finds_the_chip_at_either_address(lite_main, addr, dev, name):
    main, _ = lite_main
    s = main.open_sensor(TwoAddressBus(addr, dev))
    assert s.name == name and s.addr == addr


def test_open_sensor_honours_a_set_address(lite_main):
    main, cfg = lite_main
    cfg.BME688_ADDRESS = 0x76            # an older config.py still works
    with pytest.raises(OSError):
        main.open_sensor(TwoAddressBus(0x77, FakeBME688Bus()))
    cfg.SENSOR_ADDRESS = 0x77            # and the new name wins
    assert main.open_sensor(TwoAddressBus(0x77, FakeBME688Bus())).addr == 0x77


def test_open_sensor_reports_no_sensor(lite_main):
    main, _ = lite_main
    with pytest.raises(OSError):
        main.open_sensor(TwoAddressBus(0x10, FakeBME688Bus()))


def test_send_reports_installed_firmware_version(lite_main, monkeypatch, tmp_path):
    import types

    main, cfg = lite_main
    monkeypatch.chdir(tmp_path)
    (tmp_path / "version.txt").write_text("2.0.0", encoding="utf-8")
    cfg.MQTT_HOST = "station"
    cfg.MQTT_USER = "lite"
    cfg.MQTT_PASSWORD = "secret"
    cfg.MQTT_TOPIC = "weather/lite"
    monkeypatch.setitem(sys.modules, "ca", types.SimpleNamespace(CA="certificate"))
    monkeypatch.setattr(main, "pem_to_der", lambda pem: b"der")
    published = []

    class Client:
        def __init__(self, *args, **kwargs):
            pass

        def connect(self):
            pass

        def publish(self, topic, payload):
            published.append((topic, json.loads(payload)))

        def disconnect(self):
            pass

    monkeypatch.setattr(main, "Client", Client)
    assert main.send([{"temp_c": 12.5}], -60) == 1
    assert published == [("weather/lite", {
        "temp_c": 12.5, "rssi": -60, "firmware_version": "2.0.0",
    })]
