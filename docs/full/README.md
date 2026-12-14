# Full station

<sub>[Docs](../README.md) › Full station</sub>

The full build: a **Raspberry Pi 4** in a box on a pole, powered and networked by one PoE cable, with a **BME688** in a radiation shield and an **anemometer** on top. An optional **Pi Zero 2 W + Rainbow HAT** (or [another screen](../software/display.md#which-screen)) shows the readings indoors.

![Assembled station](../images/print/assembled.jpg)

Only want temperature, humidity and pressure, without a cable outside? See the **[Lite station](../lite/README.md)** instead.

## Build it in this order

1. **[Parts and wiring](hardware.md):** what to buy, how it's wired, the enclosure and cooling. Also as a Word document: [parts-list.docx](parts-list.docx).
2. **[Print the parts](../../hardware/3d-print/README.md):** radiation shield, box bracket, wedges, anemometer adapter and display tray. Support-free, for a 256 mm bed; the ready-made plates are in `plates/full/`.
3. **[Assemble](assembly.md):** the shield, the box, the anemometer and the pole, step by step.
4. **[Install the software](../software/install.md):** the outdoor station first, then the indoor display.

![Wiring](../images/system.png)

## Main parts

| Part | Notes |
|---|---|
| Raspberry Pi 4 + Waveshare PoE HAT (C) | One Cat6 cable for power and data; the HAT's 12 V header powers the anemometer |
| Adafruit BME688 (#5046) | In a radiation shield, on a 400 mm STEMMA QT cable |
| Adafruit ADS1115 (#1085) | Reads the anemometer's 0.4–2.0 V signal on A0 |
| Adafruit anemometer (#1733) | Analog voltage output, 7–24 V supply |
| Adafruit Pi STEMMA QT Breakout (#6365) | Qwiic port on the Pi's GPIO header |
| Pi Zero 2 W, Zero W or Zero WH + Pimoroni Rainbow HAT (or [another screen](../software/display.md#which-screen)) | Optional indoor display |

The full list, with sources and the box hardware, is in [hardware.md](hardware.md).
