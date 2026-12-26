# Indoor display

<sub>[Docs](../README.md) › Software › Indoor display</sub>

The indoor Pi shows the live readings over MQTT. The original screen is the Pimoroni Rainbow HAT, whose LEDs follow the reading on show (temperature colour, a wind-speed bar or a wind-direction compass) and which beeps on high gusts or frost; five other kinds of screen work too.

## Which screen

The installer looks for the screen and suggests it, then asks which one is fitted (`DISPLAY_TYPE`; change it with `sudo weatherctl reconfigure`). `sudo weatherctl detect-screen` runs the same check any time. It finds the Rainbow HAT (I2C 0x70), an Inky (its ID chip at 0x50), an OLED and its address (0x3C or 0x3D), the Waveshare touch e-paper (its touch chip at 0x14, only once the display has started it, so usually not on a fresh Pi), and a touchscreen or monitor the Pi reports as connected; it only reads, never writes to a device. It can't tell an SSD1306 OLED from an SH1106 (it suggests SSD1306), it can't detect the Display HAT Mini, and an HDMI monitor plugged in just for set-up counts too, so check the suggestion. All of them use the same settings page, backup weather source, night schedule and NWS warnings.

| Screen | Recommended model | What it shows | Pi |
|---|---|---|---|
| `rainbowhat` | Pimoroni Rainbow HAT | One reading at a time on 4 characters, 7 LEDs that follow the reading, buzzer alerts, A/B/C touch pads | Pi Zero W/WH/2 W |
| `kiosk` | Raspberry Pi Touch Display 2 (7"), or any HDMI monitor | Everything on one full-screen page: temperature in its colour, humidity, wind, pressure, next 12 hours, warnings | Pi Zero 2 W or larger, Raspberry Pi OS **with desktop** |
| `inky` | Pimoroni Inky wHAT, 4.2" red/black/white (any Inky is found automatically) | The same one-page layout; e-paper keeps its picture with no power and is easy to read in daylight | Pi Zero W/WH/2 W |
| `oled` | 0.96" or 1.3" 128x64 I2C OLED (SSD1306 or SH1106) | One reading at a time, large, cycling like the Rainbow HAT | any Pi |
| `lcd` | Pimoroni Display HAT Mini (2" colour, 320x240) | The one-page layout in colour; its RGB LED shows the temperature colour | Pi Zero W/WH/2 W |
| `waveshare213` | Waveshare 2.13inch Touch e-Paper HAT, V3 or V4 (250x122 black/white; the version with the ABS case fits a Pi Zero) | The one-page layout; updates without flashing (partial refresh); tap and hold on the touch glass | Pi Zero W/WH/2 W |

What each one looks like (made-up readings; the pictures are drawn by the display's own code):

| Touchscreen / HDMI (`/kiosk`) | Inky wHAT e-paper |
|---|---|
| ![Kiosk page on a touchscreen](../images/screens/kiosk.png) | ![Inky wHAT, red/black/white](../images/screens/inky-what.png) |
| **Display HAT Mini**, with an NWS warning | **128x64 OLED**, three of its pages |
| ![Display HAT Mini LCD showing a warning](../images/screens/lcd.png) | ![OLED pages](../images/screens/oled.png) |
| **Waveshare 2.13inch Touch e-Paper** (shown at twice its size) | |
| ![Waveshare 2.13inch touch e-paper](../images/screens/waveshare-213.png) | |

Notes for each:

- **Touchscreen / HDMI.** The installer adds Chromium to the desktop user's autostart, opening `https://localhost/kiosk` full screen (the port is added if it isn't 443), tells Chromium to trust this Pi's certificate, turns on desktop auto-login and turns screen blanking off. The page opens without a login on the Pi itself; from another computer `/kiosk` needs the settings-page login. The screen's brightness is the screen's own (Screen Configuration on the Pi, or the monitor). At boot Chromium waits for the page to answer before opening it, so it doesn't stick on an error page; the page shows **OLD** if it stops getting answers, and "Display program not running" if the display service stops. A Pi Zero W/WH can run it, slowly; a Pi Zero 2 W or larger is recommended.
- **E-paper.** It redraws only when what it shows changes, at most every 3 minutes, and at least every 30 minutes (each redraw flashes for a few seconds; a red/black/white panel takes about 15). Brightness and night levels don't apply.
- **OLED.** Wire VCC to 3.3 V, GND, SDA to GPIO 2 and SCL to GPIO 3. `sudo i2cdetect -y 1` shows its address (3c or 3d). The picture moves by a pixel every few minutes so it doesn't burn in; **Off** at night blanks it.
- **Waveshare 2.13inch Touch e-Paper.** V3 and V4 work (the version is on the sticker on the back); the older V2 doesn't. It updates without the full flash when the readings change, at most once a minute, and does a full refresh after 20 of those or every 30 minutes, to clear the faint ghosting partial updates leave. **Tap** the glass for a full refresh now; **hold** it for a second or more to switch °F/°C. If the touch chip doesn't answer, the screen still works, without touch. The driver is built in (adapted from Waveshare's own code), so nothing extra is installed from the internet.
- **Display HAT Mini.** Button A keeps the current reading, B switches °F/°C, X wakes or dims (Y does nothing). The backlight follows the brightness levels.

Upside down? Add `DISPLAY_FLIP=1` to `/etc/weather/weather.conf` and run `sudo systemctl restart weather-display` (e-paper, OLED and LCD; `weatherctl reconfigure` keeps it).

Units follow the settings page: °F, mph and inHg, or °C, m/s and hPa (the Rainbow HAT shows hPa either way). If the chosen screen can't be started (not fitted, I2C or SPI off), the display keeps the readings and backup source going without it, and the settings page's Status card says **Screen not working** with the reason.

**SPI and the Rainbow HAT.** The Inky, Display HAT Mini and Waveshare e-paper need SPI, and the installer turns it on for them. The Rainbow HAT needs it **off**: its LEDs are driven on GPIO 8, 10 and 11, which are SPI's own pins, and the SPI driver holds them while it's on. The installer and `--upgrade` turn it off for the Rainbow HAT and ask for a reboot. If the LEDs still can't be driven, the display carries on without them and its log says why.

Only the Rainbow HAT has a buzzer, so the gust and frost alert questions and the Buzzer card are for it alone; the other screens show NWS warnings in a red bar.

## What the LEDs mean

The LEDs change with the page on the display:

| Page | LEDs |
|---|---|
| **WIND** and **GUST** | A bar filling from the left, one LED per 5 mph (all 7 from 31 mph, about 14 m/s), coloured green on the left, through yellow, to red on the right. Calm (under 1 mph) is one dim green LED on the left |
| **DIR** | Where the wind comes from, as on a map with north up: west on the left, east on the right, one LED per 30°. **Blue** for a wind from the northern half (NW, N, NE), **orange** from the southern half (SW, S, SE). So N and S both light the middle LED, blue or orange; due east is the rightmost, due west the leftmost |
| **IN T** | The indoor temperature's colour on all 7 |
| Every other page | The outside temperature's colour on all 7: blue at 20 °F (−7 °C) or colder, then cyan, green around 55 °F (13 °C), yellow, and red at 90 °F (32 °C) or hotter |

On any page:

| LEDs | Meaning |
|---|---|
| Only the middle one, red | No readings yet, or the last one is older than the **Show OLD after** time |
| Rightmost blinking red | An NWS warning is active for your area (the display also shows **ALRT WARN**) |
| Leftmost magenta (temperature pages) | Not the usual source: backup online readings (with a **SRC WEB** page), or, with **Use it first**, the station's readings because the online source is down |
| All off | Brightness off, or quiet hours set to off |

### Wind direction

The **DIR** page shows the direction the wind comes from as a compass point (N, NNE ... NW, NNW). It comes from the station's wind vane if one is fitted (see the full station's wiring), otherwise from the backup online source (Open-Meteo or NWS) for the location set on the settings page: while the station has no vane, the display fetches it every 10 minutes just for the direction, and leaves the DIR page out if no location is set or the backup source is off. A Lite station has no wind sensor, so no DIR page. The touchscreen, e-paper, OLED and LCD screens add the compass point to the wind line, and the station's dashboard shows the vane's direction on the Wind card.

Brightness has five levels: off, lowest, low, medium and high. The LEDs have 32 brightness steps, and the levels use steps 1, 2, 4 and 8, each twice the last.

## Settings page

![Display settings page](../images/display-settings.png)

The Pi with the screen has a **Display** tab under **Settings**: on its own web address for a display-only Pi Zero (`https://<pi>.local`, its own login), or as an extra tab on the dashboard for a Lite station that runs on the same Pi. Changes apply within a few seconds.

- **Brightness:** daytime and dimmed levels. Dimming lowers the characters as well as the LEDs.
- **Night schedule:** starts from the quiet hours you set in the installer; set them to the minute here. Once you save this page, its times are the ones used. During quiet hours the display turns off (or dims, or stays on), and it dims for an hour before (0 to skip). Quiet hours also silence the buzzer except for Extreme NWS warnings.
- **Button C:** in the daytime it steps through normal, dim and off; at night it wakes the display for a minute.
- **Status:** what the display is showing right now (station readings, backup readings or nothing yet), whether it's connected to the station, when the last reading came in, and how the backup source is doing.
- **Readings:** units, seconds per reading, which readings to cycle through (temperature, humidity, wind, gusts, wind direction, pressure, Lite battery, indoor temperature, forecast word, chance of precipitation; a page added in an update starts switched on), and how long without data before it shows `OLD`.
- **Backup weather source:** see below.
- **Buzzer:** the frost and gust beeps.
- **Indoor sensor** (Rainbow HAT): whether to send its indoor readings to the station, and a temperature correction. See below.
- **Station connection** (display-only Pi): the station's hostname or IP, port, topic, TLS, the station's CA certificate and the display login. See below.
- **Pico firmware** (display-only Pi): upload and stage a Lite firmware ZIP on the station.

## Indoor sensor (Rainbow HAT)

The Rainbow HAT has a BMP280 temperature and pressure sensor. The display reads it once a minute (three quick reads, keeping the middle one, since its library can occasionally mix two measurements), and:

- shows the temperature on the **IN T** page, if that reading is ticked;
- sends temperature and pressure to the station on `<topic>/indoor` (turn this off on the page to keep them to the display). The station logs them; the dashboard gets an **Indoors** card (temperature, pressure, how much warmer or colder than outside) and an *Indoors* line on the temperature chart; Home Assistant gets *Indoor temperature* and *Indoor pressure* sensors;
- stands in for the outdoor barometer: if the station's BME688 stops giving a pressure, the station uses the indoor one (air pressure is the same indoors; the two Pis' heights differ a little, about 0.12 hPa a metre), and logs when it starts and stops doing so.

**Temperature correction.** The BMP280 sits just above the Pi Zero, so it reads warm, more so under the clear cover. Put a thermometer next to the display, wait an hour, and enter the difference on the page (for example −5 °F if it reads 5° high). The Status card shows the corrected and raw sensor temperature. Pressure needs no correction.

The station accepts indoor readings once its broker has the new permissions: upgrade the **station** as well as the display (`sudo ./install.sh --upgrade` on each). The other screens have no sensor, so they send nothing.

## Backup weather source

If the station stops sending (it's off, out of range, or the connection is wrong), the display can show free online weather for your location instead. After **Use it after** minutes without station data (10 by default), it switches to the backup. You can tell because a **SRC WEB** page comes first and the leftmost LED turns magenta. Station readings take over again as soon as one arrives.

| Source | Covers | What you get |
|---|---|---|
| **Open-Meteo** (default) | Worldwide | Current temperature, humidity, sea-level pressure, wind and gusts from weather models, plus the next 12 hours' chance and type of precipitation. Free, no account. |
| **National Weather Service** | US only | The latest observation from the nearest official station (usually an airport), the hourly forecast and active NWS warnings, which beep like the station's. |

Set a location first. Type your town under **Don't know the coordinates? Look up your town**, press **Look up**, then **Use this** next to the right place, or type the latitude and longitude yourself. The backup checks for new readings every 10 minutes while it's in use, and only then; the display needs internet access for it. Choose **Off** to show `OLD` as before.

**Use it first** turns this round: the display shows the online readings all the time (no SRC WEB page), and the station's only when the online source can't be reached for about 25 minutes. Then the magenta LED means you're seeing station readings. Handy while the station is being built or moved, or if you'd rather see regional readings.

## Connecting to the station

On a display-only Pi Zero, the **Station connection** section replaces what you typed in the installer, and the display reconnects within a few seconds of saving. No restart and no `sudo` needed.

1. **Station hostname or IP:** the station's name with `.local` on the end (for example `raspi-weather-station-01.local`) or its IP address. A bare name usually doesn't resolve.
2. **Port and TLS:** 8883 with **Encrypted** ticked for the station's own broker.
3. **Trust:** choose **The station certificate pasted below**, and paste the station's CA certificate. On the station, `sudo cat /etc/weather/tls/ca.crt` prints it; copy everything from `-----BEGIN CERTIFICATE-----` to `-----END CERTIFICATE-----`.
4. **Username and password:** `display` and the display password the station printed when it was installed. If you've lost it, `sudo weatherctl reconfigure` on the station makes a new one. Once saved, the password field stays blank; leave it blank to keep the saved one.

The **Status** card then shows **Connected**, or why not (it can't reach the station, or the station refused the login). **Go back to the installer's connection settings** undoes these changes. They're saved owner-only in `/var/lib/weather` (`display_connection.json`, `display_ca.crt`, `display_mqtt_password`).

A Lite station with the display on the same Pi doesn't have this section: its display always uses the broker on that Pi.

## Uploading Pico firmware from a display-only Pi

On the display-only Pi's **Settings → Updates** tab, upload the official `lite-firmware-<version>.zip`. The page waits for the Lite station to validate and stage it; the Pico downloads the update at its next eligible check-in (USB-powered or battery at 20 % or more). If an uploaded ZIP contains `config.py`, the page asks for explicit confirmation before staging it. Without confirmation, the Pico's existing settings are unchanged. Older Pico firmware without `ota.py` needs a one-time USB update first.

The Lite station must be running the firmware-upload update so its MQTT broker has the limited upload and confirmation permissions. Upgrade that station with the matching release (`sudo ./install.sh --upgrade`), then confirm the Display page's **Status** says it is connected before uploading. If the connection is unavailable, the page reports that rather than claiming the ZIP was staged.

The Pico's own **Upload** page remains available over its Web UI and accepts one allowed `.py` file at a time; it does not accept the complete ZIP.
