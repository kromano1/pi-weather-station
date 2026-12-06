# Minimal BME280 / BMP280 driver for MicroPython (also runs under CPython for tests).
# One forced-mode measurement: temperature, pressure and (BME280 only) humidity.
# Compensation follows the floating-point formulas in Bosch's BME280 and BMP280
# datasheets. Neither chip has a gas sensor.
import time

CHIP_IDS = {0x60: "bme280", 0x58: "bmp280", 0x56: "bmp280", 0x57: "bmp280"}


def _s8(v):
    return v - 256 if v > 127 else v


def _s16(v):
    return v - 65536 if v > 32767 else v


def _sleep_ms(ms):
    time.sleep_ms(ms) if hasattr(time, "sleep_ms") else time.sleep(ms / 1000)


class BME280:
    def __init__(self, i2c, address=0x77):
        self.i2c = i2c
        self.addr = address
        chip = self._read(0xD0, 1)[0]
        if chip not in CHIP_IDS:
            raise OSError("BME280/BMP280 not found at 0x%02x" % address)
        self.name = CHIP_IDS[chip]
        self.has_humidity = self.name == "bme280"
        self._write(0xE0, 0xB6)  # soft reset
        _sleep_ms(10)
        self._load_calibration()
        self.t_fine = None

    # ---- bus ------------------------------------------------------------------
    def _read(self, reg, n):
        return self.i2c.readfrom_mem(self.addr, reg, n)

    def _write(self, reg, val):
        self.i2c.writeto_mem(self.addr, reg, bytes([val]))

    # ---- calibration ----------------------------------------------------------
    def _load_calibration(self):
        c = self._read(0x88, 24)    # 0x88..0x9F

        def u16(i):
            return c[i + 1] << 8 | c[i]

        self.t1, self.t2, self.t3 = u16(0), _s16(u16(2)), _s16(u16(4))
        self.p1 = u16(6)
        self.p2, self.p3, self.p4, self.p5, self.p6, self.p7, self.p8, self.p9 = (
            _s16(u16(i)) for i in range(8, 24, 2))
        if self.has_humidity:
            self.h1 = self._read(0xA1, 1)[0]
            h = self._read(0xE1, 7)     # 0xE1..0xE7
            self.h2 = _s16(h[1] << 8 | h[0])
            self.h3 = h[2]
            self.h4 = _s8(h[3]) * 16 | (h[4] & 0x0F)
            self.h5 = _s8(h[5]) * 16 | (h[4] >> 4)
            self.h6 = _s8(h[6])

    # ---- compensation (floating point, Bosch reference) ------------------------
    def comp_temp(self, adc):
        var1 = (adc / 16384.0 - self.t1 / 1024.0) * self.t2
        var2 = (adc / 131072.0 - self.t1 / 8192.0) ** 2 * self.t3
        self.t_fine = var1 + var2
        return self.t_fine / 5120.0

    def comp_press(self, adc):
        var1 = self.t_fine / 2.0 - 64000.0
        var2 = var1 * var1 * self.p6 / 32768.0
        var2 = var2 + var1 * self.p5 * 2.0
        var2 = var2 / 4.0 + self.p4 * 65536.0
        var1 = (self.p3 * var1 * var1 / 524288.0 + self.p2 * var1) / 524288.0
        var1 = (1.0 + var1 / 32768.0) * self.p1
        if var1 == 0:
            return 0.0
        p = 1048576.0 - adc
        p = (p - var2 / 4096.0) * 6250.0 / var1
        var1 = self.p9 * p * p / 2147483648.0
        var2 = p * self.p8 / 32768.0
        return p + (var1 + var2 + self.p7) / 16.0   # Pa

    def comp_hum(self, adc):
        h = self.t_fine - 76800.0
        h = (adc - (self.h4 * 64.0 + self.h5 / 16384.0 * h)) * (
            self.h2 / 65536.0 * (1.0 + self.h6 / 67108864.0 * h * (1.0 + self.h3 / 67108864.0 * h)))
        h = h * (1.0 - self.h1 * h / 524288.0)
        return min(100.0, max(0.0, h))

    # ---- measurement ---------------------------------------------------------
    def read(self, **_ignored):
        """One forced-mode measurement. Same dict as the BME688 driver; humidity is
        None on a BMP280 and gas_ohms is always None."""
        self._write(0xF5, 0x00)                     # IIR filter off
        if self.has_humidity:
            self._write(0xF2, 0x01)                 # humidity x1 (takes effect on the 0xF4 write)
        self._write(0xF4, (0x02 << 5) | (0x03 << 2) | 0x01)   # T x2, P x4, forced mode
        _sleep_ms(25)                               # about 20 ms at these settings
        for _ in range(50):
            if not self._read(0xF3, 1)[0] & 0x08:   # measuring bit clear
                break
            _sleep_ms(5)
        else:
            raise OSError("%s measurement timed out" % self.name.upper())
        d = self._read(0xF7, 8)                     # 0xF7..0xFE
        p_adc = (d[0] << 12) | (d[1] << 4) | (d[2] >> 4)
        t_adc = (d[3] << 12) | (d[4] << 4) | (d[5] >> 4)
        temp = self.comp_temp(t_adc)
        return {
            "temp_c": temp,
            "pressure_hpa": self.comp_press(p_adc) / 100.0,
            "humidity": self.comp_hum(d[6] << 8 | d[7]) if self.has_humidity else None,
            "gas_ohms": None,
        }
