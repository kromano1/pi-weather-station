#!/usr/bin/env python3
"""Draws the pin-level wiring diagrams in docs/images/:

  wiring-full.png          full station: Pi 4 + PoE HAT, ADS1115, BME688, anemometer
  wiring-lite-battery.png  Lite, 2 x AA: Pico 2 W + BME688
  wiring-lite-solar.png    Lite, solar: Pico 2 W + BME688 + Harbor Freight 57681 panel

Run from the repo root:  python3 tools/wiring_diagrams.py
"""
import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch

OUT = os.path.join(os.path.dirname(__file__), "..", "docs", "images")
W, H = 2000, 1200

# wire colours, matching the Adafruit STEMMA QT cable where it applies
RED, BLACK, BLUE, YELLOW = "#d03b2f", "#333333", "#2e6db4", "#d9a400"
PURPLE, GREEN, GREY = "#6b2f8a", "#1d8348", "#888888"
# box styles: (fill, edge, title colour)
STY = {
    "board":  ("#e4eef9", "#2e6db4", "#1b3f6b"),
    "sensor": ("#e3f4e9", "#1d8348", "#14532d"),
    "power":  ("#fdecea", "#c0392b", "#7b241c"),
    "part":   ("#fff4e0", "#c98a16", "#7a4f05"),
    "note":   ("#ffffff", "#888888", "#333333"),
    "adc":    ("#efe7f6", "#6b2f8a", "#4a1f60"),
}


class Fig:
    def __init__(self, title, legend):
        self.f = plt.figure(figsize=(W / 100, H / 100), dpi=100)
        self.ax = self.f.add_axes([0, 0, 1, 1])
        self.ax.set_xlim(0, W)
        self.ax.set_ylim(H, 0)
        self.ax.axis("off")
        self.text(60, 70, title, 30, "#222222", bold=True)
        self.text(60, 125, legend, 17, "#555555")

    def text(self, x, y, s, size=15, color="#333333", bold=False, ha="left", va="center"):
        self.ax.text(x, y, s, fontsize=size, color=color, ha=ha, va=va,
                     fontweight="bold" if bold else "normal", family="DejaVu Sans")

    def box(self, x, y, w, h, kind, title, sub=(), dashed=False):
        fill, edge, tcol = STY[kind]
        self.ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0,rounding_size=14",
                                         fc=fill, ec=edge, lw=2.5, ls="--" if dashed else "-"))
        self.text(x + w / 2, y + 34, title, 19, tcol, bold=True, ha="center")
        for i, s in enumerate(sub):
            self.text(x + w / 2, y + 68 + i * 28, s, 14, edge, ha="center")

    def region(self, x, y, w, h, label):
        self.ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0,rounding_size=20",
                                         fc="#f6f6f4", ec=GREY, lw=2, ls=(0, (6, 4))))
        self.text(x + 24, y + 32, label, 18, "#444444", bold=True)

    def pin(self, x, y, label, side):
        """A pin label just inside a board's edge; side is 'l' or 'r'."""
        self.ax.plot([x], [y], "o", ms=7, color="#444444", zorder=5)
        if side == "l":
            self.text(x + 14, y, label, 13.5, "#222222")
        else:
            self.text(x - 14, y, label, 13.5, "#222222", ha="right")

    def wire(self, pts, color, label=None, at=0, dy=-13, dashed=False, lw=3.2):
        xs, ys = zip(*pts)
        self.ax.plot(xs, ys, color=color, lw=lw, solid_capstyle="round",
                     ls=(0, (7, 5)) if dashed else "-", zorder=3)
        if label:
            (x1, y1), (x2, y2) = pts[at], pts[at + 1]
            self.text((x1 + x2) / 2, (y1 + y2) / 2 + dy, label, 13, color, ha="center")

    def save(self, name):
        path = os.path.join(OUT, name)
        self.f.savefig(path, dpi=100)
        plt.close(self.f)
        print("wrote", os.path.normpath(path))


def qt_bus(d, x_from, x_to, ys, labels=("3V3", "GND", "SDA", "SCL"), name=None):
    """Four straight STEMMA QT wires from x_from to x_to at the given y's."""
    for y, c, l in zip(ys, (RED, BLACK, BLUE, YELLOW), labels):
        d.wire([(x_from, y), (x_to, y)], c)
    if name:
        d.text((x_from + x_to) / 2, ys[0] - 26, name, 13, BLUE, ha="center")


# --------------------------------------------------------------------------- full
def full():
    d = Fig("Full station wiring",
            "Red = power · Black = ground · Blue/Yellow = I²C SDA/SCL (STEMMA QT) · "
            "Purple = wind signal · Green dashed = network")
    d.region(330, 180, 1210, 820, "Outdoor enclosure (IP65 box, 160 × 160 × 90 mm)")

    # Pi 4 with HAT + breakout
    d.box(380, 250, 420, 440, "board", "Raspberry Pi 4",
          ("+ Waveshare PoE HAT (C)", "+ Pi STEMMA QT breakout", "(on GPIO pins 1–6)"))
    py = [440, 490, 540, 590]
    for y, l in zip(py, ("3V3 · pin 1", "GND · pin 6", "SDA · pin 3", "SCL · pin 5")):
        d.pin(800, y, l + "  QT", "r")
    d.pin(380, 470, "HAT 12 V +", "l")
    d.pin(380, 530, "HAT 12 V −", "l")
    d.pin(740, 690, "Ethernet", "r")

    # ADS1115
    d.box(1020, 330, 420, 330, "adc", "ADS1115 ADC", ("I²C 0x48",))
    for y, l in zip(py, ("VDD  QT", "GND  QT", "SDA  QT", "SCL  QT")):
        d.pin(1020, y, l, "l")
    d.pin(1020, 630, "A0", "l")
    qt_bus(d, 800, 1020, py, name="100 mm QT")

    # BME688 outside, in the shield
    d.box(1640, 300, 300, 360, "sensor", "BME688", ("in the radiation shield", "I²C 0x77"))
    for y, l in zip(py, ("VIN", "GND", "SDA", "SCL")):
        d.pin(1640, y, l, "l")
    qt_bus(d, 1440, 1640, py)
    d.text(1540, 410, "400 mm QT", 13, BLUE, ha="center")
    d.text(1590, 690, "QT cable leaves the box", 13, "#555555", ha="center")
    d.text(1590, 715, "through a PG7 gland", 13, "#555555", ha="center")

    # Wagos + anemometer
    d.box(40, 740, 270, 190, "sensor", "Anemometer", ("Adafruit #1733", "outside, on the mast"))
    d.box(400, 760, 300, 200, "part", "Wago 221-412 × 3")
    d.text(420, 845, "brown 12 V", 14, RED)
    d.text(420, 880, "black GND", 14, BLACK)
    d.text(420, 915, "blue signal", 14, PURPLE)
    d.wire([(310, 845), (415, 845)], RED)
    d.wire([(310, 880), (415, 880)], BLACK)
    d.wire([(310, 915), (415, 915)], PURPLE)
    d.wire([(380, 470), (345, 470), (345, 845)], RED)
    d.wire([(380, 530), (365, 530), (365, 880)], BLACK)
    d.text(322, 610, "12 V +", 13, RED, ha="right")
    d.text(322, 640, "12 V −", 13, BLACK, ha="right")
    d.wire([(700, 915), (960, 915), (960, 630), (1020, 630)], PURPLE, "A0 (0.4–2.0 V)", at=0, dy=-16)

    # network
    d.wire([(740, 690), (740, 1060)], GREEN, dashed=True)
    d.text(755, 1025, "Cat6 through the V3210 gland", 13, GREEN)
    d.box(540, 1060, 400, 110, "note", "PoE switch port", ("802.3af/at, one outdoor Cat6",))
    d.box(1140, 1060, 600, 110, "note", "Indoor Pi Zero 2 W + Rainbow HAT",
          ("readings over MQTT (Wi-Fi/LAN)",))
    d.wire([(940, 1115), (1140, 1115)], GREEN, "MQTT", dashed=True)
    d.box(1600, 790, 340, 160, "note", "Check first", ("12 V polarity on the HAT", "i2cdetect -y 1:", "0x48 and 0x77"))
    d.save("wiring-full.png")


# --------------------------------------------------------------------------- Lite: Pico parts shared by both
def pico_core(d, power_note, box_x=560):
    d.region(box_x, 180, 1380 - box_x, 900, "IP65 junction box (about 100 × 68 × 50 mm)")
    d.box(640, 250, 420, 760, "board", "Pico 2 W", ("MicroPython", "deep-sleeps on battery"))
    left = {"VSYS · 39": 380, "GND · 38": 440}
    right = {"GP6 (power) · 9": 380, "GND · 38": 440, "GP4 (SDA) · 6": 500, "GP5 (SCL) · 7": 560}
    for l, y in left.items():
        d.pin(640, y, l, "l")
    for l, y in right.items():
        d.pin(1060, y, l, "r")
    # BME688 in the shield, above the box
    d.box(1560, 250, 380, 370, "sensor", "BME688", ("in the radiation shield", "on the lite-base rails"))
    ys = [380, 440, 500, 560]
    for y, l in zip(ys, ("VIN", "GND", "SDA", "SCL")):
        d.pin(1560, y, l, "l")
    qt_bus(d, 1060, 1560, ys)
    d.text(1220, 350, "STEMMA QT cable, ≥ 300 mm", 13, BLUE, ha="center")
    d.text(1220, 600, "out through a PG7 gland;", 13, "#555555", ha="center")
    d.text(1220, 625, "end cut, soldered to the Pico", 13, "#555555", ha="center")
    # USB: no jumper needed
    d.ax.plot([850], [1010], "o", ms=7, color="#444444", zorder=5)
    d.text(850, 985, "USB", 13.5, "#222222", ha="center")
    d.box(150, 860, 380, 150, "note", "Plugged into USB?", ("it stays awake (no deep sleep):", "Thonny Stop / Ctrl+C for the REPL"))
    d.box(1460, 870, 480, 190, "note", "Config (config.py)", power_note)


def lite_battery():
    d = Fig("Lite station wiring: battery (2 × AA)",
            "Red = power · Black = ground · Blue/Yellow = I²C SDA/SCL (STEMMA QT)")
    pico_core(d, box_x=40, power_note=("BATTERY = \"aa2\"", "BATTERY_PIN = 29 (GP29 reads VSYS)",
                             "BATTERY_OFFSET = 0.25", "(the diode's drop)"))
    d.box(80, 300, 330, 220, "power", "2 × AA holder", ("lithium AA (Energizer L91)", "inside the box"))
    d.box(150, 600, 230, 120, "part", "1N5817", ("Schottky diode",))
    d.text(265, 745, "stripe towards the Pico", 13, "#7a4f05", ha="center")
    d.wire([(410, 380), (470, 380), (470, 630), (380, 630)], RED, "+", at=0, dy=-14)
    d.wire([(380, 690), (540, 690), (540, 380), (640, 380)], RED, "to VSYS", at=2, dy=-14)
    d.wire([(410, 440), (640, 440)], BLACK, "−", dy=-14)
    d.box(1460, 680, 480, 130, "note", "No diode?", ("take the batteries out", "before plugging in USB"))
    d.save("wiring-lite-battery.png")


def lite_solar():
    d = Fig("Lite station wiring: solar (Harbor Freight 57681 panel)",
            "Red = power · Black = ground · Blue/Yellow = I²C SDA/SCL (STEMMA QT) · "
            "Orange = panel")
    pico_core(d, power_note=("BATTERY = \"liion\"", "BATTERY_PIN = 29 (GP29 reads VSYS)",
                           "BATTERY_OFFSET = 0.25 (the diode's drop)",
                           "Option B: BATTERY_PIN = 26, OFFSET = 0"))
    d.region(30, 180, 500, 640, "Panel's own box (option A)")
    d.box(70, 240, 420, 120, "part", "Solar cells", ("~5–6 V in sun",))
    d.box(70, 420, 420, 120, "part", "Light's charger board", ("keeps charging the cell",))
    d.box(70, 600, 260, 155, "power", "18650 holder", ("2000 mAh Li-ion", "tap the + and − tabs"))
    d.box(370, 605, 145, 95, "part", "1N5817", ("diode",))
    ORANGE = "#e67e22"
    d.wire([(230, 360), (230, 420)], ORANGE)
    d.wire([(330, 360), (330, 420)], ORANGE)
    d.wire([(150, 540), (150, 600)], RED)
    d.wire([(250, 540), (250, 600)], BLACK)
    # lamp cable from the holder tabs to the Pico, + through the diode (without it,
    # USB power on VSYS would charge the cell with no 4.2 V cut-off)
    d.wire([(330, 650), (370, 650)], RED)
    d.wire([(515, 650), (550, 650), (550, 380), (640, 380)], RED)
    d.wire([(330, 727), (575, 727), (575, 440), (640, 440)], BLACK)
    d.text(280, 776, "diode: stripe towards the Pico", 13, "#7a4f05", ha="center")
    d.text(280, 1040, "No diode? Unplug the cell before USB", 14, RED, bold=True, ha="center")
    d.text(280, 801, "lamp cable: + to VSYS, − to GND", 14, "#333333", ha="center")
    d.box(1460, 650, 480, 190, "note", "Option B: bq25185 charger",
          ("panel → charger IN, cell → BAT", "charger OUT → VSYS / GND",
           "cell + →100k→ GP26 →100k→ AGND"))
    d.box(560, 1095, 1380, 95, "note", "Check with a meter",
          ("~3.7 V on the lamp cable, panel covered or not · the cell stops at ~4.2 V after a sunny day",))
    d.save("wiring-lite-solar.png")


if __name__ == "__main__":
    full()
    lite_battery()
    lite_solar()
