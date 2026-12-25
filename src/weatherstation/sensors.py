"""Hardware access for the outdoor station.

Kept separate from the publisher so the conversions can be tested without
any hardware attached.
"""
from __future__ import annotations

import logging
import math
import threading
import time
from pathlib import Path

log = logging.getLogger("weather-publisher")

THROTTLE_SYSFS = Path("/sys/devices/platform/soc/soc:firmware/get_throttled")
THERMAL = Path("/sys/class/thermal/thermal_zone0/temp")


def volts_to_ms(v: float, v_min: float, v_max: float, wind_max: float) -> float:
    """Adafruit #1733: linear from v_min (calm) to v_max (wind_max m/s)."""
    if not math.isfinite(v) or v <= v_min:
        return 0.0
    return (v - v_min) / (v_max - v_min) * wind_max


def sea_level_hpa(station_hpa: float, temp_c: float, altitude_m: float) -> float:
    """Reduce station pressure to sea level (hypsometric formula)."""
    return station_hpa * (1 - (0.0065 * altitude_m) /
                          (temp_c + 0.0065 * altitude_m + 273.15)) ** -5.257


def cpu_temp_c() -> float | None:
    try:
        return int(THERMAL.read_text().strip()) / 1000.0
    except (OSError, ValueError):
        return None


def throttled_flags() -> int | None:
    """Raspberry Pi firmware throttle bitmask (0 = healthy).

    Read from sysfs so no subprocess or extra device access is needed.
    """
    try:
        raw = THROTTLE_SYSFS.read_text().strip()
    except OSError:
        return None
    try:
        return int(raw, 16)
    except ValueError:
        return None


class LinuxI2C:
    """Minimal CircuitPython-style I2C bus on top of smbus2.

    Adafruit's sensor drivers only need these five methods. Using smbus2
    directly avoids Blinka's board detection and GPIO libraries, so the
    service needs access to /dev/i2c-1 and nothing else.
    """

    def __init__(self, bus: int = 1):
        from smbus2 import SMBus, i2c_msg
        self._bus = SMBus(bus)
        self._msg = i2c_msg
        self._lock = threading.Lock()

    def try_lock(self) -> bool:
        return self._lock.acquire(blocking=False)

    def unlock(self) -> None:
        self._lock.release()

    def writeto(self, address, buffer, *, start=0, end=None):
        data = bytes(buffer[start:end])
        if not data:
            self._bus.write_quick(address)  # bus probe
            return
        self._bus.i2c_rdwr(self._msg.write(address, data))

    def readfrom_into(self, address, buffer, *, start=0, end=None):
        end = len(buffer) if end is None else end
        msg = self._msg.read(address, end - start)
        self._bus.i2c_rdwr(msg)
        buffer[start:end] = bytes(list(msg))

    def writeto_then_readfrom(self, address, buffer_out, buffer_in, *, out_start=0,
                              out_end=None, in_start=0, in_end=None):
        in_end = len(buffer_in) if in_end is None else in_end
        w = self._msg.write(address, bytes(buffer_out[out_start:out_end]))
        r = self._msg.read(address, in_end - in_start)
        self._bus.i2c_rdwr(w, r)  # repeated start between write and read
        buffer_in[in_start:in_end] = bytes(list(r))

    def deinit(self):
        self._bus.close()


class SensorError(OSError):
    """A sensor isn't answering."""


class Device:
    """One I2C chip that may be missing, or stop and start answering. It's opened on
    first use and opened again after an error (a chip that lost power needs its settings
    written again). The log says when it stops and when it's back, not every try."""
    RETRY = 30.0          # seconds between tries while it stays silent
    REMIND = 3600.0       # say it again this often

    def __init__(self, name: str, open_, clock=time.monotonic):
        self.name, self.open, self.clock = name, open_, clock
        self.dev = None
        self.fails = 0
        self.next = self.said = 0.0

    def read(self, fn):
        """fn(device). Raises SensorError if the chip isn't answering."""
        now = self.clock()
        if self.dev is None and self.fails > 1 and now < self.next:
            raise SensorError(f"{self.name} not answering")
        try:
            if self.dev is None:
                self.dev = self.open()
            out = fn(self.dev)
        except Exception as e:   # noqa: BLE001 - the drivers raise ValueError and RuntimeError too
            self.dev = None
            self.fails += 1
            self.next = now + self.RETRY
            if self.fails == 2 or (self.fails > 2 and now - self.said >= self.REMIND):
                log.warning("%s not answering (%s); carrying on without it and trying again every %d s",
                            self.name, e, self.RETRY)
                self.said = now
            raise SensorError(f"{self.name}: {e}") from e
        if self.fails > 1:
            log.info("%s answering again", self.name)
        self.fails = 0
        return out


class Sensors:
    """BME688 + ADS1115 on I2C bus 1. Either can be missing: the other carries on."""

    def __init__(self, bme_address: int, ads_address: int, ads_channel: int, vane_channel: int = -1):
        self.i2c = None
        self.addresses = (bme_address, ads_address)
        self.channels = (ads_channel, vane_channel)
        self.bme = Device("BME688", self._open_bme)
        self.ads = Device("ADS1115 (wind)", self._open_ads)

    def _bus(self) -> LinuxI2C:
        if self.i2c is None:
            self.i2c = LinuxI2C(1)
        return self.i2c

    # The drivers are imported here so tests and the web app don't need them.
    def _open_bme(self):
        import adafruit_bme680
        return adafruit_bme680.Adafruit_BME680_I2C(self._bus(), address=self.addresses[0])

    def _open_ads(self):
        """(anemometer input, wind vane input or None)"""
        from adafruit_ads1x15 import ads1115, ads1x15
        from adafruit_ads1x15.analog_in import AnalogIn
        ads = ads1115.ADS1115(self._bus(), address=self.addresses[1])
        # Gain 1 = +/-4.096 V, so anemometer gusts above 2.048 V aren't clipped.
        ads.gain = 1
        pins = (ads1x15.Pin.A0, ads1x15.Pin.A1, ads1x15.Pin.A2, ads1x15.Pin.A3)
        wind, vane = self.channels
        return AnalogIn(ads, pins[wind]), AnalogIn(ads, pins[vane]) if vane >= 0 else None

    def wind_voltage(self) -> float:
        return self.ads.read(lambda inputs: inputs[0].voltage)

    def vane_voltage(self) -> float | None:
        """The wind vane's input, or None without one (see vane.py)."""
        return self.ads.read(lambda inputs: inputs[1].voltage if inputs[1] is not None else None)

    def environment(self) -> dict:
        return self.bme.read(lambda bme: {
            "temp_c": bme.temperature,
            "humidity": bme.relative_humidity,
            "pressure_hpa": bme.pressure,
            "gas_ohms": bme.gas,
        })
