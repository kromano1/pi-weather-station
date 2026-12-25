# Parts and wiring

<sub>[Docs](../README.md) › [Full station](README.md) › Parts and wiring</sub>

This is the full station. For the battery or solar Pico 2 W build without wind sensors, see **[Lite station guide](../lite/README.md)**.

![Main parts](../images/parts.png)

## Parts (one station)

### Electronics

| Part | Source | Notes |
|---|---|---|
| Raspberry Pi 4 | — | Outdoor unit |
| Waveshare PoE HAT (C) | Amazon / Waveshare | 802.3af/at; 5 V to the Pi, 12 V 2 A header for the anemometer; stacking GPIO header |
| Adafruit BME688 (#5046) | Adafruit | Temperature, humidity, pressure, VOC gas |
| Adafruit ADS1115 (#1085) | Adafruit | Header pins must be soldered for the A0 jumper |
| Adafruit anemometer (#1733) | Adafruit | 0.4 V calm to 2.0 V at 32.4 m/s; 7–24 V supply |
| Adafruit Pi STEMMA QT Breakout (#6365) | Mouser 485-6365 | Qwiic port on GPIO pins 1–6 |
| STEMMA QT cable, 100 mm (#4210) | Mouser 485-4210 | Breakout to ADS1115 |
| STEMMA QT cable, 400 mm (#5385) | Mouser 485-5385 | ADS1115 to BME688 |
| Premium F/M jumper wires (#1954) | Mouser 485-1954 | 3 used |
| WAGO 221-412 lever connectors ×3 | Mouser 1089-221412VE00-2500 | 12 V, GND, signal |
| Pi Zero 2 W, Zero W or Zero WH + Pimoroni Rainbow HAT (#3354) | — | Optional indoor display; needs a GPIO header (the WH comes with one). On a Zero W or WH use the 32-bit Raspberry Pi OS Lite. Or another screen instead of the HAT: touchscreen/HDMI, Inky e-paper, Waveshare 2.13inch Touch e-Paper HAT, 128x64 OLED or Display HAT Mini (see [Which screen](../software/display.md#which-screen)); the 3D-printed tray fits the Rainbow HAT only |

### Enclosure and mounting

| Part | Notes |
|---|---|
| Raculety WW2038 white IP65 ABS box, 160 × 160 × 90 mm (inside 151 × 151 × 83 mm) | Stainless lid screws, brass inserts, floor bosses |
| Heyco V3210 (PG9, 4.6–7.9 mm) | Cat6 entry |
| Essentra CGS-PG7-1-BK (PG7) | Anemometer cable |
| Heyco V3207 (PG7, 2.9–6.4 mm) | Qwiic cable |
| Amphenol VENT-PS1YBK-N8001 (M12, ePTFE) | Pressure equalisation, low on a side wall |
| 1.5–2 mm aluminium plate, ~135 × 135 mm | Mounting plate and heat spreader, screwed to the floor bosses |
| M2.5 nylon standoffs, #4/M3 self-tappers, VHB tape, tie mounts, Velcro, desiccant | |
| Radiation shield, box bracket, wedges and anemometer adapter | 3D-printed: [hardware/3d-print](../../hardware/3d-print/README.md) |
| 1-1/4" EMT pole, 4 × M4 self-tapping screws (box), 4 × M5 bolts (anemometer) | Full list in [assembly guide](assembly.md#hardware) |
| Outdoor Cat6, RJ45 plugs, PoE surge protector | |

## Wiring

![System wiring](../images/system.png)

Pin by pin:

![Full station wiring, pin by pin](../images/wiring-full.png)

| From | To | Via |
|---|---|---|
| Pi GPIO pins 1–6 (through the PoE HAT stacking header) | Pi STEMMA QT Breakout | Push-fit |
| Breakout QT port | ADS1115 QT port | 100 mm QT cable |
| ADS1115 second QT port | BME688 in the shield | 400 mm QT cable, through the V3207 |
| PoE HAT (C) 12 V header + | Wago 1 ← anemometer brown | F/M jumper |
| PoE HAT (C) 12 V header − | Wago 2 ← anemometer black | F/M jumper |
| Anemometer blue (signal) | Wago 3 → ADS1115 A0 | F/M jumper (female end on A0) |
| PoE switch port | Pi Ethernet | Outdoor Cat6 through the V3210, plug crimped inside the box |

Check the polarity marking on the PoE HAT (C)'s 12 V header before connecting the anemometer. I²C addresses: ADS1115 0x48, BME688 0x77 (`i2cdetect -y 1`).

### Wind vane (optional)

A wind vane goes on a spare ADS1115 input; A1 is the installer's suggestion. Without one, the indoor display shows the online wind direction instead.

- **Reed-switch vane** (SparkFun SEN-15901 / Argent 80422 style, two wires, 16 directions): one wire to GND, the other to A1, and a 10 kΩ resistor from A1 to the ADS1115's 3.3 V (VDD). (Either vane wire can go to either place, but the resistor must go to 3.3 V, not GND: the other way round every direction reads wrong.) The vane's resistors and the 10 kΩ make a voltage divider; the station matches the reading to the nearest of the 16 positions.
- **Potentiometer vane, or one with a 0–3.3 V output:** wiper or output to A1, ends to 3.3 V and GND (keep the output under 3.3 V; a 0–5 V vane needs a divider).

Run `sudo weatherctl reconfigure`, answer **yes** to the wind-vane question, and give the input, the vane type, the pull-up (10000) and an offset in degrees if the vane's N mark doesn't face north (for example 90 if N points east). The settings go in `/etc/weather/weather.conf` as `WIND_VANE_CHANNEL`, `WIND_VANE_TYPE`, `WIND_VANE_PULLUP`, `WIND_VANE_SUPPLY_V` and `WIND_VANE_OFFSET`. Each reading stores `wind_dir_deg`, the average direction over the interval weighted by wind speed (so the vane's drift in calm air counts little), and Home Assistant gets a *Wind direction* sensor.

## Enclosure

![Enclosure layout](../images/enclosure.png)

- All cable entries on the bottom face: 15.2 mm hole for the V3210, ~12.5 mm for the PG7s. Vent low on a side wall.
- Feed the Cat6 through its gland before crimping the plug.
- If the thin Qwiic cable doesn't grip, wrap it with self-amalgamating tape where the seal sits.
- Fix the aluminium plate to the floor bosses (never drill the box floor); mount the Pi and ADS1115 on nylon standoffs; stick the Wagos down with VHB tape; anchor cables with tie mounts 2–3 cm inside each gland.
- Drip loop on every cable. Desiccant on Velcro, replaced yearly.

## Mounting and cooling

Step-by-step assembly with the printed parts: [assembly guide](assembly.md).

![Mast layout](../images/mast.png)

- Anemometer at the top of the mast, clear of the roofline.
- Radiation shield on the pole just below and behind the box; the printed parts put the sensor about 34 cm of cable from the box, so the 400 mm cable reaches.
- Box on the shady side of the pole if you can. It's white, so it doesn't need a sun shield.
- The installer can cap the CPU at 1.0 GHz and turn off Bluetooth (and Wi-Fi when on Ethernet). The dashboard shows CPU temperature and throttling.
