# Pi Weather Station - Lite node (Raspberry Pi Pico 2 W + BME688, BME680, BME280 or BMP280).
#
# Every INTERVAL seconds: wake, read the sensor and the battery, join Wi-Fi,
# send the reading to the station's MQTT broker over TLS, then sleep with the
# radio off. Readings that can't be sent are kept (up to a day) and sent later
# with their age, so the station stores them at the right time.
#
# Settings live in config.py (copy config_example.py); the broker's CA
# certificate in ca.py (sudo weatherctl lite-ca > ca.py on the station).
import gc
import json
import time

import machine
import network

import config
from mqtt_lite import Client, pem_to_der

QUEUE_FILE = "queue.json"
STATE_FILE = "state.json"           # low-battery mode and how long the last sleep was
MAX_QUEUE = 288                     # a day at 5-minute readings (12 days in low-battery mode)
AWAKE_LIMIT_MS = 45000              # give up and sleep if a wake takes longer than this


def cfg(name, default):
    return getattr(config, name, default)


INTERVAL = max(60, int(cfg("INTERVAL", 300)))

# Low-battery mode (Li-ion only by default). Below LOW_BATTERY_V the node stops using
# Wi-Fi, the biggest part of its power use, and wakes only every LOW_BATTERY_SLEEP
# seconds to log a reading. It goes back to normal once the cell is back up to
# RESUME_BATTERY_V, and sends what it logged. This slows the drain on a cell with no
# protection circuit during a long dark spell; deep sleep itself still draws a little.
_LOW_DEFAULTS = {"liion": (3.30, 3.50), "aa2": (None, None)}
_low_def = _LOW_DEFAULTS.get(cfg("BATTERY", "liion"), (None, None))
LOW_BATTERY_V = cfg("LOW_BATTERY_V", _low_def[0])
RESUME_BATTERY_V = cfg("RESUME_BATTERY_V", _low_def[1] if _low_def[1] else (LOW_BATTERY_V or 0) + 0.2)
LOW_BATTERY_SLEEP = max(INTERVAL, int(cfg("LOW_BATTERY_SLEEP", 3600)))
DEBUG = cfg("DEBUG", False)
ON_USB = False                      # set each wake by run_once()


def log(*a):
    if DEBUG:
        print(*a)


def battery_volts():
    """Battery voltage.
    BATTERY_PIN = 29 (default): the Pico's own VSYS/3 divider. On the Pico 2 W, GPIO29 is
    shared with the wireless chip and reads VSYS only while GPIO25 is high, so this runs
    before Wi-Fi starts.
    BATTERY_PIN = 26/27/28: your own divider from the cell (two 100k resistors: ratio 2),
    for the solar build, where the charger's output isn't the battery voltage while the
    panel is charging."""
    try:
        pin = cfg("BATTERY_PIN", 29)
        if pin == 29:
            machine.Pin(25, machine.Pin.OUT, value=1)
            ratio = 3.0
        else:
            ratio = cfg("BATTERY_DIVIDER", 2.0)
        machine.Pin(pin, machine.Pin.IN, pull=None)
        adc = machine.ADC(pin - 26)
        raw = sum(adc.read_u16() for _ in range(8)) / 8
        return round(raw * ratio * 3.3 / 65535 + cfg("BATTERY_OFFSET", 0.0), 2)
    except Exception as e:
        log("battery read failed", e)
        return None


# Rough charge curves (volts at the Pico's VSYS -> percent), lowest first.
# "liion": one Li-ion/LiPo cell behind a charger (solar build).
# "aa2":   two lithium AA cells in series (Energizer Ultimate Lithium): flat for most
#          of their life, then a quick drop, so treat the middle as approximate.
CURVES = {
    "liion": ((3.30, 0), (3.50, 8), (3.65, 20), (3.75, 40), (3.85, 60), (3.95, 75), (4.10, 95), (4.20, 100)),
    "aa2": ((2.10, 0), (2.50, 5), (2.80, 20), (2.95, 45), (3.05, 70), (3.20, 90), (3.40, 100)),
}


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
    """Find the sensor and return its driver. Bosch chips answer at 0x77 or 0x76 and say
    what they are in register 0xD0: 0x61 = BME688/BME680, 0x60 = BME280, 0x58 = BMP280.
    SENSOR_ADDRESS (or the older BME688_ADDRESS) in config.py pins the address; otherwise
    both are tried."""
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


def read_sensor():
    i2c = machine.I2C(cfg("I2C_ID", 0), sda=machine.Pin(cfg("I2C_SDA", 4)),
                      scl=machine.Pin(cfg("I2C_SCL", 5)), freq=100000)
    sensor = open_sensor(i2c)
    if sensor.name in ("bme688", "bme680"):
        first = sensor.read(gas=False)      # the heater setting depends on the air temperature
        r = sensor.read(heater_c=cfg("HEATER_C", 320), heater_ms=cfg("HEATER_MS", 150),
                        ambient_c=first["temp_c"], gas=cfg("GAS", True))
    else:
        r = sensor.read()
    log("sensor", sensor.name)
    r["temp_c"] += cfg("TEMP_OFFSET", 0.0)
    # Readings the chip doesn't make (humidity on a BMP280, gas on a BME280) are left out.
    return {k: (round(v, 2) if isinstance(v, float) else v) for k, v in r.items() if v is not None}


def load_queue():
    try:
        with open(QUEUE_FILE) as f:
            q = json.load(f)
        return q if isinstance(q, list) else []
    except (OSError, ValueError):
        return []


def save_queue(q):
    import os
    if not q:
        try:
            os.remove(QUEUE_FILE)
        except OSError:
            pass
        return
    with open(QUEUE_FILE, "w") as f:
        json.dump(q[-MAX_QUEUE:], f)


def load_state():
    try:
        with open(STATE_FILE) as f:
            s = json.load(f)
        return s if isinstance(s, dict) else {}
    except (OSError, ValueError):
        return {}


def save_state(state):
    try:
        with open(STATE_FILE, "w") as f:
            json.dump(state, f)
    except OSError as e:
        log("state not saved", e)


def low_battery(v, was_low):
    """Hysteresis: go low below LOW_BATTERY_V, stay low until RESUME_BATTERY_V."""
    if LOW_BATTERY_V is None or v is None:
        return False
    return v < (RESUME_BATTERY_V if was_low else LOW_BATTERY_V)


def wifi_up(start):
    wlan = network.WLAN(network.STA_IF)
    wlan.active(True)
    try:
        wlan.config(pm=0xA11140)    # power-save mode while connected
    except Exception:
        pass
    host = cfg("HOSTNAME", "weather-lite")
    try:
        network.hostname(host)
    except Exception:
        pass
    wlan.connect(config.WIFI_SSID, config.WIFI_PASSWORD)
    while not wlan.isconnected():
        if wlan.status() < 0 or time.ticks_diff(time.ticks_ms(), start) > AWAKE_LIMIT_MS - 15000:
            raise OSError("Wi-Fi failed (status %d)" % wlan.status())
        time.sleep_ms(100)
    log("wifi", wlan.ifconfig()[0])
    return wlan


def wifi_down(wlan):
    try:
        wlan.disconnect()
        wlan.active(False)
        wlan.deinit()
    except Exception:
        pass


def set_clock():
    """TLS needs the real date to check the broker's certificate."""
    import ntptime
    ntptime.host = cfg("NTP_HOST", "pool.ntp.org")
    for _ in range(3):
        try:
            ntptime.settime()
            return True
        except Exception:
            time.sleep_ms(300)
    return False


def send(readings, rssi):
    import ca
    c = Client(cfg("CLIENT_ID", "weather-lite"), config.MQTT_HOST, cfg("MQTT_PORT", 8883),
               config.MQTT_USER, config.MQTT_PASSWORD, ca_der=pem_to_der(ca.CA),
               server_name=cfg("MQTT_SERVER_NAME", None))
    c.connect()
    sent = 0
    try:
        for r in readings:
            r["rssi"] = rssi
            c.publish(config.MQTT_TOPIC, json.dumps(r))
            sent += 1
    finally:
        c.disconnect()
    return sent


def run_once():
    """One wake. Returns how many seconds to sleep before the next one."""
    start = time.ticks_ms()
    state = load_state()
    slept = state.get("slept", INTERVAL)
    reading = {}
    try:
        reading.update(read_sensor())
    except Exception as e:
        log("sensor", e)
        reading["error"] = "sensor"
    global ON_USB
    # Already awake on USB from the last loop: the wireless chip is up, so GPIO29 can't
    # be read (and on USB it only shows the USB supply anyway).
    v = None if (ON_USB and cfg("BATTERY_PIN", 29) == 29) else battery_volts()
    ON_USB = usb_powered()
    if ON_USB and cfg("BATTERY_PIN", 29) == 29:
        v = None   # VSYS is the USB supply, not the battery: don't report or act on it
    if v is not None:
        reading["battery_v"] = v
        pct = battery_percent(v, cfg("BATTERY", "liion"))
        if pct is not None:
            reading["battery_pct"] = pct
    reading["age"] = 0

    queue = load_queue()
    # Everything already queued is now one sleep older.
    for q in queue:
        q["age"] = q.get("age", 0) + slept
    batch = queue + ([reading] if "temp_c" in reading else [])

    low = low_battery(v, state.get("low", False)) if not ON_USB else False
    if low != state.get("low", False):
        log("low-battery mode", "on" if low else "off", v)
    if low:
        # Log the reading, skip Wi-Fi, sleep long. Sent once the cell recovers.
        save_queue(batch)
        if state != {"low": True, "slept": LOW_BATTERY_SLEEP}:
            save_state({"low": True, "slept": LOW_BATTERY_SLEEP})
        return LOW_BATTERY_SLEEP
    if state != {"low": False, "slept": INTERVAL}:
        save_state({"low": False, "slept": INTERVAL})
    if not batch:
        return INTERVAL

    wlan = None
    sent = 0
    try:
        wlan = wifi_up(start)
        set_clock()
        try:
            rssi = wlan.status("rssi")
        except Exception:
            rssi = None
        gc.collect()
        sent = send(batch, rssi)
    except Exception as e:
        log("send failed", e)
    finally:
        if wlan is not None:
            wifi_down(wlan)
    save_queue(batch[sent:])
    log("sent", sent, "queued", len(batch) - sent)
    return INTERVAL


def sleep_ms_until_next(start, seconds):
    used = time.ticks_diff(time.ticks_ms(), start)
    return max(5000, seconds * 1000 - used)


def usb_powered():
    """True when USB power (VBUS) is present. On the Pico W / 2 W, VBUS sense is on the
    wireless chip (WL_GPIO2), so this powers that chip up: call it only after the battery
    has been measured on GPIO29. Batteries and the solar charger feed VSYS, not VBUS, so
    this is only true with a USB cable plugged in."""
    try:
        return machine.Pin("WL_GPIO2", machine.Pin.IN).value() == 1
    except Exception:
        return False


def maintenance_mode():
    """GP22 jumpered to GND at power-up: don't run or sleep, so you can reach the
    REPL over USB to change files (Thonny, mpremote)."""
    if machine.Pin(cfg("MAINTENANCE_PIN", 22), machine.Pin.IN, machine.Pin.PULL_UP).value() == 0:
        print("Maintenance jumper fitted: not running. Remove it and reset to run.")
        return True
    return False


def main():
    """On battery or solar: one reading, then deep sleep. On USB power (or with DEBUG):
    keep taking readings on the same schedule but stay awake, so the REPL stays
    reachable. Press Ctrl+C (Thonny's Stop) to get the prompt and edit files."""
    if maintenance_mode():
        return
    # (No LED: on the Pico 2 W it's driven by the wireless chip, which must stay off
    # until the battery has been measured.)
    while True:
        start = time.ticks_ms()
        seconds = INTERVAL
        try:
            seconds = run_once()
        except Exception as e:  # never stay awake because of a bug: sleep and try again
            log("error", e)
        wait = sleep_ms_until_next(start, seconds)
        if not (ON_USB or DEBUG):
            machine.deepsleep(wait)
        print("On USB power: staying awake. Ctrl+C for the REPL; next reading in %d s." % (wait // 1000))
        time.sleep_ms(wait)


if __name__ == "__main__":
    main()
