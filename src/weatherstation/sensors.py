"""Hardware access for the outdoor station.

Kept separate from the publisher so the conversions can be tested without
any hardware attached.
"""
from __future__ import annotations

import math
import threading
from pathlib import Path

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


class Sensors:
    """BME688 + ADS1115 on I2C bus 1."""

    def __init__(self, bme_address: int, ads_address: int, ads_channel: int, vane_channel: int = -1):
        # Imported here so tests and the web app don't need the drivers.
        import adafruit_bme680
        from adafruit_ads1x15 import ads1115, ads1x15
        from adafruit_ads1x15.analog_in import AnalogIn

        i2c = LinuxI2C(1)
        self.bme = adafruit_bme680.Adafruit_BME680_I2C(i2c, address=bme_address)
        self.ads = ads1115.ADS1115(i2c, address=ads_address)
        # Gain 1 = +/-4.096 V, so anemometer gusts above 2.048 V aren't clipped.
        self.ads.gain = 1
        pins = (ads1x15.Pin.A0, ads1x15.Pin.A1, ads1x15.Pin.A2, ads1x15.Pin.A3)
        self.wind = AnalogIn(self.ads, pins[ads_channel])
        self.vane = AnalogIn(self.ads, pins[vane_channel]) if vane_channel >= 0 else None

    def wind_voltage(self) -> float:
        return self.wind.voltage

    def vane_voltage(self) -> float | None:
        """The wind vane's input, or None without one (see vane.py)."""
        return self.vane.voltage if self.vane is not None else None

    def environment(self) -> dict:
        return {
            "temp_c": self.bme.temperature,
            "humidity": self.bme.relative_humidity,
            "pressure_hpa": self.bme.pressure,
            "gas_ohms": self.bme.gas,
        }
