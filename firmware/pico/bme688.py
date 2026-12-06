# Minimal BME688 / BME680 driver for MicroPython (also runs under CPython for tests).
# One forced-mode measurement: temperature, humidity, pressure and raw gas
# resistance. Compensation follows the floating-point formulas in Bosch's
# BME68x datasheet / BME68x-Sensor-API. The two chips share a chip ID; the variant
# register tells them apart, and only the gas reading differs.
import time

CHIP_ID = 0x61


def _s8(v):
    return v - 256 if v > 127 else v


def _s16(v):
    return v - 65536 if v > 32767 else v


class BME688:
    def __init__(self, i2c, address=0x77):
        self.i2c = i2c
        self.addr = address
        if self._read(0xD0, 1)[0] != CHIP_ID:
            raise OSError("BME688 not found at 0x%02x" % address)
        self._write(0xE0, 0xB6)  # soft reset
        time.sleep_ms(10) if hasattr(time, "sleep_ms") else time.sleep(0.01)
        self.variant = self._read(0xF0, 1)[0]  # 1 = BME688 ("high" gas variant), 0 = BME680
        self.name = "bme688" if self.variant == 1 else "bme680"
        self._load_calibration()
        self.t_fine = None

    # ---- bus ------------------------------------------------------------------
    def _read(self, reg, n):
        return self.i2c.readfrom_mem(self.addr, reg, n)

    def _write(self, reg, val):
        self.i2c.writeto_mem(self.addr, reg, bytes([val]))

    # ---- calibration ----------------------------------------------------------
    def _load_calibration(self):
        c1 = self._read(0x8A, 23)   # 0x8A..0xA0
        c2 = self._read(0xE1, 14)   # 0xE1..0xEE

        def a(reg):
            return c1[reg - 0x8A]

        def b(reg):
            return c2[reg - 0xE1]

        self.t1 = b(0xEA) << 8 | b(0xE9)
        self.t2 = _s16(a(0x8B) << 8 | a(0x8A))
        self.t3 = _s8(a(0x8C))
        self.p1 = a(0x8F) << 8 | a(0x8E)
        self.p2 = _s16(a(0x91) << 8 | a(0x90))
        self.p3 = _s8(a(0x92))
        self.p4 = _s16(a(0x95) << 8 | a(0x94))
        self.p5 = _s16(a(0x97) << 8 | a(0x96))
        self.p6 = _s8(a(0x99))
        self.p7 = _s8(a(0x98))
        self.p8 = _s16(a(0x9D) << 8 | a(0x9C))
        self.p9 = _s16(a(0x9F) << 8 | a(0x9E))
        self.p10 = a(0xA0)
        self.h1 = b(0xE3) << 4 | (b(0xE2) & 0x0F)
        self.h2 = b(0xE1) << 4 | (b(0xE2) >> 4)
        self.h3 = _s8(b(0xE4))
        self.h4 = _s8(b(0xE5))
        self.h5 = _s8(b(0xE6))
        self.h6 = b(0xE7)
        self.h7 = _s8(b(0xE8))
        self.g1 = _s8(b(0xED))
        self.g2 = _s16(b(0xEC) << 8 | b(0xEB))
        self.g3 = _s8(b(0xEE))
        self.res_heat_range = (self._read(0x02, 1)[0] >> 4) & 0x03
        self.res_heat_val = _s8(self._read(0x00, 1)[0])
        self.range_sw_err = _s8(self._read(0x04, 1)[0] & 0xF0) // 16    # BME680 gas only

    # ---- compensation (floating point, Bosch reference) ------------------------
    def comp_temp(self, adc):
        var1 = (adc / 16384.0 - self.t1 / 1024.0) * self.t2
        var2 = (adc / 131072.0 - self.t1 / 8192.0) ** 2 * (self.t3 * 16.0)
        self.t_fine = var1 + var2
        return self.t_fine / 5120.0

    def comp_press(self, adc):
        var1 = self.t_fine / 2.0 - 64000.0
        var2 = var1 * var1 * (self.p6 / 131072.0)
        var2 = var2 + var1 * self.p5 * 2.0
        var2 = var2 / 4.0 + self.p4 * 65536.0
        var1 = ((self.p3 * var1 * var1) / 16384.0 + self.p2 * var1) / 524288.0
        var1 = (1.0 + var1 / 32768.0) * self.p1
        calc = 1048576.0 - adc
        if var1 == 0:
            return 0.0
        calc = ((calc - var2 / 4096.0) * 6250.0) / var1
        var1 = self.p9 * calc * calc / 2147483648.0
        var2 = calc * (self.p8 / 32768.0)
        var3 = (calc / 256.0) ** 3 * (self.p10 / 131072.0)
        return calc + (var1 + var2 + var3 + self.p7 * 128.0) / 16.0   # Pa

    def comp_hum(self, adc):
        tc = self.t_fine / 5120.0
        var1 = adc - (self.h1 * 16.0 + (self.h3 / 2.0) * tc)
        var2 = var1 * ((self.h2 / 262144.0) * (1.0 + (self.h4 / 16384.0) * tc
                                               + (self.h5 / 1048576.0) * tc * tc))
        var3 = self.h6 / 16384.0
        var4 = self.h7 / 2097152.0
        h = var2 + (var3 + var4 * tc) * var2 * var2
        return min(100.0, max(0.0, h))

    @staticmethod
    def comp_gas_high(adc, gas_range):
        var1 = 262144 >> gas_range
        var2 = (adc - 512) * 3 + 4096
        return 1000000.0 * var1 / var2

    # BME680 ("low" gas variant): per-range correction from Bosch's lookup tables
    _K1 = (0.0, 0.0, 0.0, 0.0, 0.0, -1.0, 0.0, -0.8, 0.0, 0.0, -0.2, -0.5, 0.0, -1.0, 0.0, 0.0)
    _K2 = (0.0, 0.0, 0.0, 0.0, 0.1, 0.7, 0.0, -0.8, -0.1, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)

    def comp_gas_low(self, adc, gas_range):
        var1 = 1340.0 + 5.0 * self.range_sw_err
        var2 = var1 * (1.0 + self._K1[gas_range] / 100.0)
        var3 = 1.0 + self._K2[gas_range] / 100.0
        return 1.0 / (var3 * 0.000000125 * (1 << gas_range) * ((adc - 512.0) / var2 + 1.0))

    def heater_res(self, target_c, ambient_c):
        var1 = self.g1 / 16.0 + 49.0
        var2 = (self.g2 / 32768.0) * 0.0005 + 0.00235
        var3 = self.g3 / 1024.0
        var4 = var1 * (1.0 + var2 * (target_c - 25.0))
        var5 = var4 + var3 * ambient_c
        r = 3.4 * (var5 * (4.0 / (4.0 + self.res_heat_range))
                   * (1.0 / (1.0 + self.res_heat_val * 0.002)) - 25.0)
        return max(0, min(255, int(r)))

    @staticmethod
    def heater_duration(ms):
        if ms >= 0xFC0:
            return 0xFF
        factor = 0
        while ms > 0x3F:
            ms //= 4
            factor += 1
        return ms + factor * 64

    # ---- measurement ---------------------------------------------------------
    def read(self, heater_c=320, heater_ms=150, ambient_c=20.0, gas=True):
        """One forced-mode measurement. Returns a dict, gas_ohms None if not valid."""
        self._write(0x72, 0x02)                     # humidity x2
        self._write(0x75, 0x00)                     # IIR filter off
        if gas:
            self._write(0x5A, self.heater_res(heater_c, ambient_c))
            self._write(0x64, self.heater_duration(heater_ms))
            self._write(0x70, 0x00)                 # heater on
            self._write(0x71, 0x20 if self.variant == 1 else 0x10)   # run_gas, profile 0
        else:
            self._write(0x70, 0x08)                 # heater off
            self._write(0x71, 0x00)
        self._write(0x74, (0x04 << 5) | (0x03 << 2) | 0x01)   # T x8, P x4, forced mode
        deadline = time.ticks_add(time.ticks_ms(), 1500) if hasattr(time, "ticks_ms") else None
        while True:
            status = self._read(0x1D, 1)[0]
            if status & 0x80:
                break
            if deadline is not None and time.ticks_diff(deadline, time.ticks_ms()) < 0:
                raise OSError("BME688 measurement timed out")
            time.sleep_ms(10) if hasattr(time, "sleep_ms") else time.sleep(0.01)
        d = self._read(0x1F, 15)                    # 0x1F..0x2D
        p_adc = (d[0] << 12) | (d[1] << 4) | (d[2] >> 4)
        t_adc = (d[3] << 12) | (d[4] << 4) | (d[5] >> 4)
        h_adc = (d[6] << 8) | d[7]
        temp = self.comp_temp(t_adc)
        out = {
            "temp_c": temp,
            "pressure_hpa": self.comp_press(p_adc) / 100.0,
            "humidity": self.comp_hum(h_adc),
            "gas_ohms": None,
        }
        if gas:
            if self.variant == 1:
                g_msb, g_lsb = d[13], d[14]         # 0x2C, 0x2D
            else:
                g_msb, g_lsb = d[11], d[12]         # 0x2A, 0x2B (BME680)
            valid = (g_lsb & 0x20) and (g_lsb & 0x10)
            if valid:
                adc = (g_msb << 2) | (g_lsb >> 6)
                if self.variant == 1:
                    out["gas_ohms"] = self.comp_gas_high(adc, g_lsb & 0x0F)
                else:
                    out["gas_ohms"] = self.comp_gas_low(adc, g_lsb & 0x0F)
        return out
