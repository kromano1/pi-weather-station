# Pi Weather Station - Lite node (Raspberry Pi Pico 2 W + BME688, BME680, BME280 or BMP280).
import gc
import json
import time

import machine
import network

import config
from mqtt_lite import Client, pem_to_der

try:
    ticks_ms, ticks_diff, ticks_add = time.ticks_ms, time.ticks_diff, time.ticks_add
except AttributeError:  # CPython (tests)
    import time as _stdlib_time

    def ticks_ms():
        return int(_stdlib_time.monotonic() * 1000)

    def ticks_diff(a, b):
        return a - b

    def ticks_add(a, b):
        return a + b

QUEUE_FILE = "queue.json"
STATE_FILE = "state.json"           # low-battery mode, last sleep, and battery awake time
MAX_QUEUE = 288                     # a day at 5-minute readings (12 days in low-battery mode)
AWAKE_LIMIT_MS = 45000              # give up and sleep if a wake takes longer than this
WEBUI_STARTUP_MS = 10 * 60 * 1000   # leave time to troubleshoot after a battery-powered boot
MAX_LOGS = 40


def cfg(name, default):
    return getattr(config, name, default)


INTERVAL = min(3600, max(60, int(cfg("INTERVAL", 300))))   # deep sleep tops out at ~71 min

# Low-battery mode (one reading an hour) and where it ends, per battery type. Lithium AAs
# hold their voltage until nearly empty, so they have none; alkaline and NiMH sag
# steadily and get one at about 15 %.
_LOW_DEFAULTS = {"liion": (3.30, 3.50), "aa2": (None, None), "alk2": (2.30, 2.50),
                 "alk3": (3.45, 3.75), "nimh3": (3.45, 3.60), "lifepo4": (3.05, 3.20)}
_low_def = _LOW_DEFAULTS.get(cfg("BATTERY", "liion"), (None, None))
LOW_BATTERY_V = cfg("LOW_BATTERY_V", _low_def[0])
RESUME_BATTERY_V = cfg("RESUME_BATTERY_V", _low_def[1] if _low_def[1] else (LOW_BATTERY_V or 0) + 0.2)
if LOW_BATTERY_V is not None:       # below the start level it would switch on and off every wake
    RESUME_BATTERY_V = max(RESUME_BATTERY_V or 0, LOW_BATTERY_V + 0.05)
LOW_BATTERY_SLEEP = min(3600, max(INTERVAL, int(cfg("LOW_BATTERY_SLEEP", 3600))))
# Below CUTOFF_V everything stops (no sensor, Wi-Fi or page) to keep a Li-ion cell
# from being run flat: the node only wakes to check the voltage. It resumes at
# RESUME_BATTERY_V. NiMH cells are harmed by running flat too (the weakest one gets
# reversed), so three get a cutoff at 1.0 V each. Lithium and alkaline AAs can't be
# damaged that way, so they have none.
_CUTOFF_DEFAULTS = {"liion": 3.00, "nimh3": 3.00, "lifepo4": 2.80}
CUTOFF_V = cfg("CUTOFF_V", _CUTOFF_DEFAULTS.get(cfg("BATTERY", "liion")))
if CUTOFF_V is not None:
    RESUME_BATTERY_V = max(RESUME_BATTERY_V or 0, CUTOFF_V + 0.05)
CUTOFF_SLEEP = 3600   # deep sleep on the Pico tops out at about 71 minutes
DEBUG = cfg("DEBUG", False)
WEBUI_ALWAYS_ON = cfg("WEBUI_ALWAYS_ON", False)
DEBUG_TIMEOUT_MINUTES = max(0, int(cfg("DEBUG_TIMEOUT_MINUTES", 10)))
WEBUI_TIMEOUT_MINUTES = max(0, int(cfg("WEBUI_TIMEOUT_MINUTES", 10)))
ON_USB = False                      # set each wake by run_once()

BOOT_MS = ticks_ms()
AWAKE_MS = BOOT_MS                  # when the battery awake timers started: boot, or USB unplugged
LOGS = []
STATUS = {
    "sensor": None,
    "reading": {},
    "reading_ms": None,
    "last_send": None,
    "low_battery": False,
    "mode": "sta",
    "ip": "0.0.0.0",
    "rssi": None,
    "error": None,
}


def log(*a):
    msg = " ".join(str(x) for x in a)
    LOGS.append(msg)
    if len(LOGS) > MAX_LOGS:
        del LOGS[0]
    if DEBUG or ON_USB:
        print(msg)


def radio_off():
    """Power the wireless chip down, so GPIO 25 and 29 (its SPI link) are free to use."""
    for kind in ("AP_IF", "STA_IF"):
        try:
            w = network.WLAN(getattr(network, kind))
            w.active(False)
            w.deinit()
        except Exception:
            pass


def battery_volts():
    """Battery voltage. GPIO 29 is shared with the wireless chip's SPI link: reading it
    while the chip is up (e.g. after a soft reboot from Thonny, which leaves it powered)
    breaks Wi-Fi until a power cycle, so the chip is switched off first. It's set up
    again, pins included, when Wi-Fi next starts."""
    try:
        pin = cfg("BATTERY_PIN", 29)
        if pin == 29:
            radio_off()
            machine.Pin(25, machine.Pin.OUT, value=1)
            ratio = 3.0
        else:
            ratio = cfg("BATTERY_DIVIDER", 2.0)
        machine.Pin(pin, machine.Pin.IN, pull=None)
        adc = machine.ADC(pin - 26)
        raw = sum(adc.read_u16() for _ in range(8)) / 8
        return round(raw * ratio * 3.3 / 65535 + cfg("BATTERY_OFFSET", 0.0), 2)
    except Exception as e:
        log("battery read failed:", e)
        return None


CURVES = {
    "liion": ((3.30, 0), (3.50, 8), (3.65, 20), (3.75, 40), (3.85, 60), (3.95, 75), (4.10, 95), (4.20, 100)),
    "aa2": ((2.10, 0), (2.50, 5), (2.80, 20), (2.95, 45), (3.05, 70), (3.20, 90), (3.40, 100)),
    # Alkaline sags steadily from 1.6 V a cell; the Pico runs down to 1.8 V on VSYS
    "alk2": ((1.90, 0), (2.10, 5), (2.30, 15), (2.50, 30), (2.70, 55), (2.90, 80), (3.10, 100)),
    "alk3": ((2.85, 0), (3.15, 5), (3.45, 15), (3.75, 30), (4.05, 55), (4.35, 80), (4.65, 100)),
    # NiMH is flat around 1.2-1.25 V a cell, then drops fast below 1.1 V
    "nimh3": ((3.00, 0), (3.30, 5), (3.45, 15), (3.60, 40), (3.70, 70), (3.80, 90), (4.05, 100)),
    # One LiFePO4 cell: almost flat at 3.2-3.3 V, so the middle is only a rough guide
    "lifepo4": ((2.80, 0), (3.00, 8), (3.15, 15), (3.20, 25), (3.25, 40), (3.28, 60), (3.31, 80), (3.34, 95),
                (3.40, 100)),
}
BATTERY_TYPES = tuple(CURVES)


def battery_percent(v, kind):
    pts = CURVES.get(kind)
    if v is None or pts is None:
        return None
    if v <= pts[0][0]:
        return 0
    for (v0, p0), (v1, p1) in zip(pts, pts[1:]):
        if v <= v1:
            return round(p0 + (p1 - p0) * (v - v0) / (v1 - v0))
    return 100


def open_sensor(i2c, address=None):
    if address is None:
        address = cfg("SENSOR_ADDRESS", cfg("BME688_ADDRESS", None))
    for addr in ((address,) if address is not None else (0x77, 0x76)):
        try:
            chip = i2c.readfrom_mem(addr, 0xD0, 1)[0]
        except OSError:
            continue
        if chip == 0x61:
            from bme688 import BME688
            return BME688(i2c, addr)
        from bme280 import BME280, CHIP_IDS
        if chip in CHIP_IDS:
            return BME280(i2c, addr)
        log("unknown chip 0x%02x at 0x%02x" % (chip, addr))
    raise OSError("no BME688/BME680/BME280/BMP280 found")


SENSOR_POWER_PINS = (6, 7, 8, 9)   # spare pins that can power the sensor board


def sensor_power_pin():
    """The GPIO powering the sensor board (its VIN wired there instead of to 3V3 OUT),
    or None when it's always on. GP6 unless set otherwise: a board still wired to 3V3 OUT
    works too, it just stays on. None is what 2.0.11 to 2.0.15 saved as the default, so
    it means GP6 as well; 0 is "always on". Only the spare pins are accepted, so a typo
    can't drive the I2C, battery or maintenance pins."""
    pin = cfg("SENSOR_POWER_PIN", None)
    if pin is None:
        return SENSOR_POWER_PINS[0]
    if pin == 0:
        return None
    if pin not in SENSOR_POWER_PINS:
        log("SENSOR_POWER_PIN %r ignored: use one of" % (pin,), SENSOR_POWER_PINS)
        return None
    return pin


def sensor_power(on):
    """Switch the sensor board on or off. Off also turns off its power LED and its
    regulator, which otherwise run through every sleep. The I2C pins are let go first,
    so the board isn't fed through its pull-ups while unpowered."""
    pin = sensor_power_pin()
    if pin is None:
        return
    if not on:
        for p in (cfg("I2C_SDA", 4), cfg("I2C_SCL", 5)):
            machine.Pin(p, machine.Pin.IN, pull=None)
    out = None
    drive = getattr(machine.Pin, "DRIVE_3", None)   # 12 mA: the gas heater draws ~10 mA
    if on and drive is not None:
        try:
            out = machine.Pin(pin, machine.Pin.OUT, value=1, drive=drive)
        except (TypeError, ValueError):
            out = None
    if out is None:
        out = machine.Pin(pin, machine.Pin.OUT, value=1 if on else 0)
    if on:
        time.sleep_ms(cfg("SENSOR_POWER_MS", 20))  # regulator up, sensor out of reset (2 ms)
    return out


def read_sensor():
    if sensor_power_pin() is None:
        return _read_sensor()
    sensor_power(True)
    try:
        return _read_sensor()
    finally:
        sensor_power(False)


def _read_sensor():
    i2c = machine.I2C(cfg("I2C_ID", 0), sda=machine.Pin(cfg("I2C_SDA", 4)),
                      scl=machine.Pin(cfg("I2C_SCL", 5)), freq=100000)
    sensor = open_sensor(i2c)
    addr = sensor.addr
    STATUS["sensor"] = "%s (0x%02x)" % (sensor.name.upper(), addr)
    if sensor.name in ("bme688", "bme680"):
        first = sensor.read(gas=False)
        r = sensor.read(heater_c=cfg("HEATER_C", 320), heater_ms=cfg("HEATER_MS", 150),
                        ambient_c=first["temp_c"], gas=cfg("GAS", True))
    else:
        r = sensor.read()
    log("sensor:", STATUS["sensor"])
    r["temp_c"] += cfg("TEMP_OFFSET", 0.0)
    return {k: (round(v, 2) if isinstance(v, float) else v) for k, v in r.items() if v is not None}


def to_keep(batch):
    """The readings worth sending later: not the "sensor isn't answering" notes."""
    return [r for r in batch if "temp_c" in r]


def load_queue():
    try:
        with open(QUEUE_FILE) as f:
            q = json.load(f)
        return q if isinstance(q, list) else []
    except (OSError, ValueError):
        return []


def write_file(path, data):
    """Save JSON so losing power half way leaves the old file, not half a new one."""
    import os
    tmp = path + ".new"
    with open(tmp, "w") as f:
        json.dump(data, f)
    try:
        os.rename(tmp, path)
    except OSError:          # a filesystem that won't rename over an existing file
        os.remove(path)
        os.rename(tmp, path)


def save_queue(q):
    import os
    if not q:
        try:
            os.remove(QUEUE_FILE)
        except OSError:
            pass
        return
    write_file(QUEUE_FILE, q[-MAX_QUEUE:])


def load_state():
    try:
        with open(STATE_FILE) as f:
            s = json.load(f)
        return s if isinstance(s, dict) else {}
    except (OSError, ValueError):
        return {}


def save_state(state):
    try:
        write_file(STATE_FILE, state)
    except OSError as e:
        log("state not saved:", e)


def woke_from_sleep():
    """MicroPython on the Pico has no DEEPSLEEP_RESET: waking looks the same as any
    software restart (WDT_RESET). So save_battery_elapsed() leaves an "asleep" mark just
    before sleeping, used once here. Reconnecting the battery is a power-on: a fresh start."""
    state = load_state()
    if not state.pop("asleep", False):
        return {}
    save_state(state)
    return state if machine.reset_cause() != machine.PWRON_RESET else {}


_boot_state = woke_from_sleep()
ELAPSED_BASE_MS = int(_boot_state.get("battery_elapsed_ms", 0))
if _boot_state.get("webui_startup_done"):
    ELAPSED_BASE_MS = max(ELAPSED_BASE_MS, WEBUI_STARTUP_MS)


def battery_elapsed_ms():
    return ELAPSED_BASE_MS + ticks_diff(ticks_ms(), AWAKE_MS)


def restart_awake_timers():
    """Time on USB doesn't count: after unplugging, the battery timers run in full."""
    global AWAKE_MS, ELAPSED_BASE_MS
    AWAKE_MS, ELAPSED_BASE_MS = ticks_ms(), 0


def save_battery_elapsed(wait_ms):
    state = load_state()
    state["battery_elapsed_ms"] = battery_elapsed_ms() + wait_ms
    state["asleep"] = True
    state.pop("webui_startup_done", None)
    save_state(state)


def low_battery(v, was_low):
    if LOW_BATTERY_V is None or v is None:
        return False
    return v < (RESUME_BATTERY_V if was_low else LOW_BATTERY_V)


def cut_off(v, was_cut):
    """Below CUTOFF_V (until it's back to RESUME_BATTERY_V): stop everything."""
    if CUTOFF_V is None or v is None:
        return False
    return v < (RESUME_BATTERY_V if was_cut else CUTOFF_V)


def startup_window_active():
    return battery_elapsed_ms() < WEBUI_STARTUP_MS


def awake_timeout_ms(timeout_minutes):
    """The timeouts start when the start-up window ends. Counted from boot, the default
    10 minutes would be the start-up window itself and the option would do nothing."""
    return WEBUI_STARTUP_MS + timeout_minutes * 60 * 1000


def timed_awake_active(enabled, timeout_minutes):
    return enabled and (timeout_minutes == 0 or battery_elapsed_ms() < awake_timeout_ms(timeout_minutes))


def webui_awake():
    if ON_USB:
        return True
    if STATUS.get("cut_off"):
        return False   # the cell is nearly flat: not even the start-up window
    startup = startup_window_active()
    if STATUS["low_battery"]:
        return startup
    return startup or timed_awake_active(DEBUG, DEBUG_TIMEOUT_MINUTES) or \
        timed_awake_active(WEBUI_ALWAYS_ON, WEBUI_TIMEOUT_MINUTES)


def awake_remaining_ms():
    if ON_USB:
        return None
    elapsed = battery_elapsed_ms()
    remaining = [WEBUI_STARTUP_MS - elapsed] if elapsed < WEBUI_STARTUP_MS else []
    for enabled, timeout_minutes in ((DEBUG, DEBUG_TIMEOUT_MINUTES),
                                     (WEBUI_ALWAYS_ON, WEBUI_TIMEOUT_MINUTES)):
        if enabled and timeout_minutes == 0:
            return None
        timeout_ms = awake_timeout_ms(timeout_minutes)
        if enabled and elapsed < timeout_ms:
            remaining.append(timeout_ms - elapsed)
    return max(remaining) if remaining else 0


WIFI_STATUS = {
    1: "the router didn't let it join",
    2: "joined but got no IP address from the router (DHCP)",
    -1: "connection failed",
    -2: "network name (WIFI_SSID) not found: check its spelling and that it's 2.4 GHz",
    -3: "wrong Wi-Fi password",
}


def wifi_error(code):
    return "Wi-Fi failed (status %d: %s)" % (code, WIFI_STATUS.get(code, "unknown"))


def wifi_diagnose(wlan, ssid):
    """After a failed join: can the Pico see the network at all? Says which fix applies."""
    try:
        nets = wlan.scan()
    except Exception as e:
        return "scan failed: %s" % e
    names = []
    for n in nets:
        name = n[0].decode("utf-8", "replace") if isinstance(n[0], bytes) else str(n[0])
        if name == ssid:
            return ("'%s' is in range (channel %d, signal %d dBm, security %d): so the password, "
                    "or a router setting (WPA3-only, PMF required, MAC filter), is stopping it"
                    % (ssid, n[2], n[3], n[4]))
        if name and name not in names:
            names.append(name)
    close = [x for x in names if x.strip().lower() == ssid.strip().lower()]
    if close:
        return "'%s' not found, but '%s' is: WIFI_SSID must match exactly" % (ssid, close[0])
    return ("'%s' not seen (a 5 GHz-only or hidden network?). It can see: %s"
            % (ssid, ", ".join(names[:8]) or "nothing"))


def wifi_up(start, keep_awake=False):
    ssid = cfg("WIFI_SSID", "")
    if not ssid or ssid == "your-network":
        raise OSError("WIFI_SSID not configured")
    # The setup hotspot from an earlier failed wake would still be up: joining the home
    # network while it runs fails, so the Pico could never get back off the hotspot.
    try:
        ap = network.WLAN(network.AP_IF)
        if ap.active():
            ap.active(False)
    except Exception:
        pass
    # Country and hostname must be set before the radio starts. The country unlocks the
    # local channels (e.g. 12-13 in Europe); without it a router there is never found.
    country = cfg("WIFI_COUNTRY", "US")
    if country:
        try:
            network.country(str(country).strip().upper()[:2])
        except Exception:
            pass
    try:
        network.hostname(cfg("HOSTNAME", "weather-lite"))
    except Exception:
        pass
    wlan = network.WLAN(network.STA_IF)
    wlan.active(True)
    try:
        wlan.config(pm=0xA11140)   # power saving off: joins and TLS are far more reliable
    except Exception:
        pass
    if not wlan.isconnected():
        wlan.connect(ssid, cfg("WIFI_PASSWORD", ""))
        # On USB power there's no battery to save: give a slow router 30 s from here.
        limit = ticks_add(ticks_ms(), 30000) if keep_awake else ticks_add(start, AWAKE_LIMIT_MS - 15000)
        while not wlan.isconnected():
            code = wlan.status()
            if code < 0 or ticks_diff(ticks_ms(), limit) > 0:
                try:
                    wlan.disconnect()   # the next attempt starts a fresh join
                except Exception:
                    pass
                log("wifi:", wifi_diagnose(wlan, ssid))
                raise OSError(wifi_error(code))
            time.sleep_ms(100)
    ip = wlan.ifconfig()[0]
    STATUS["mode"] = "sta"
    STATUS["ip"] = ip
    log("wifi:", ip)
    return wlan


def start_setup_ap():
    """Fallback Wi-Fi hotspot when USB-connected and home Wi-Fi is unreachable."""
    sta = network.WLAN(network.STA_IF)
    sta.active(False)
    ap = network.WLAN(network.AP_IF)
    ssid = cfg("HOSTNAME", "weather-lite")
    pw = cfg("WEB_PASSWORD", "")
    if len(pw) >= 8:
        ap.config(essid=ssid, password=pw)
    else:
        ap.config(essid=ssid, security=0)
    ap.active(True)
    while not ap.active():
        time.sleep_ms(100)
    ip = ap.ifconfig()[0]
    STATUS["mode"] = "setup"
    STATUS["ip"] = ip
    log("setup AP active:", ssid, "at http://" + ip)
    return ap


def wifi_down(wlan):
    try:
        wlan.disconnect()
        wlan.active(False)
        wlan.deinit()
    except Exception:
        pass


def set_clock():
    import ntptime
    ntptime.host = cfg("NTP_HOST", "pool.ntp.org")
    for _ in range(3):
        try:
            ntptime.settime()
            return True
        except Exception:
            time.sleep_ms(300)
    return False


def firmware_version():
    try:
        import ota
        return ota.current_version()
    except Exception:
        try:
            with open("version.txt") as f:
                return f.read().strip() or "0.0.0"
        except OSError:
            return "0.0.0"


def battery_ok_for_updates(v):
    """Enough charge to download an update: 20 % for every battery type (two AAs never
    reach the 3.6 V a single Li-ion cell does)."""
    if v is None:
        return False
    pct = battery_percent(v, cfg("BATTERY", "liion"))
    return pct >= 20 if pct is not None else v >= 3.60


def apply_remote_settings(host):
    """Settings staged on the station's page (interval, offsets, battery, Web UI...).
    Saved to config.py; returns True if anything changed (the node then restarts)."""
    import ota
    data = ota.fetch_settings(host, cfg("OTA_PORT", 8080))
    if not data:
        return False
    sid = str(data.get("id", ""))[:64]
    if not sid or sid == ota.settings_applied():
        return False
    import webui
    changes, errors = webui.remote_changes(config, data["settings"])
    for k, why in errors.items():
        log("setting from the station ignored:", k, why)
    if changes:
        webui.write_config("config.py", changes)
    with open(ota.SETTINGS_DONE, "w") as f:
        f.write(sid)
    log("settings from the station applied:", ", ".join(sorted(changes)) or "no changes")
    return bool(changes)


def has_ca():
    try:
        open("ca.py").close()
        return True
    except OSError:
        return False


STATION = {"host": None}   # the address that last worked (the saved IP, or the station's name)


def is_ip(host):
    parts = host.split(".")
    return len(parts) == 4 and all(p.isdigit() for p in parts)


def station_hosts():
    """Where to look for the station: its address, the fallback (its IP), then its
    certificate name. A short name (no dots) is tried as it is (some routers know it)
    and with the local domain added: the Pico can't add the router's domain itself."""
    domain = (cfg("MQTT_DOMAIN", None) or "").strip(".")
    hosts = []
    for h in (config.MQTT_HOST, cfg("MQTT_FALLBACK", None), cfg("MQTT_SERVER_NAME", None)):
        if not h:
            continue
        names = [h]
        if domain and "." not in h:
            names.append(h + "." + domain)
        for n in names:
            if n not in hosts:
                hosts.append(n)
    return hosts


def cert_name(host):
    """The name to check the station's certificate against. The certificate always has
    the station's short hostname, so for a full name that's its first part."""
    name = cfg("MQTT_SERVER_NAME", None)
    if name:
        return name
    return host if is_ip(host) else host.split(".")[0]


def connect_station():
    """A logged-in MQTT client. Raises OSError with a readable reason."""
    try:
        import ca
    except ImportError:
        raise OSError("ca.py missing on the Pico: upload pico-setup.json from the station's "
                      "Pico setup (or run sudo weatherctl lite-ca > ca.py there and copy it here)")
    der = pem_to_der(ca.CA)
    err = None
    for host in station_hosts():
        c = Client(cfg("CLIENT_ID", cfg("HOSTNAME", "weather-lite")), host, cfg("MQTT_PORT", 8883),
                   config.MQTT_USER, config.MQTT_PASSWORD, ca_der=der,
                   server_name=cert_name(host))
        try:
            c.connect()
        except OSError as e:
            if "refused the login" in str(e):
                raise OSError("the station refused the Pico's MQTT login: wrong password or user. "
                              "Upload a new pico-setup.json")
            err = e   # can't reach this address: try the next one
            try:
                c.disconnect()
            except Exception:
                pass
            continue
        if host != config.MQTT_HOST:
            log("station reached at", host, "instead of", config.MQTT_HOST)
        STATION["host"] = host
        return c
    raise OSError("can't reach the station at %s:%s: %s" % (
        " or ".join(station_hosts()), cfg("MQTT_PORT", 8883), err))


def test_connection():
    """For the Test connection button: try the station now and say what happened."""
    try:
        wlan = network.WLAN(network.STA_IF)
        on_wifi = wlan.isconnected()
    except Exception:
        on_wifi = False
    if not on_wifi:
        return False, "Not connected to your Wi-Fi%s, so the station can't be tried." % (
            " (this is the setup hotspot)" if STATUS["mode"] == "setup" else "")
    try:
        connect_station().disconnect()
    except Exception as e:
        STATUS["error"] = str(e)
        return False, str(e)
    STATUS["error"] = None
    return True, "Connected to the station at %s:%s and logged in as %s. Readings will go through." % (
        STATION["host"], cfg("MQTT_PORT", 8883), config.MQTT_USER)


def update_report():
    """What the station's page shows about remote changes: the settings this node has
    applied, and a firmware update that was rolled back."""
    out = {}
    try:
        import ota
        sid = ota.settings_applied()
        if sid:
            out["settings_id"] = sid[:64]
        bad = ota.rolled_back_version()
        if bad:
            out["rolled_back"] = bad[:64]
    except Exception:
        pass
    return out


class SendError(OSError):
    """Sending stopped part way: .sent readings had been delivered."""
    sent = 0


def send(readings, rssi):
    """Send them all; returns how many. If the connection fails part way, raises a
    SendError that says how many got through, so only the rest are sent again."""
    c = connect_station()
    sent = 0
    version = firmware_version()
    extras = update_report()
    try:
        for r in readings:
            r["rssi"] = rssi
            r["firmware_version"] = version
            if extras:
                r.update(extras)
            c.publish(config.MQTT_TOPIC, json.dumps(r))
            sent += 1
    except Exception as e:
        err = SendError(str(e) or "the connection to the station failed")
        err.sent = sent
        raise err       # noqa: B904 - MicroPython has no exception chaining
    finally:
        try:
            c.disconnect()
        except Exception:      # everything was acknowledged: how the link closes doesn't matter
            pass
    return sent


def web_password():
    pw = cfg("WEB_PASSWORD", "")
    if len(pw) >= 8:
        return pw
    mqtt_pw = cfg("MQTT_PASSWORD", "")
    if len(mqtt_pw) >= 8 and mqtt_pw != "from weatherctl lite":
        return mqtt_pw
    return "weather123"


def get_status():
    now = ticks_ms()
    age_s = max(0, ticks_diff(now, STATUS["reading_ms"]) // 1000) if STATUS["reading_ms"] is not None else None
    return {
        "hostname": cfg("HOSTNAME", "weather-lite"),
        "reading": STATUS["reading"],
        "sensor": STATUS["sensor"],
        "reading_age_s": age_s,
        "last_send": STATUS["last_send"],
        "queued": len(load_queue()),
        "power": "usb" if ON_USB else "battery",
        "low_battery": STATUS["low_battery"],
        "mode": STATUS["mode"],
        "ip": STATUS["ip"],
        "mqtt": "%s:%s" % (cfg("MQTT_HOST", ""), cfg("MQTT_PORT", 8883)),
        "topic": cfg("MQTT_TOPIC", ""),
        "firmware": firmware_version(),
        "ca": has_ca(),
        "interval": INTERVAL,
        "uptime_s": max(0, ticks_diff(now, BOOT_MS) // 1000),
        "mem_free": gc.mem_free(),
        "rssi": STATUS["rssi"],
        "error": STATUS["error"],
        "log": LOGS,
    }


def run_once():
    """One wake. Returns (sleep_seconds, active_wlan_if_kept_awake)."""
    start = ticks_ms()
    state = load_state()
    slept = state.get("slept", INTERVAL)
    reading = {}
    STATUS["error"] = None

    # The battery first: below the cutoff nothing else runs.
    global ON_USB
    v = None if (ON_USB and cfg("BATTERY_PIN", 29) == 29) else battery_volts()
    was_on_usb = ON_USB
    ON_USB = usb_powered()
    if ON_USB or was_on_usb:
        restart_awake_timers()
    if ON_USB and cfg("BATTERY_PIN", 29) == 29:
        v = None

    queue = load_queue()
    for q in queue:
        q["age"] = q.get("age", 0) + slept

    cut = cut_off(v, state.get("cut", False)) if not ON_USB else False
    STATUS["cut_off"] = cut
    if cut != state.get("cut", False):
        log("battery cutoff:", "on, everything stopped" if cut else "off", v)
    if cut:
        STATUS["low_battery"] = True
        STATUS["error"] = "battery %.2f V: below %.2f V, stopped until it's back to %.2f V" % (
            v, CUTOFF_V, RESUME_BATTERY_V)
        if queue:
            save_queue(queue)   # keep their ages right for when it resumes
        cut_state = {"low": True, "cut": True, "slept": CUTOFF_SLEEP}
        if "battery_elapsed_ms" in state:
            cut_state["battery_elapsed_ms"] = state["battery_elapsed_ms"]
        if state != cut_state:
            save_state(cut_state)
        return CUTOFF_SLEEP, None

    try:
        reading.update(read_sensor())
        STATUS["reading_ms"] = ticks_ms()
    except Exception as e:
        log("sensor error:", e)
        STATUS["error"] = "sensor: %s" % e
        reading["error"] = "sensor"

    if v is not None:
        reading["battery_v"] = v
        pct = battery_percent(v, cfg("BATTERY", "liion"))
        if pct is not None:
            reading["battery_pct"] = pct
    reading["age"] = 0
    STATUS["reading"] = reading
    # With no reading from the sensor, say so instead (and don't keep it for later): the
    # station then shows a sensor problem, not a node that has gone quiet.
    batch = queue + [reading]

    low = low_battery(v, state.get("low", False)) if not ON_USB else False
    STATUS["low_battery"] = low
    if low != state.get("low", False):
        log("low-battery mode:", "on" if low else "off", v)
    if low:
        # One reading an hour, still sent, so the dashboard keeps showing the battery.
        save_queue(to_keep(batch))
        low_state = {"low": True, "slept": LOW_BATTERY_SLEEP}
        if "battery_elapsed_ms" in state:
            low_state["battery_elapsed_ms"] = state["battery_elapsed_ms"]
        if state != low_state:
            save_state(low_state)
    else:
        normal_state = {"low": False, "slept": INTERVAL}
        if "battery_elapsed_ms" in state:
            normal_state["battery_elapsed_ms"] = state["battery_elapsed_ms"]
        if state != normal_state:
            save_state(normal_state)

    interval = LOW_BATTERY_SLEEP if low else INTERVAL
    keep_awake = webui_awake()

    wlan = None
    sent = 0
    restart = False
    try:
        try:
            wlan = wifi_up(start, keep_awake=keep_awake)
        except TypeError as e:
            if "keep_awake" not in str(e):
                raise
            wlan = wifi_up(start)
        try:
            rssi = wlan.status("rssi")
        except Exception:
            rssi = None
        STATUS["rssi"] = rssi
        send_ok = True
        if batch:
            set_clock()
            gc.collect()
            try:
                sent = send(batch, rssi)
                STATUS["last_send"] = "just now (%d sent)" % sent
            except Exception as e:
                # Still check for a firmware update below (on USB power), so a node that
                # can't send can be fixed by one. On battery, save the energy instead.
                send_ok = False
                sent = getattr(e, "sent", 0)
                log("network/send failed:", e)
                if STATUS["error"] is None:
                    STATUS["error"] = str(e)
        if cfg("OTA_ENABLED", True) and (ON_USB or (send_ok and battery_ok_for_updates(v))):
            host = STATION["host"] or config.MQTT_HOST
            try:
                restart = apply_remote_settings(host)
            except Exception as se:
                log("settings from the station skipped/failed:", se)
            try:
                import ota
                log("checking OTA...")
                if ota.check(host, cfg("OTA_PORT", 8080), reboot=False):
                    restart = True
            except Exception as oe:
                log("OTA check skipped/failed:", oe)
    except Exception as e:
        log("network/send failed:", e)
        if STATUS["error"] is None:
            STATUS["error"] = str(e)
        if keep_awake:
            try:
                connected = wlan is not None and wlan.isconnected()
            except Exception:
                connected = False
            if not connected:
                if wlan is not None:
                    wifi_down(wlan)
                wlan = start_setup_ap()
    finally:
        if not keep_awake and wlan is not None:
            wifi_down(wlan)
            wlan = None

    if batch:
        rest = to_keep(batch[sent:])
        save_queue(rest)
        log("sent:", sent, "queued:", len(rest))
    if restart:   # new firmware or settings: restart now the queue is saved
        log("restarting to apply the update")
        time.sleep_ms(200)
        machine.reset()
    return interval, wlan


def sleep_ms_until_next(start, seconds):
    used = ticks_diff(ticks_ms(), start)
    return max(5000, seconds * 1000 - used)


def usb_powered():
    try:
        return machine.Pin("WL_GPIO2", machine.Pin.IN).value() == 1
    except Exception:
        return False


def pending_update():
    try:
        open("ota-pending.json").close()
        return True
    except OSError:
        return False


def confirm_update():
    """A wake finished on new firmware: it works, so boot.py has nothing to undo."""
    try:
        import ota
        ver = ota.confirm()
        if ver:
            log("firmware", ver, "is working")
        bad = ota.rolled_back_version()
        if bad and STATUS["error"] is None:
            STATUS["error"] = "firmware %s didn't work and was rolled back" % bad
    except Exception as e:
        log("update check:", e)


def maintenance_mode():
    if machine.Pin(cfg("MAINTENANCE_PIN", 22), machine.Pin.IN, machine.Pin.PULL_UP).value() == 0:
        print("Maintenance jumper fitted: not running. Remove it and reset to run.")
        return True
    return False


def main():
    if maintenance_mode():
        return
    server = None
    while True:
        start = ticks_ms()
        seconds = INTERVAL
        wlan = None
        try:
            seconds, wlan = run_once()
        except Exception as e:
            log("error:", e)
            STATUS["error"] = str(e)
            if pending_update():
                # New firmware that can't finish a wake: restart, so boot.py counts it
                # and puts the previous firmware back after a few tries.
                time.sleep_ms(500)
                machine.reset()
        else:
            confirm_update()
        wait = sleep_ms_until_next(start, seconds)
        awake = webui_awake()
        if not awake:
            if wlan is not None:
                wifi_down(wlan)
            save_battery_elapsed(wait)
            machine.deepsleep(wait)
        if not hasattr(time, "ticks_add"):
            time.sleep_ms(wait)
        if server is None:
            import webui
            pw = web_password()
            server = webui.Server(
                config,
                pw,
                get_status,
                actions={"clear_queue": lambda: save_queue([]), "test": test_connection},
            )
        print("Web UI ready at http://%s (user: admin, pass: %s)" % (STATUS["ip"], pw))
        if ON_USB or timed_awake_active(DEBUG, DEBUG_TIMEOUT_MINUTES) or \
                timed_awake_active(WEBUI_ALWAYS_ON, WEBUI_TIMEOUT_MINUTES):
            print("Staying awake. Ctrl+C for the REPL; next reading in %d s." % (wait // 1000))
        else:
            print("Web UI available during startup troubleshooting window.")
        now = ticks_ms()
        deadline = ticks_add(now, wait)
        if awake and not ON_USB:
            remaining = awake_remaining_ms()
            if remaining is None:
                remaining = wait
            if remaining < wait:
                deadline = ticks_add(now, max(0, remaining))
        action = server.serve(deadline)
        if action == "reboot":
            time.sleep_ms(300)
            machine.reset()


if __name__ == "__main__":
    main()