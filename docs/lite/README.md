# Lite station

<sub>[Docs](../README.md) › Lite station</sub>

A smaller, cheaper build for anyone who doesn't need wind or rain: one **BME688** (temperature, humidity, pressure and gas) on a **Raspberry Pi Pico 2 W**, running from **two AA batteries or a small solar panel**. No mains power or network cable goes outside.

The Pico wakes every 5 minutes, takes a reading, sends it over Wi-Fi and goes back to sleep. Indoors, **the Pi Zero 2 W with the display runs everything else**:
- the station software
- the dashboard
- history and forecasts
- the indoor display itself (Rainbow HAT or [another screen](../software/display.md#which-screen))
- Home Assistant and the [exports](../software/exports.md), including daily backups to a NAS share (`sudo weatherctl exports` on the Pi Zero)

That's the same as the full build, with wind left out. There is no second computer.

![Lite station](../images/print/lite-assembled.jpg)

| | Full station | Lite station |
|---|---|---|
| Outdoors | Pi 4, PoE HAT, ADS1115, anemometer, BME688 | Pico 2 W, BME688, batteries or solar |
| Measures | Temperature, humidity, pressure, gas, **wind and gusts** | Temperature, humidity, pressure, gas |
| Power outside | PoE (network cable) | AA batteries (2 lithium, or 3 or 6 alkaline or NiMH), or a solar panel and 18650 cell |
| Readings | Every 60 s | Every 5 min (adjustable) |
| Indoors | Pi Zero 2 W + Rainbow HAT or another screen (optional) | Pi Zero 2 W + Rainbow HAT or another screen: the display **and** the station software |
| Parts cost | See [parts and wiring](../full/hardware.md) | **about $54–66** |

![Dashboard for a Lite station](../images/lite-dashboard.jpg)

The dashboard hides the wind cards and replaces the Pi's CPU temperature with the node's battery level.

## 1. Parts

Prices are approximate (US, late 2026). Choose **battery** or **solar**.

### Both versions

| Part | Price | Notes |
|---|---|---|
| Raspberry Pi Pico 2 W | $7 | With headers is easiest |
| Adafruit BME688 (#5046) | $19.95 | Same sensor as the full build. A BME680, BME280 or BMP280 board also works (see [Other sensors](#other-sensors)) |
| Raspberry Pi Zero 2 W + Pimoroni Rainbow HAT | — | Indoors: the same display as the full build, which also runs the station software. A touchscreen/HDMI monitor, Inky e-paper, Waveshare 2.13inch Touch e-Paper HAT, 128x64 OLED or Display HAT Mini works instead of the HAT (see [Which screen](../software/display.md#which-screen)). Print the `display-tray` for it, and the optional clear `display-cover` (with its light tunnel; both in both STL zips) |
| Printed parts | ~190 g PETG/ASA (+55 g for the solar mount) | lite-base, lite-pod, 4 × shield-louver, 1 × shield-cap, and for the solar build the solar-mount: all in `lite-station-stl.zip` on the [Releases page](https://github.com/kromano1/pi-weather-station/releases/latest), or in [hardware/3d-print](../../hardware/3d-print/README.md#lite-station) |
| IP65 ABS junction box, about 100 × 68 × 50 mm, with mounting ears | ~$8 for 2 | Holds the Pico (and the AA holder in the battery build). Any similar box works; plastic, not metal, so Wi-Fi gets through |
| 2 × PG7 cable glands (3–6.5 mm cable) | ~$3 | Often included with the box. One for the sensor cable, one for the power lead |
| STEMMA QT cable, 300 mm or longer | ~$1 | Runs from the sensor down to the box. Cut one end and solder it to the Pico, so it fits through the gland. This replaces the 150 mm cable |
| Silica gel pack | — | Against condensation in the box |
| 2 screws, or 2 long zip ties | — | #8 / 4 mm screws into a wall, fence board or 6×6 post (the ears are 120 mm apart); zip ties (or hose clamps) round a 4×4 post |
| Pole option: 4 hose clamps (6 for the solar build), plus 4 × #8 / M4 self-tapping screws, ½–¾ in, for the box mount | ~$8 | ½ in (12.7 mm) band, sized for your pole, for the pole versions of the pod and solar mount on a 25–50 mm round pole |

### Battery version: about $45–66

Pick one row of batteries:

| Batteries | Holder | Price | `BATTERY` | Notes |
|---|---|---|---|---|
| 2 × lithium AA (Energizer Ultimate Lithium, 8-pack ~$24) | 2 × AA | ~$26 | `"aa2"` | The best in the cold: works to −40 °C and holds its voltage until nearly empty |
| 3 × alkaline AA | 3 × AA | ~$5 a set | `"alk3"` | The cheapest. Three, not two: alkalines sag in the cold, and the third cell keeps the voltage up on winter nights |
| 6 × alkaline AA, two packs | 2 × (3 × AA) and a second 1N5817 | ~$10 a set | `"alk3"` | Twice the run time of three. Needs the bigger box (see below) |
| 3 or 6 × NiMH AA (Eneloop or similar, low self-discharge) | 3 × AA (two for six) | ~$15 for 4, rechargeable | `"nimh3"` | The cheapest over time. Always three in series: two give too little voltage |
| 2 × alkaline AA | 2 × AA | ~$3 a set | `"alk2"` | Only where it stays above freezing: below that, expect gaps on cold nights |

Plus:

| Part | Price | Notes |
|---|---|---|
| 1N5817 Schottky diode | <$1 | One per pack. Optional with one pack (it protects the cells if USB is plugged in with them fitted); needed for two packs |

> **Never more than 3 AA in series.** The Pico's VSYS input takes 5.5 V at most. Holders for 4, 6 or 8 AA wire them all in series (6, 9 or 12 V) and will damage the Pico. For six cells use two 3-cell holders side by side, each through its own diode (see wiring). Four fresh NiMH cells (about 5.6 V) are too much too.

**For six AAs, use a bigger box,** such as a 200 × 120 × 75 mm IP65 box with ears (~$15): the small one holds a 2- or 3-cell holder and the Pico, but not two packs. The lite-box-mount-pole fits only the small box.

### Solar version: about $63 (about $54 with option A)

| Part | Price | Notes |
|---|---|---|
| Harbor Freight 75-lumen solar spotlight (57681) | $14.97 | Use its **solar panel** (7 × 5 × 1 in) and the **18650 cell** (3.7 V, 2000 mAh) inside the panel's box. The lamp isn't needed |
| Adafruit bq25185 USB/DC/solar charger | ~$7 | Option B only. Charges the 18650 from a ~5 V panel; its output powers the Pico |
| 2 × 100 kΩ resistors | — | Option B only. Battery voltage divider (see wiring) |
| 18650 holder | ~$2 | Option B only, if the cell from the light has no leads you can reuse |
| 1N5817 Schottky diode | ~$0.50 | Option A: lets USB be plugged in while the cell is connected without overcharging it (see wiring) |

With **option A** (keep the light's own charger, see wiring) you need none of these three: the solar build is then just the light, about $15. In the solar build the 18650 stays in the panel's own box, so only the Pico goes in the IP65 box.

The Harbor Freight panel's wattage isn't published; it's roughly 1–2 W. That is plenty: the node uses about **0.15 Wh a day**, and even a dull December day in New England gives several times that. If you'd rather buy a panel, any 5–6 V panel of 1 W or more works with the bq25185 (Adafruit's 6 V panels need their bq24074 charger instead, ~$15).

**Cheaper donor: Harbor Freight 40-lumen spotlight (57704), $8.99.** Its manual lists a 3.7 V 1400 mAh lithium cell, but not its size, so check it before buying a holder. Its panel is built into the light head, so it has to be cut out of the housing. Its panel and battery are both smaller than the 57681's, which leaves less margin through a dark winter. The 57681 is worth the extra $6: it has the bigger panel, already a separate piece; the bigger cell, a standard 18650 that's easy to replace; and more room for a New England December.

**Any cell will do if it's 3.7 V Li-ion or LiPo** (4.2 V when full). Don't put a LiFePO4 cell, which is sold in the same sizes, in either solar option: it's a 3.2 V chemistry and these chargers would overcharge it. If you have your own **LiFePO4 charger**, the Pico can run from one such cell: wire it to VSYS through the 1N5817 and set `BATTERY = "lifepo4"` and `BATTERY_OFFSET = 0.25`. It then drops to one reading an hour below 3.05 V, stops below 2.80 V and resumes at 3.20 V.

### How long it runs

These are estimates. Your Wi-Fi signal and interval change them, so watch the battery card for the first couple of weeks.

| Power | Estimate |
|---|---|
| 2 × lithium AA, readings every 5 min | about 7 weeks (an 8-pack lasts about 7 months) |
| 2 × lithium AA, every 10 min (`INTERVAL = 600`) | longer, but not double: the sleep current sets a floor |
| 3 × alkaline AA, every 5 min | about 6 weeks in mild weather; a few weeks in deep cold, when alkalines give much less |
| 6 × alkaline AA (two packs), every 5 min | about twice that |
| 3 × NiMH AA (2000 mAh), every 5 min | about 4–5 weeks a charge |
| Solar + 2000 mAh 18650 | indefinitely with a sunny spot; the full cell alone lasts about a month of total darkness |

Most sensor breakouts have a green power LED that stays lit through every sleep, and it can use more than the sleeping Pico. To stop it, power the sensor from a pin ([switched sensor power](#switched-power)), or cut the LED jumper on the back of the board if it has one (labelled LED).

## 2. Wiring

![Lite pod](../images/print/lite-pod.jpg)

![Lite wiring: battery](../images/wiring-lite-battery.png)

![Lite wiring: solar](../images/wiring-lite-solar.png)

**Pin numbers.** "Pin 39" is the physical pin on the edge of the board: that's where you solder. "GP29" (`BATTERY_PIN = 29` in the settings) is the chip's own number for an input. GP29 is already connected to VSYS (pin 39) inside the Pico to measure the battery, so no wire goes to it: solder the battery to pin 39 and leave the setting at 29. Physical pin 29 is a different pin (GP22).

**Sensor (both versions).** The BME688 sits in the shield. Its cable drops through the hole in the lite-base, through the open pod, and into the box through a cable gland.

| BME688 (STEMMA QT wire) | Pico 2 W pin |
|---|---|
| VIN (red) | 3V3 OUT, pin 36 |
| GND (black) | GND, pin 38 |
| SDA (blue) | GP4, pin 6 |
| SCL (yellow) | GP5, pin 7 |

<a id="switched-power"></a>**Switched sensor power (optional, saves battery).** Wired as above, the sensor board is always on: its green power LED and its regulator run through every sleep. To power it only while the Pico takes a reading:

1. Move the red VIN wire from 3V3 OUT (pin 36) to **GP6, pin 9** (GP7, GP8 or GP9 work too).
2. On the Pico's page, under **Readings**, set **Sensor power** to the pin you used, or set `SENSOR_POWER_PIN = 6` in `config.py`, and save.

The Pico then switches the sensor on for a fraction of a second each wake, takes the reading, and switches it off again, LED included, before it sleeps. Temperature, humidity and pressure read the same; the BME688's gas reading may be a little noisier, because the sensor no longer stays warm between readings. Move the wire first: with the setting on and VIN still on 3V3 the sensor stays on, which is harmless, but with VIN on the pin and the setting off, the Pico finds no sensor (the dashboard then says the node is running but its sensor isn't answering). This needs Pico firmware 2.0.11 or later.

<a id="other-sensors"></a>**Other sensors.** The node also works with a **BME680**, **BME280** or **BMP280** breakout, wired the same way (any board with a STEMMA QT / Qwiic socket takes the same cable; on others use the VIN/3V3, GND, SDA and SCL pins). It finds the sensor at 0x77 or 0x76 and works out which chip it is, so there's nothing to set. What you get:

| Sensor | Temperature | Humidity | Pressure | Air quality (gas) |
|---|---|---|---|---|
| BME688 | ✓ | ✓ | ✓ | ✓ |
| BME680 | ✓ | ✓ | ✓ | ✓ |
| BME280 | ✓ | ✓ | ✓ | — |
| BMP280 | ✓ | — | ✓ | — |

Readings a chip doesn't make are simply blank on the dashboard and display (and the dew point and "feels like" need humidity). Watch for cheap boards sold as "BME280" that are really a BMP280; the node tells which it is. Use a 3.3 V board or one with its own regulator.

**Battery version.**

| From | To |
|---|---|
| AA holder + (through the 1N5817, stripe towards the Pico) | VSYS, pin 39 |
| AA holder − | GND, pin 38 |

This is the same for 2 and 3 cells; set `BATTERY` to match (`"aa2"`, `"alk3"`, `"nimh3"` or `"alk2"`), on the Pico's page or in `config.py`. It sets the battery percentage and the low-battery levels for that kind of cell, and with NiMH a cutoff at 3.0 V (1.0 V a cell), as running NiMH flat damages it.

**Six AAs (two 3-cell packs).** Wire each pack's + through **its own** 1N5817 (stripe towards the Pico), join the two diodes' striped ends and run that to VSYS. Join both packs' − to GND. The diodes stop the fuller pack charging the other; use matched cells, all new or all freshly charged, in both packs. Set `BATTERY = "alk3"` or `"nimh3"` and `BATTERY_OFFSET = 0.25` for the diodes' drop.

Without the diode, **take the batteries out before plugging in USB**: the USB supply would otherwise push current into the non-rechargeable cells. With the diode, set `BATTERY_OFFSET = 0.25` in config.py to make up for its voltage drop.

**Solar version.** There are two ways to wire it. The first keeps the light's own charger board and needs only a diode; the second replaces it with the bq25185.

**Solar, option A: keep the light's charger (simplest).** The light's board already charges the 18650 from the panel. What it can't do is power the Pico: its output only switches on at dusk, for the lamp. So leave the board charging the cell, and take the Pico's power straight from the battery holder instead.

| From | To |
|---|---|
| 18650 holder + tab (through a 1N5817 diode, stripe towards the Pico) | Pico VSYS, pin 39 |
| 18650 holder − tab | Pico GND, pin 38 |

> **Fit the diode, or never plug in USB while the cell is connected.** USB powers VSYS at about 4.7 V through the Pico's own diode. With the cell wired straight to VSYS, that charges the Li-ion cell with no cut-off at 4.2 V. That overcharges it, which can make it swell or catch fire. The 1N5817 (the same one as the AA build) stops current flowing back into the cell. With it fitted, set `BATTERY_OFFSET = 0.25` in config.py (or on the station's **Pico settings**) to make up for its voltage drop. Without it, unplug the cell before you connect USB.

1. Undo the screws on the back of the panel's box and lift the lid. Take the 18650 out of its holder before you solder anything.
2. Leave the solar panel's two wires on the light's board. If you've cut them, solder them back.
3. Unsolder the lamp cable (the black twin cable to the lamp head) from the board, and solder its two wires to the holder's + and − tabs, next to the board's own red and black wires. Mark which wire went to +.
4. Put the cell back. The cable should read about 3.7 V, and stay there with the panel covered and with the on/off switch either way. (Indoors the panel itself only reads about 2 V; it needs sun, about 5–6 V, to charge.)
5. Cover the tab joints with hot glue or tape, close the box and cut the lamp head off. The lamp cable now carries the battery to the Pico.

Leave `BATTERY_PIN = 29` (the default): VSYS is now the cell (less the diode's drop), so no divider is needed. After a sunny day, check that the cell stops at about 4.2 V. If it climbs past about 4.25 V, the board isn't cutting off the charge: use option B instead.

The Pico now runs from the cell directly, so the board's own low-voltage cutoff (if it had one) no longer protects it. The firmware's levels take over: one reading an hour below 3.30 V, and everything stopped below 3.00 V (see the notes at the end).

**Solar, option B: bq25185 charger.**

| From | To |
|---|---|
| Solar panel + / − | bq25185 DC input + / − |
| 18650 cell | bq25185 battery connector |
| bq25185 output + | Pico VSYS, pin 39 |
| bq25185 output − | Pico GND, pin 38 |
| 18650 + → 100 kΩ → GP26 (pin 31) → 100 kΩ → AGND (pin 33) | battery voltage divider |

The divider reads the cell itself. The charger's output can read above the battery voltage while the panel is charging, so the Pico's own VSYS reading would always look full. Set `BATTERY_PIN = 26` in config.py.

**The 57681's panel box holds the battery.** The 18650 and the light's own controller are inside the panel's box, the part with the on/off switch and the "Contains Li-Ion battery" label. Undo the screws on its back.
For option B:
1. Take out the 18650 for the charger.
2. Disconnect the solar cells' two wires from the light's circuit board, and connect them to the charger's input. Check which wire is + with a meter in sunlight: around 5–6 V.
3. Leave the light's circuit board out.

**The box.** The Pico (and, for the battery build, the AA holder) goes in the IP65 box, mounted on the post just below the pod. The lite-pod is only the shield's mount: an open ring with no floor, so the sensor cable drops straight through to the box.
- Drill the cable glands into the **bottom** face of the box, so water runs off the cables instead of into the box: one for the sensor cable, one for the power lead (the panel's cable in the solar build).
- Leave a drip loop in each cable below the box, so water drips off before it reaches the gland.
- Put a silica gel pack in the box: a sealed box still traps moist air, which condenses on cold nights.
- Fix the Pico to the box's floor with double-sided foam tape, antenna end (away from the USB port) towards the lid.

**Mounting the panel.** Print the **solar-mount**: a wall plate with a socket that leans out at 45°. Push one tube of the light's own stake into the socket (cut the spike off, or use a plain section), lock it with a #6 self-tapping screw through the small hole, and put the panel's socket on the stake's other end as it came, turned so the panel hangs back over the mount. The stake leans out at 45°, which puts the panel about 105 mm from the wall: with the panel flat its edge is about 12 mm clear of the wall. Fix the mount to the same post as the station, at least 30 cm above the cap: two #8 screws, or zip ties or hose clamps through the side holes on a 4×4. On a round pole, use solar-mount-pole and two hose clamps through its slots, the same way as the pod. The socket has a drain hole in its floor; mount it opening up.
1. Push the stake tube into the mount's socket, all the way down, and drive the set screw in to lock it.
2. Put the panel's socket on the top of the stake with the panel turned back over the mount (toward the wall), and tighten the wing nut.
3. Set the tilt with the panel's hinge. With the hinge straight the panel already sits at 45° (the stake's lean), about right all year in the northern US; tip it toward vertical for more winter sun (about 55–60°), or flatter for summer. Check the edge still clears the wall at the tilt you pick.

Keep the panel off to the side rather than straight over the shield. Shade on the shield is fine, but a panel right above it heats the air the sensor measures.

![Lite station with the solar panel](../images/print/lite-solar.jpg)

The socket's bore is 18.4 mm, for a stake tube just under 18 mm (it has to fit the panel's 18 mm socket). Measure yours first: if it's looser than that, the set screw takes up the slack; if it's tighter, tell me the size and I'll change `SOCKET_ID`.

## 3. Install the software on the Pi Zero 2 W

Follow **[the install guide](../software/install.md)**, steps 1 to 5, on the Pi Zero with its screen fitted. In short: flash Raspberry Pi OS Lite (64-bit) with SSH and Wi-Fi turned on, SSH in, download and check the release, then run:

```bash
sudo ./install.sh
```

1. At **"What is this Pi?"**, choose **3 Lite station, all on this Pi**.
2. Answer the rest as usual (there's no gust alarm to set: no wind sensor).

That one Pi then runs:
- the message broker the Pico sends to
- the publisher, which stores the readings
- the web dashboard and forecast
- the indoor display

Together they use about 200 MB of the Zero 2 W's 512 MB. The dashboard opens a little slower than on a Pi 4, but it's the same dashboard. A Pi Zero W or WH runs it too (with the 32-bit Raspberry Pi OS Lite), but its single slower core makes the dashboard noticeably sluggish: for this all-in-one job the Zero 2 W is the better choice.

(If you'd rather run the station software on another Pi or a Linux VM, choose **Full station** there and answer **Lite node** at "Where are the sensors?". Then set up the Pi Zero as a normal **Indoor display**.)

A Lite station always runs the built-in MQTT broker with TLS, because that's how the node delivers its readings. The node gets its own login, which can only send readings and can't read anything.

The installer also saves the node's settings in `~/lite-node/` on the Pi Zero, but you don't need them: the Pico gets them from a setup file in step 4.

It runs the same services as a full station, plus `weather-display`. `weather-publisher` receives the node's readings instead of reading sensors on the Pi. So `weatherctl status`, `weatherctl logs publisher` and `weatherctl logs display` work as usual.

Keep the Pi Zero somewhere with good Wi-Fi. The Pico has to reach it, and you'll want the dashboard from other devices.

## 4. Flash the Pico

1. Hold **BOOTSEL**, plug the Pico 2 W into USB and copy the **MicroPython** firmware for the Pico 2 W (`RPI_PICO2_W`, version 1.24 or newer) from [micropython.org](https://micropython.org/download/RPI_PICO2_W/) onto the drive that appears.
2. Get the firmware: `lite-firmware.zip` from the [Releases page](https://github.com/kromano1/pi-weather-station/releases/latest), or the [firmware/pico](../../firmware/pico) folder. Copy `config_example.py` to `config.py` and fill in only:
   - your Wi-Fi network and password: 2.4 GHz only (`WIFI_COUNTRY` is `"US"`; change it outside the US)
   - `BATTERY`: `"aa2"` for two lithium AAs, `"alk3"` or `"nimh3"` for three (or six) alkaline or NiMH, `"alk2"` for two alkaline, or `"liion"` for solar
3. Copy the firmware files, `version.txt` and `config.py` onto the Pico, with Thonny or mpremote:
   ```bash
   cd lite-firmware-2.0.15          # or firmware/pico in the repo
   mpremote cp main.py webui.py ota.py boot.py bme688.py bme280.py mqtt_lite.py version.txt config.py :
   ```
4. Press reset, then give the Pico the station's settings. On your computer:
   1. Open the Pi Zero's dashboard, **Settings → Pico**, and press **Download pico-setup.json**.
   2. Open the Pico's page: its IP address from your router (the Pico has no `.local` name), user `admin` and your `WEB_PASSWORD`. If it can't join your Wi-Fi it starts its own hotspot, named after the Pico: join it and open `http://192.168.4.1`.
   3. Press **Upload**, choose `pico-setup.json`, then **Restart**. That fills in the station's address, login, topic and certificate (`ca.py`). Delete the downloaded file afterwards: it holds the Pico's password.

   (By hand instead: `sudo weatherctl lite` on the Pi Zero prints the lines for `config.py`, and `sudo weatherctl lite-ca > ca.py` makes `ca.py`.)

   MicroPython automatically runs `main.py` from the Pico's filesystem root after startup; no manual launch or custom `boot.py` is needed. On USB power the node **stays awake**: it takes a reading on its normal schedule, prints it, and waits instead of deep-sleeping, so the USB console stays connected. A reading should appear on the dashboard within a few seconds. (It doesn't report a battery level on USB, since it would only be measuring the USB supply.)
5. Unplug USB and connect the battery. The web UI stays available for the first 10 minutes after startup for troubleshooting, then the node deep-sleeps between readings. Open `http://weather-lite.local` (or its IP address from your router). **Keep Web UI on while battery-powered** keeps Wi-Fi and browser access available; **Stay awake on battery (DEBUG)** also prints verbose logs for serial/REPL troubleshooting. You don't need both for browser access. Each has a separate timeout in minutes (10 by default); set its timeout to `0` for unlimited. The timeout is added to the first 10 minutes, time on USB doesn't count, and low-battery mode still suspends the UI to protect the cell.

**Changing files later:** plug the Pico into USB and it stays awake. In Thonny press **Stop** (or Ctrl+C in mpremote) to get the prompt, then copy the new files and press reset. If the Pico is running on the battery when you plug USB in, it notices at its next wake (within 5 minutes); press reset to make it notice straight away.

### Once it's mounted outside: everything from the station

After this first setup you never need to plug the Pico into a computer again. On the station's dashboard, **Settings** has it all, on the **Updates** and **Pico** tabs:

- **Pico firmware** (Updates tab): send the station's release, or upload a `lite-firmware-<version>.zip`. The Pico downloads it at its next reading, on USB power or with its battery at 20 % or more (either battery type), checks every file's SHA-256 and restarts on the new version. A separate display-only Pi can upload the same ZIP from its own **Settings → Updates**. The card shows each step in a log and says whether the update was successful once the Pico reports in on the new version.
- **Pico settings** (Pico tab): the reading interval, temperature and battery offsets, the gas sensor, the low-battery interval, and switches to keep the Pico's own page on while it's on battery. The Pico picks them up at the same check and restarts to use them; the card says once it has them. Wi-Fi, the station address and passwords can't be changed from here, so a typo can never cut the Pico off.
- **Pico setup** (Pico tab): a new `pico-setup.json` if the station's address or the Pico's password ever changes. Upload it on the Pico's page: switch on *Keep the Pico's page on* under Pico settings first if it's on battery.

**If an update goes wrong** the Pico fixes itself: `boot.py` (copied once in step 3, or delivered by the first update) checks new firmware at start-up, and if it won't load, or can't finish a wake in three starts, it puts the previous files back and tells the station, which shows that on the firmware card. A version that was rolled back isn't tried again.

**The dashboard** shows the Pico's battery, Wi-Fi signal, firmware version and when it was last heard, under the battery gauge.

**The station's address:** the setup file gives the Pico the station's full DNS name (like `weather.lan.example.net`) when your router's DNS has one, so a new IP address doesn't matter, and the IP as a fallback. The Pico can't use `.local` names or a bare name without the domain. Reserving the station's IP in your router (a DHCP reservation) is still the safest.

**Changing your Wi-Fi name or password** is the one thing that needs the Pico's own page: change it there first (Settings, with *Keep the Pico's page on* switched on), then on the router.

Firmware installed before OTA support (without `ota.py`) needs a one-time USB update first; include `ota.py`, `boot.py` and `version.txt` as shown above.

Optional: a jumper from GP22 (pin 29) to GND at power-up stops the firmware from running at all, if you ever need the prompt without it taking readings.

If the node can't reach Wi-Fi or the station, it keeps its readings (up to a day's worth) and sends them with their original times once it can.

## 5. Print and assemble

Print **4 × shield-louver**, **1 × shield-cap**, **lite-base** and **lite-pod**, plus the **solar-mount** for the solar build (the louvers and cap are the same parts as the full station's). Going on a round pole (25–50 mm)? Print **lite-pod-pole** and **solar-mount-pole** instead of the lite-pod and solar-mount (same parts, with a V-block that clamps to the pole), plus **lite-box-mount-pole** for the electronics box. Use white PETG or ASA for the shield and any colour for the pod. The pod is just the shield's mount: the electronics go in the box. Settings are in [hardware/3d-print](../../hardware/3d-print/README.md).

![Exploded view](../images/print/lite-exploded.jpg)

1. **Mount the pod.** Hold its back plate against a wall, fence or post, with the shield side facing out into open air. On anything at least 140 mm wide, drive two screws through the ears (they sit outside the pod so a screwdriver can reach them). On a 4×4 post, thread two long zip ties or hose clamps through the tunnels behind the pod and pull them tight. On a round pole, use lite-pod-pole: sit its V-groove on the pole, run a hose clamp through each slot and round the pole, and tighten. Mount it about 1.5 m up, away from walls that get sun, and over grass rather than paving if you can.
2. **Mount the box** on the same post or wall just below the pod, cable glands facing down, by its own ears. On a round pole, screw the box's ears to the **lite-box-mount-pole** (four #8 / M4 self-tapping screws into the pilot holes; the box stands upright, ears top and bottom), then clamp it to the pole with two hose clamps through its slots, the same way as the pod. Fit the Pico (and the AA holder in the battery build) inside, with foam tape.
3. **Fit the sensor.** Feed the BME688 cable down through the hole in the lite-base, through the pod and into the box through its gland. Slide the sensor board into the rails, edge first.
4. **Close it.** Press the lite-base's sockets onto the pod's four pegs. Stack the four louvers, then press the cap on top.

To change batteries, open the box. To service the sensor, pull the shield straight up off the pod: the louvers, base and sensor come off together.

![Back of the Lite station](../images/print/lite-assembled-back.jpg)

## Notes

- **Gas reading.** The node sends the raw gas resistance, like the full station. Bosch's BSEC air-quality library doesn't run on MicroPython, so there is no IAQ score.
- **Self-heating.** The BME688's (or BME680's) gas heater runs for 150 ms each reading. At 5-minute intervals this has no measurable effect on temperature. Set `GAS = False` to turn it off anyway.
- **Indoor display.** It's the same display program as the full build, with the same choice of screens. On a Lite station it skips wind and gusts, shows the node's battery instead (**BATT** on the Rainbow HAT), and waits 15 minutes before showing OLD. Its brightness and night schedule are on the dashboard's **Display** tab.
- **Low-battery mode (solar build).** Cells taken from cheap lights usually have no protection circuit, and running a Li-ion cell flat damages it. Two levels protect it:
  - **Below 3.30 V** the node takes and sends **one reading an hour** instead of every 5 minutes. Wi-Fi is the biggest part of its power use, so this cuts the drain by about twelve times, and the dashboard keeps showing the battery falling.
  - **Below 3.00 V** it **stops everything**: no readings, no Wi-Fi, not even its own page. It only wakes once an hour for a moment to check the voltage, which keeps a Li-ion cell from being run into damage (below about 2.5 V).
  - **Back above 3.50 V** (the panel has charged it) it returns to normal by itself. The dashboard's "No new reading" warning during a stop is the sign to check the panel.

  Deep sleep still draws a little, so a very long dark spell can still run the cell down slowly; a "protected" 18650 (a cut-off circuit built into the cell) adds a hard stop at about 2.5–3.0 V. Change the levels with `LOW_BATTERY_V`, `CUTOFF_V` and `RESUME_BATTERY_V` (on the station's **Pico settings**, or the Pico's own page). Two AA batteries can't be damaged that way, so they have neither level.
- **Battery percentage.** The node works it out from its voltage using a curve for its battery type. Lithium AAs hold an almost flat voltage until near the end, so their percentage is only a rough guide until it starts to fall.
