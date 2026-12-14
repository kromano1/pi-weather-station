"""Waveshare 2.13inch Touch e-Paper HAT (V3 and V4): 250x122 black/white e-paper on
SPI with partial refresh, and a GT1151 capacitive touch panel on I2C (0x14).

Adapted from Waveshare's Touch_e-Paper_HAT Python demo (epd2in13_V4.py, gt1151.py,
epdconfig.py), https://github.com/waveshare/Touch_e-Paper_HAT, which is:

    MIT License. Copyright (c) 2021 waveshare.
    Permission is hereby granted, free of charge, to any person obtaining a copy of
    this software and associated documentation files (the "Software"), to deal in the
    Software without restriction, including without limitation the rights to use,
    copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the
    Software, and to permit persons to whom the Software is furnished to do so,
    subject to the following conditions: The above copyright notice and this
    permission notice shall be included in all copies or substantial portions of the
    Software. THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND.

Changes from the demo: the pins and buses are opened when a driver is created, not
on import; GPIO is RPi.GPIO (rpi-lgpio on newer kernels, as the Rainbow HAT uses)
instead of gpiozero; waiting on the panel has a time limit; and a full refresh
writes both RAM buffers, so the partial refreshes after it have a base to work from.
The V3 and V4 panels take the same commands (Waveshare: V4 is completely compatible
with V3). The older V2 panel is different and isn't supported.
"""
from __future__ import annotations

import logging
import time

log = logging.getLogger("weather-display")

# BCM pins on the HAT
RST, DC, BUSY = 17, 25, 24      # e-paper (CS is the SPI's CE0, GPIO 8)
TRST = 22                       # touch controller reset (low = reset); INT (GPIO 27) unused
TOUCH_ADDRESS = 0x14

WIDTH, HEIGHT = 122, 250        # the panel's own orientation (portrait)
LINE_BYTES = (WIDTH + 7) // 8   # 16: rows are padded to whole bytes
BUFFER_BYTES = LINE_BYTES * HEIGHT


class EPaperError(OSError):
    pass


def to_buffer(img) -> bytes:
    """A 250x122 (landscape) or 122x250 picture as the panel's bytes: 1 bit a pixel,
    1 = white, in the panel's portrait orientation (Waveshare's getbuffer)."""
    if img.size == (HEIGHT, WIDTH):
        img = img.rotate(270, expand=True)
    elif img.size == (WIDTH, HEIGHT):
        img = img.rotate(180, expand=True)
    else:
        raise ValueError(f"picture must be {HEIGHT}x{WIDTH}, not {img.size[0]}x{img.size[1]}")
    if img.mode != "1":
        img = img.convert("L").point(lambda v: 255 if v > 127 else 0, "1")
    buf = bytearray(img.tobytes("raw"))
    assert len(buf) == BUFFER_BYTES
    pad = (1 << (LINE_BYTES * 8 - WIDTH)) - 1       # the 6 bits past pixel 122 in each row
    for i in range(LINE_BYTES - 1, BUFFER_BYTES, LINE_BYTES):
        buf[i] |= pad                                # white, though off the panel anyway
    return bytes(buf)


class EPD213:
    """The e-paper panel."""

    BUSY_TIMEOUT = 15.0

    def __init__(self, gpio=None, spi=None):
        if gpio is None:
            import RPi.GPIO as gpio  # noqa: N813
        if spi is None:
            import spidev
            spi = spidev.SpiDev()
            spi.open(0, 0)
        self.gpio, self.spi = gpio, spi
        spi.max_speed_hz = 10_000_000
        spi.mode = 0
        gpio.setmode(gpio.BCM)
        gpio.setwarnings(False)
        gpio.setup(RST, gpio.OUT)
        gpio.setup(DC, gpio.OUT)
        gpio.setup(BUSY, gpio.IN)
        self.awake = False

    # -- low level ----------------------------------------------------------------
    def _cmd(self, c: int):
        self.gpio.output(DC, 0)
        self.spi.writebytes([c])

    def _data(self, data):
        self.gpio.output(DC, 1)
        if isinstance(data, int):
            data = [data]
        data = bytes(data)
        for i in range(0, len(data), 4096):           # spidev's default buffer size
            self.spi.writebytes2(data[i:i + 4096])

    def _wait(self):
        end = time.monotonic() + self.BUSY_TIMEOUT
        while self.gpio.input(BUSY) == 1:              # 1 = busy
            if time.monotonic() > end:
                self.awake = False             # start it from scratch next time
                raise EPaperError("the e-paper stayed busy (is the HAT seated, and SPI on?)")
            time.sleep(0.01)

    def _reset(self, long: bool = True):
        g = self.gpio
        if long:
            g.output(RST, 1)
            time.sleep(0.02)
        g.output(RST, 0)
        time.sleep(0.002 if long else 0.001)
        g.output(RST, 1)
        time.sleep(0.02 if long else 0.001)

    def _window(self):
        self._cmd(0x01)                     # driver output control: 250 gate lines
        self._data([0xF9, 0x00, 0x00])
        self._cmd(0x11)                     # data entry: x then y, both increasing
        self._data(0x03)
        self._cmd(0x44)                     # RAM x range, in bytes
        self._data([0, (WIDTH - 1) >> 3])
        self._cmd(0x45)                     # RAM y range
        self._data([0, 0, (HEIGHT - 1) & 0xFF, (HEIGHT - 1) >> 8])
        self._cmd(0x4E)                     # RAM x, y counters to 0, 0
        self._data(0)
        self._cmd(0x4F)
        self._data([0, 0])

    # -- the panel ----------------------------------------------------------------
    def init(self):
        """Full start-up, needed after power-on or deep sleep."""
        self._reset()
        self._wait()
        self._cmd(0x12)                     # software reset
        self._wait()
        self._window()
        self._cmd(0x3C)                     # border waveform
        self._data(0x05)
        self._cmd(0x21)                     # display update control
        self._data([0x00, 0x80])
        self._cmd(0x18)                     # internal temperature sensor
        self._data(0x80)
        self._wait()
        self.awake = True

    def show_full(self, buf: bytes):
        """Full refresh (flashes, about 2 s). Writes both RAM buffers, so it is also
        the base image for the partial refreshes that follow."""
        if not self.awake:
            self.init()
        self._cmd(0x24)
        self._data(buf)
        self._cmd(0x26)
        self._data(buf)
        self._cmd(0x22)
        self._data(0xF7)
        self._cmd(0x20)
        self._wait()

    def show_partial(self, buf: bytes):
        """Partial refresh: no flash, under a second, leaves slight ghosting until the
        next full refresh."""
        if not self.awake:
            self.show_full(buf)
            return
        self._reset(long=False)
        self._window()
        self._cmd(0x3C)
        self._data(0x80)
        self._cmd(0x24)
        self._data(buf)
        self._cmd(0x22)
        self._data(0xFF)
        self._cmd(0x20)
        self._wait()

    def sleep(self):
        """Deep sleep (keeps the picture). init() or show_full() wakes it."""
        self._cmd(0x10)
        self._data(0x01)
        self.awake = False
        time.sleep(0.1)

    def close(self):
        try:
            self.sleep()
        finally:
            try:
                self.spi.close()
            except OSError:
                pass


class GT1151:
    """The touch panel. poll() reads its status register (not the INT pin, whose
    pulses are too short to catch by polling) and returns:
      None                    nothing new since the last poll
      []                      no finger on the panel (it was lifted)
      [(x, y, size), ...]     the fingers on the panel
    x runs 0-121 across the short side, y 0-249 along the long side."""

    def __init__(self, gpio=None, bus=None, address: int = TOUCH_ADDRESS):
        if gpio is None:
            import RPi.GPIO as gpio  # noqa: N813
        if bus is None:
            try:
                from smbus2 import SMBus
            except ImportError:
                from smbus import SMBus
            bus = SMBus(1)
        self.gpio, self.bus, self.address = gpio, bus, address
        gpio.setmode(gpio.BCM)
        gpio.setwarnings(False)
        gpio.setup(TRST, gpio.OUT)
        self.reset()
        self.version = self._read(0x8140, 4)          # also checks it answers
        log.info("touch panel GT1151 found, id %s", bytes(self.version).decode("ascii", "replace"))

    def reset(self):
        g = self.gpio
        for v in (1, 0, 1):
            g.output(TRST, v)
            time.sleep(0.1)

    def _read(self, reg: int, n: int) -> list[int]:
        self.bus.write_byte_data(self.address, reg >> 8, reg & 0xFF)
        return [int(self.bus.read_byte(self.address)) for _ in range(n)]

    def _write(self, reg: int, value: int):
        self.bus.write_word_data(self.address, reg >> 8, (reg & 0xFF) | ((value & 0xFF) << 8))

    def poll(self):
        status = self._read(0x814E, 1)[0]
        if not status & 0x80:                          # no new report
            return None
        count = status & 0x0F
        points = []
        if 1 <= count <= 5:
            raw = self._read(0x814F, count * 8)
            for i in range(count):
                b = raw[8 * i:8 * i + 8]
                points.append((b[1] | b[2] << 8, b[3] | b[4] << 8, b[5] | b[6] << 8))
        self._write(0x814E, 0)                         # done: the panel may report again
        return points

    def close(self):
        try:
            self.bus.close()
        except OSError:
            pass
