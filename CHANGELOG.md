# Changelog

## Unreleased

- Fix: the display's **lowest** LED brightness was off, and the other levels were uneven. The LEDs (APA102) have 32 whole steps and the library drops the fraction, so 0.02 came out as step 0. The levels are now steps 1, 2, 4 and 8. The "not the usual source" LED is magenta instead of blue, so it shows up when the temperature colour is blue too. The display docs now explain what each LED colour means.
- Display tray and cover redesigned: rounded corners and softened edges; the clear cover now runs the full height and stands on a base band around the tray, flush with it, with a fine seam line. Its three catches sit inside, just above the seam, and its thin walls flex, so there are no slots to see. Reprint both.
- New: a light tunnel over the Rainbow HAT's 7 LEDs, so each shows as a sharp dot on the clear top. It's part of the cover: `display-light-tunnel.stl` lines up with `display-cover.stl`, so loaded together (or on plate 5) they print as one piece, with black tubes on a printer with an AMS.
- Fix: on Raspberry Pi OS Trixie the indoor display still crashed after the GPIO fix, with "[Errno 22] Invalid argument" from the 4-digit display. Its driver sends commands as empty I2C block writes, which the newer I2C driver refuses; they now go out as single-byte writes (the same bytes on the wire). Blanking the HAT on exit can no longer hide the real error, and an error in the display's connection or backup-source check no longer stops it reporting its status to the settings page.
- `sudo ./install.sh --upgrade`: installs a new version over an existing install with no questions. It refreshes the packages, code, Python libraries and services and restarts them, and leaves settings, passwords, certificates, the broker, firewall, boot config and data alone.
- Fix: on Raspberry Pi OS Bookworm and Trixie the indoor display crashed at start-up, over and over, with "Failed to add edge detection" (the original RPi.GPIO can't watch the touch pads on newer kernels). The installer now uses rpi-lgpio, the drop-in replacement, and the display keeps showing readings without the touch pads (and logs why) if the GPIO library can't watch them.
- New optional part: `display-cover`, a clear cover for the indoor display tray (clear PETG, printed top face down). It sits on the tray's corners, snaps on with four catches into new grooves in the tray's sides and back, and is open over the A/B/C touch pads, with room for the USB plugs and the SD card. The tray has those grooves now, so reprint it to use the cover. Plate `full-plate-5-display-cover-clear`; in both STL zips.
- Display tray: the Pi Zero and Rainbow HAT can now be fitted. The rigid lips on all four sides wouldn't let the HAT in (the walls are too stiff to flex past them) and their sloping undersides left it loose. Now the HAT's back edge tucks under a hook on the back wall, and the front is pressed down until two snap tabs, cut free from the wall by slots, click over it (front-left corner, and the right side behind the display). Push the tabs out to take it apart.
- Fix: the dashboard's Feels like / Dew point / High / Low boxes were squeezed into two uneven columns (a style from the new display Status card leaked onto them).
- Fix: on a phone, gauge numbers overlapped their dials and ran out of the card; they now scale to the gauge. Cards also fill the gap left beside the barometer.
- Forecast tiles say "Sat night" instead of a cut-off "Saturday ..."; hover shows the full name and forecast.
- Display settings: the Status card refreshes itself every 10 seconds. Looking up a town keeps what you'd typed on the page, and "Use this" saves the page together with the chosen place (it used to drop unsaved changes).
- Display: an NWS warning no longer sounds a second time when the display switches between the station and the backup source, and a late message from an old station connection can't overwrite the new connection's status.
- Docs: exports and NAS backups for a Lite station are set up on the indoor Pi Zero (it keeps the readings). `weatherctl exports` on a display-only Pi now says where to run it instead of "on the outdoor station".
- Indoor display settings page has every option now: a **Status** card (what's showing, station connection, last reading, backup source); **Station connection** for a display-only Pi (host, port, topic, TLS, paste the station's CA certificate, username and password), which the display picks up and reconnects to by itself; which readings to show; and how long before `OLD`. A display with no station set, or one it can't reach, keeps running instead of exiting.
- Backup weather source for the indoor display: when the station has been quiet for a set time (10 minutes by default), the display shows free online readings for your location from Open-Meteo (worldwide, the default) or the National Weather Service (US, including its warnings), marked by a `SRC WEB` page and a blue left LED, until station readings come back. A town lookup on the settings page fills in the latitude and longitude. **Use it first** makes the online source the main one, with the station as the fallback.
- Fix: choosing a web port below 1024 (such as 443) left the dashboard or settings page down, because the hardened service may not bind privileged ports. The installer now grants `weather-web` only `CAP_NET_BIND_SERVICE` for such a port (a systemd drop-in, removed again for higher ports or on uninstall), and if the web page doesn't start it prints the reason.
- Installer turns off Wi-Fi power saving on any Pi with Wi-Fi (NetworkManager setting plus each Wi-Fi connection, applied without reconnecting). With it on, a Pi Zero could drop off the network for minutes at a time.
- `pyproject.toml` uses an SPDX licence string (`license = "MIT"`), so installs no longer print setuptools' deprecation warnings, and keep building after setuptools drops the old form in 2027.
- Installer shows what it's doing: numbered steps with start times and how long each took, every command it runs and its output (apt, pip, services) as it happens, the state of each service it starts, and the total time. Everything is also saved to `/var/log/weather-install.log`, which an error message points to. On a Pi Zero W/WH it says up front that installing takes 20-40 minutes.
- Install instructions rewritten as numbered steps: the README now has a five-step summary with a table of which role to pick on which Pi, and the install guide walks through flashing the SD card, connecting, downloading and checking the release, every installer question for each role, trusting the certificate, updating and troubleshooting.
- Display tray reworked to match the real Rainbow HAT and a Pi Zero hanging under it: the micro-USB and SD-card openings were on the wrong sides (mirrored) and are now where the Zero's ports are, with room for the plugs and a 22 mm SD-card opening down to the floor. The two back posts are rings that the screw heads (joining the Zero to the HAT) sit inside, so the Zero still rests on all four corners; locating pins 2.0 mm for an easier fit; lips cut back to clear the HAT's 14-pin breakout header, the A/B/C touch pads and the screw heads. Works with the Pi Zero W, WH and 2 W (docs now say so; the W and WH need the 32-bit OS).
- Repository reorganized to be easier to find your way around. The README is now a short start page; guides are in `docs/`: `docs/full/` (parts and wiring, assembly), `docs/lite/`, `docs/software/` (install, dashboard, display, forecast, exports, security) and `docs/development.md`, with a map at `docs/README.md`. STLs are in `stl/shared`, `stl/full` and `stl/lite`, and plates in `plates/full` and `plates/lite`. The Pico firmware moved from `lite/firmware` to `firmware/pico`. The Lite STL zip now also has the pole parts and the display tray. Nothing changed in the installer or on an installed station.
- Lite node: works with a BME680, BME280 or BMP280 as well as the BME688. It finds the sensor at 0x77 or 0x76 and tells which chip it is; readings a chip doesn't make (gas on the BME280, humidity too on the BMP280) are left out. The BME680's gas reading now works (it used the BME688's formula only). New file `bme280.py` to copy onto the Pico; `BME688_ADDRESS` in an older config.py still works (`SENSOR_ADDRESS` is the new name).
- Solar mount: a socket for the light's own stake tube (the panel goes on the stake as it came, turned back over the mount). The socket leans out from the wall at 45° with its foot in the wall plate on a 45° brace, so the stake carries the panel about 105 mm out, about 12 mm clear of the wall with the panel flat. The part is 53 mm deep instead of 156 and uses half the filament. Drain hole and set screw.
- Lite pole option: lite-pod-pole and solar-mount-pole, V-block versions of the pod and solar mount for a 25–50 mm round pole, held by ½ in hose clamps. Print them instead of the wall parts (plate lite-plate-3-pole-pod-mount-black).
- Dashboard charts: units on the y-axis, time ticks on round hours/days/months, and a minimum scale so small changes don't fill the chart (humidity and gas stay within 0-100 % / above 0; wind starts at 0). The temperature and air-quality sparklines show their top and bottom values and start and end times, with the same minimum scale. Shaded areas fill to the bottom of the chart instead of to zero.
- Dashboard: charts update in place on each refresh instead of being rebuilt (no flicker every minute), and a slow reply for a range you've already left is ignored.
- Lite node on USB power (no battery reading) is still recognised as a Lite node by the dashboard and the Rainbow HAT, and the battery card says "On USB power".
- Indoor display settings page: brightness, a night schedule (off during your existing quiet hours and dimmed for an hour before, by default), button-C wake, units, seconds per reading and the buzzer. Runs on the display Pi with its own login, or as a Display tab on a Lite station's dashboard. The display reads changes live. Dimming now lowers the characters too, not just the LEDs.
- Lite firmware: stays awake whenever it's on USB power (VBUS sense), so the REPL is always reachable for changing files; no maintenance jumper needed. It doesn't report VSYS as the battery level while on USB.
- Pin-by-pin wiring diagrams for all three builds (full, Lite battery, Lite solar), drawn by `tools/wiring_diagrams.py`.
- Lite guide: a simpler solar wiring (option A) that keeps the light's own charger board and powers the Pico straight from the 18650 holder, with no bq25185 or divider; and the electronics now go in an IP65 junction box with cable glands.
- Lighter lite-pod: now just the shield's mount, an open 2 mm ring with no floor (61 cm³ instead of 124 cm³, 28 mm tall instead of 46). Same pegs, screw ears and zip-tie tunnels.

## 1.3.0

**Lite station:** an optional battery or solar build without wind sensors ([docs/LITE.md](docs/lite/README.md)).

- Pico 2 W + BME688 node firmware (MicroPython): wakes every 5 minutes, sends over MQTT with TLS, deep-sleeps, and queues readings it can't send.
- `install.sh` asks where the sensors are; a Lite station runs the same services as a full one (`weather-publisher` receives the node's readings instead of reading local sensors) and gives the node its own send-only broker login. Its settings come from `weatherctl lite` and `weatherctl lite-ca`.
- Battery voltage and percentage are stored and shown on the dashboard, the indoor display, Home Assistant, Prometheus and the exports. The wind and Pi-health cards are hidden for a Lite station, and Home Assistant only gets the sensors that station has.
- The installer's **"Lite station, all on this Pi"** choice runs everything indoors on the Pi Zero 2 W with the Rainbow HAT: broker, publisher, dashboard, forecast and display. No second computer.
- Low-battery mode for the solar build: below 3.30 V the node stops using Wi-Fi and logs hourly, sending the log once the cell recovers (3.50 V).
- Printed lite-pod and lite-base; the Lite build reuses 4 shield louvers and the cap. For the solar build, a solar-mount holds the Harbor Freight 57681 panel by its own 18 mm socket.

**Downloads:** releases now include STL zips for each build and a Lite firmware zip, built by `make-release.sh` and published by a GitHub workflow (push a version tag, or run it from the Actions tab).

**Printed parts:** one generator (`make_fusion.py`) writes both Fusion scripts, and `render.py` renders every picture without Fusion. All part pictures are re-rendered in one style.

## 1.2.0

Forecasts: barometer forecast, National Weather Service forecast and warnings, rain or snow. Then 3D-printed parts (v2, hardware-light) and the assembly guide.

## 1.1.0

Customizable dashboard; NAS and weather-network exports.

## 1.0.0

Sensors, secured dashboard, indoor display and installer.
