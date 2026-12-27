# Changelog

## Unreleased

## 2.0.17

- **One location for everything, set on the web page:** the new **Settings → Location** tab, on stations and display Pis, looks up your town and is used by the dashboard's NWS forecast and warnings and by the indoor display's backup weather. Before, the Display page only set the display's, and the forecast kept using the coordinates from the installer. The web page's location now comes before the installer's.
- Changing the location on one Pi changes it on the others: the station and its display Pis share it over MQTT, and the latest change wins. One you had set on the Display page is taken over and shared. Update both the station and the display Pis for this.
- The forecast card shows the name you picked, instead of the nearest town the NWS knows, and switches within a minute or two, without a restart.
- Fixed: with the display on the station itself, its backup weather ignored a location entered with `weatherctl forecast`, although its settings page showed it.

## 2.0.16

- Lite Pico: **switched sensor power is now the default**, so the sensor's green power LED no longer drains the battery between readings. New builds wire the sensor's VIN to GP6 (pin 9), with nothing to set. An existing Pico with VIN on 3V3 OUT keeps working as before after the update; move that one wire to GP6 to save the battery. Settings saved with the old default count as GP6 too; "Always on" is still there to choose.

## 2.0.15

- **One Settings item in the menu**, on stations and display Pis, with labelled tabs for everything that was spread over the menu: Display, Customize, Pico, Exports, Updates and Account. Old bookmarks still work.
- **Updates have their own tab**, with the result (successful, failed, or installed with a problem) and the full log, live while it runs, even while the web page restarts. An update now counts as successful only after checking that the services stay running.
- **The Pico's updates have a result and a log too**: staged, checked in, each file sent, and whether the Pico is running the new version or went back to the old one. It also says when a version won't be installed because the Pico only takes newer ones.
- The web page looks for a new version on GitHub once a day and marks Settings with a dot. Nothing is installed without your click. `UPDATE_CHECK=0` in `weather.conf` turns the check off.

## 2.0.14

- **Quiet hours can be set to the minute**, such as 22:30 to 7:15, in the installer and on the Display page. Times already set as a whole hour stay as they are.

## 2.0.13

- **The web page's default port is now 443** for new installs, so its address needs no port number (`https://weather.local`). Existing installs keep the port they have; change it with `sudo weatherctl reconfigure`.
- **`http://` addresses now lead to the HTTPS page**, on stations and display Pis, so typing just `weather.local` works. Upgrades turn it on too, and allow port 80 from the same networks if the ufw firewall is on. Another program that already uses port 80 is left alone. To turn it off, put `HTTP_REDIRECT=0` in `/etc/weather/weather.conf` and run `sudo weatherctl reconfigure`.
- Indoor display: the temperature correction has no limit any more; it stopped at ±27 °F (±15 °C).
- Lite Pico: **Keep Web UI on while battery-powered** (and DEBUG) did nothing at the default 10 minutes, because its timeout ran alongside the 10 minutes the page is always up after a start. The timeout is now added to them.
- Lite Pico: **big battery saving.** Every wake from deep sleep counted as a fresh start, so Wi-Fi and the page came on for another 10 minutes each time. MicroPython on the Pico can't report a deep-sleep wake, so the node now marks it itself. If your battery life was far below the estimates, this was why.
- Lite Pico: time on USB no longer uses up the battery timers, so the page no longer goes down shortly after USB is unplugged.
- Lite wiring diagrams: solar option A now shows the **1N5817 diode** the guide asks for (without it, USB can overcharge the cell: a fire risk), and the setting is `BATTERY`, not `BATTERY_TYPE`. The guide explains pin 39 (where to solder) and GP29 (the setting).
- Lite Pico: new battery type **LiFePO4 cell** (`lifepo4`), for one 3.2 V cell with its own LiFePO4 charger, with its own low-battery and cutoff levels.

Reliability:

- **A dead sensor no longer stops the station.** If the BME688 stopped answering, or was missing at start-up, the publisher quit and restarted for ever and wind was lost too. Each sensor now fails and recovers on its own, is tried again every 30 seconds, and the log says so once.
- **An error while handling an MQTT message** (a buzzer that doesn't answer, for example) could end the connection for good while the program looked alive. It's now logged and the connection carries on.
- **A power cut during an update** left the updater "in progress" for ever, and an upgrade that failed half way answered "already up to date". Both can now be installed again from the page. A power cut while staging Pico firmware could also make the dashboard fail to load; no longer.
- **Certificates renew themselves** in their last 60 days (weekly check). They used to expire after 825 days, which would have cut off the Pico, the indoor display and the web page. Your own certificates are left alone.
- The publisher and the display are restarted by systemd if they hang.
- Backup source: waits 2 minutes after a reply it can't read instead of asking every 3 seconds, and no longer shows an NWS observation more than 3 hours old as current.

Indoor display:

- After a restart, an old reading kept by the broker was shown as the weather now, and an old warning could sound the alarm. They're now marked **OLD** and stay silent.
- The red NWS warning LED now blinks once a second. With some page times it stayed on, or off, for minutes.
- A few missed writes to the Rainbow HAT no longer restart the program, and a screen that doesn't start is tried again every 15 minutes.
- Its status file is kept in memory instead of being written to the SD card every 10 seconds. "-0°" is gone.

Dashboard and exports:

- The one-year chart uses local days; it used UTC ones, which put evening highs and lows on the next day.
- CSV, JSON and database downloads are sent as they're read: a year of readings as JSON took over 600 MB of memory and now takes about 70 MB. The NAS backup is made the same way.
- The Next 48 hours chart is hidden while the NWS forecast is off. Wind direction added to the Prometheus metrics.

Lite node (Pico firmware):

- When its sensor isn't answering, the Pico now says so, and the dashboard shows "its sensor isn't answering" instead of a node that has gone quiet.
- If the connection drops part way through sending, only the readings that didn't get through are sent again. Readings it saved up are stored at their own times but no longer shown as the current weather for a moment.
- A power cut while it's saving can't lose the waiting readings, or mix two versions during a firmware update.
- The low-battery level can't be set above the resume level (it switched on and off every wake).

Docs:

- **Wind vane wiring corrected:** the 10 kΩ resistor goes from A1 to 3.3 V and the vane to GND. The guide had them the other way round, which gives wrong directions.

## 2.0.12

- Lite Pico: cheaper AA options. New battery types **3 × alkaline** (`alk3`, also 6 in two packs), **3 × NiMH** (`nimh3`, with a 3.0 V cutoff so the cells aren't run flat) and **2 × alkaline** (`alk2`, for places that stay above freezing), each with its own battery percentage and low-battery levels. Choose it under **Battery** on the Pico's page. The station's Pico settings accept low-battery voltages from 1.5 V. The Lite guide lists the options, shows how to wire six AAs as two packs, and warns against the 4-, 6- and 8-cell holders (6–12 V; VSYS takes 5.5 V at most).

## 2.0.11

- Lite Pico: **switched sensor power** (`SENSOR_POWER_PIN`, "Sensor power" on the Pico's page). Wire the sensor's VIN to GP6–GP9 instead of 3V3 OUT and the Pico powers it only while reading, so the breakout's green power LED and regulator no longer drain the battery during sleep. Off by default; existing wiring keeps working. See "Switched sensor power" in the Lite guide.

## 2.0.10

- **Li-ion cell protection:** below 3.30 V the Pico now still *sends* one reading an hour (it only logged them, so the dashboard went blank), and below 3.00 V (`CUTOFF_V`) it stops everything, with no readings, Wi-Fi or page, until the cell is back to 3.50 V. The three levels can be set from the station's Pico settings. AA batteries have no cutoff.
- The reading interval and the low-battery interval are capped at an hour: deep sleep on the Pico can't go past about 71 minutes.
- Lite guide, solar option A: wire the 18650 to VSYS through a 1N5817 diode. Without it, plugging in USB while the cell is connected charges the Li-ion cell from USB with no cut-off (a fire risk). The guide only warned about this for the AA build.

## 2.0.9

- **The Pico never downgrades.** A Pico whose files were copied without `version.txt` looked like 0.0.0, so it installed the older firmware a station running older software offered. Updates are now accepted only when newer, the firmware carries its own version (in `ota.py`) for when `version.txt` is missing, and `firmware/pico/version.txt` is in the repository, so copying the folder brings it.
- `boot.py` says which files it couldn't put back when their backups had been deleted (e.g. by a file sync tool).
- The Pico accepts the station's short name or its full DNS name as `MQTT_HOST`: the setup file includes the local domain (`MQTT_DOMAIN`), which the Pico adds to a short name if the bare name doesn't resolve, and the certificate is checked against the short name either way.

## 2.0.8

- The Pico setup file gives the station's full DNS name (e.g. `weather.lan.example.net`) as the Pico's address when the network's DNS has one pointing at the station, with its IP as `MQTT_FALLBACK`; the Pico tries both. Its network stack can't use `.local` or a bare name.

## 2.0.7

Run the Lite node without ever plugging it in once it's mounted outside:

- **Pico settings from the station:** interval, offsets, gas sensor, low-battery interval and keeping the Pico's page on, set on the station's page; the Pico picks them up at its next reading and restarts to use them. Nothing that could cut it off (Wi-Fi, address, passwords) can be changed this way.
- **Firmware updates fix themselves:** a new `boot.py` puts the previous firmware back if an update won't load or can't finish a wake in three starts, and the station's page says so. Updates install `boot.py` once and never replace it.
- **Updates on AA batteries:** the Pico updates with its battery at 20 % or more, for either battery type (two lithium AAs never reached the old 3.6 V limit).
- **Pico firmware and settings on a full station with a Lite node**, on the Account page (no Display page needed).
- **Pico status on the dashboard:** Wi-Fi signal, firmware version and when it was last heard, under its battery.
- **Test connection** button on the Pico's page: tries the station straight away and says what failed.
- The Pico finds the station by name if its saved IP address stops answering.
- Making new MQTT passwords keeps the Lite node's password unless you ask for a new one, and no longer deletes a Home Assistant login.
- The installer no longer prints the Pico's password; it points to the setup file and reminds you to reserve the station's IP address.
- An update or settings change no longer restarts the Pico before its send queue is saved (readings could be sent twice).

## 2.0.6

- The Pico's status page shows its firmware version, its topic, and whether `ca.py` is installed.
- Uploading `pico-setup.json` no longer changes the Pico's web login (without its own `WEB_PASSWORD` the login was the MQTT password, which the file replaces).
- On USB power the Pico checks for a firmware update even when sending fails, so a node that can't send can still be fixed by an update.
- A full station whose sensors are a Lite node (no Display page) offers the Pico setup file on the Account page.

## 2.0.5

- The installer reported "install failed" at the very end when the NWS forecast setup was chosen: `exports.sh` quit silently when its settings or secrets file ended with a comment (e.g. no export keys yet). Fixed, and a problem in the optional forecast or exports setup after an install is now a warning, not a failed install.
- No more "group is not root" warning when making MQTT passwords: the password file is root's alone while it's hashed, then owned by the mosquitto user, as the broker expects.

## 2.0.4

- Easier Pico setup: **Display → Pico setup** on a Lite station downloads `pico-setup.json`, and the Pico's own **Upload** page applies it (station address, login, topic and `ca.py`), so nothing is copied by hand. The Upload page also takes `ca.py` on its own. Needs `install.sh --upgrade` on the station (it gives the web page the Pico's password through a systemd credential).
- Pico Wi-Fi failed after a soft reboot from Thonny (it heard no networks at all): reading the battery on GPIO 29 broke the link to the Wi-Fi chip, which a soft reboot leaves powered. The chip is now switched off first. A failed join also logs whether the network is in range.
- Pico Wi-Fi: after a failed join it no longer stays stuck on its setup hotspot (the next attempt turns the hotspot off first), and errors say what went wrong ("status 1: no answer from the network…", wrong password, network not found).
- Pico Wi-Fi country, `WIFI_COUNTRY` (default `"US"`), also on the node's settings page, so it uses the local channels.

## 2.0.3

- Software updates from the web page: **Account → Software updates** checks GitHub for the latest release and installs it (download, SHA-256 check, `install.sh --upgrade`) through a root-only `weather-update` service; the web service itself stays unprivileged. Also `sudo weatherctl update`.

- With ufw on, a Lite station now also opens port 8080 so the Pico can download firmware updates; `--upgrade` adds the rule for the networks already allowed to reach MQTT.
- The Pico now says how to fix a missing `ca.py` instead of reporting "no module named 'ca'".
- `weatherctl reconfigure` no longer fails at "Copying the software" (it deleted the installer copy it was running from).
- The installer can suggest the station name and altitude from the network's location (opt-in; uses ipinfo.io and Open-Meteo).
- A Lite station's own display ignores Station connection settings left from when the Pi was display-only, which kept it pointed at the old host with no way to reset them.
- The MQTT topic prompt no longer accepts a base topic ending in `/lite`, which made the node's topic `.../lite/lite` so its readings never arrived.
- A Lite station install now saves the Pico's `ca.py` and MQTT settings in `~/lite-node` and prints them.

## 2.0.2

- Pico Web UI battery timeouts are ignored on USB power; the UI remains available while USB-powered.
- A ZIP containing `config.py` now requires explicit confirmation before it can replace the Pico's local settings.
- Document that MicroPython automatically runs `main.py` from the Pico filesystem root on reset.

## 2.0.1

- The separate indoor display Pi can upload a Lite firmware ZIP to the station over its authenticated MQTT connection. The station validates and stages it, confirms the result, and publishes Pico firmware status for the display page. The broker permissions are limited to the upload, confirmation and status topics.
- Document the existing Pico Web UI upload as accepting one `.py` file at a time; the complete ZIP is uploaded from the station or indoor display page.

## 2.0.0

- Lite Pico firmware reports its installed version and can fetch a staged, hash-verified update from the station at its next eligible check-in. The Display settings page can stage station firmware or an uploaded release ZIP and shows installed/staged status.
- Battery-powered Lite troubleshooting has separate, configurable Web UI and DEBUG awake timeouts, while preserving the initial 10-minute Web UI window across deep-sleep wakes.

- New printed part: **lite-box-mount-pole**, a V-block pole mount for the Lite's electronics box (the 100 × 68 × 50 mm IP65 box with fixed ears, holes 114 × 42 mm). The box screws to its front; two hose clamps hold it to a 25–50 mm pole. Added to the Lite pole plate.
- New: the Rainbow HAT's LEDs follow the reading on the display. On **WIND** and **GUST** they show a speed bar (one LED per 5 mph, green to red); on the new **DIR** page, a compass (west left, east right, blue for a northerly wind, orange for a southerly); on **IN T**, the indoor temperature's colour; on the rest, the outside temperature as before. The NWS-warning LED still blinks on every page. See "What the LEDs mean" in the display docs.
- New: wind direction. The station can read a wind vane on a spare ADS1115 input (a SparkFun/Argent-style reed-switch vane with a 10 kΩ pull-up, or a potentiometer vane): the installer asks about it, each reading stores `wind_dir_deg` (averaged over the interval, weighted by wind speed), the dashboard's Wind card shows it, CSV exports include it and Home Assistant gets a *Wind direction* sensor. Until a vane is fitted, the indoor display takes the direction from the backup online source (Open-Meteo or NWS, which now both supply it) for its new **DIR** page. The other screens add the compass point to the wind line. Existing display settings get the DIR page switched on; untick it on the settings page to hide it.
- Display cover: back to the closed top with the 0.6 mm window over the display and LEDs (the cut-out was harder to read). The light tunnel is now one solid block: the gaps between the tubes filled, a flat wall on the display side running from the first LED to the last, thicker walls (about 1.9 mm outside and 1.6 mm between neighbours, from 1 mm), so less light leaks into the next LED or towards the display. It still comes down 1 mm further, round the LEDs. Reprint `display-cover.stl`.
- Display cover: the opening is fitted to the display (51 x 33 mm: back edge 4.5 mm further forward, left side 3 mm and right side 6 mm further in, seen from above with the front towards you) and its edges flare out 45 degrees through the top. The top stays 1 mm thick round it; the 0.6 mm window now covers the LEDs only. The light tubes come down 1 mm further, round the LEDs (their bottoms widened to clear the 5 mm LED bodies). Reprint `display-cover.stl`.
- Display cover: the top is now open over the 4-digit display (joining the front opening over the touch pads), so the digits are seen directly rather than through plastic; it still covers the LEDs and holds the light tunnel. Reprint `display-cover.stl`.
- Display cover: 1 mm taller inside (ceiling 32 mm above the tray's floor, 11 mm above the HAT) so the 4-digit display's digits clear the top; the cover now stands 30 mm tall. Reprint `display-cover.stl`; the tray is unchanged.
- Fix: with apt's rpi-lgpio in use (previous fix), the Rainbow HAT display crashed with "GPIO not allocated". Its LEDs are driven on GPIO 8, 10 and 11, SPI's pins, and the installer had turned SPI on for the Rainbow HAT, so the SPI driver held them (the old pip RPi.GPIO had written to them regardless). SPI is now turned on only for the screens that use it (Inky, Display HAT Mini, Waveshare) and off for the Rainbow HAT, by the installer and by `--upgrade`, which asks for a reboot. If the LEDs can't be driven anyway, the display logs why once and carries on without them instead of restarting over and over.
- Fix: on the Rainbow HAT display, the A/B/C touch pads didn't work on Trixie (and other newer kernels). pip installed the original RPi.GPIO as the Rainbow HAT library's dependency, and inside the app's environment it came before apt's rpi-lgpio, which is the one that works ("Failed to add edge detection"; the display carried on without buttons). The library is now installed without that dependency, and `--upgrade` removes the stray copy. Also copies `LICENSE` with the app, which quiets a packaging warning that becomes an error in 2027.
- New: the Rainbow HAT's BMP280 is logged and used. The display reads its temperature and pressure once a minute (middle of three reads), applies a temperature correction set on its Display page (it sits above the warm Pi Zero), shows it on the IN T page and sends it to the station on `<topic>/indoor`. The station stores it (new `indoor` table, pruned like the rest), the dashboard gets an **Indoors** card and an *Indoors* line on the temperature chart, Home Assistant gets *Indoor temperature* and *Indoor pressure*, and if the outdoor barometer stops answering the station uses the indoor pressure meanwhile. The display's Status card shows the corrected and raw readings and when they were last sent. `--upgrade` now rewrites the broker's permissions so existing stations accept the new topic: upgrade the station as well as the display.
- Display tray: the back hook was too tight to tuck the HAT and Zero under (its 0.3 mm gap was used up by the underside sagging as it prints). Now 0.8 mm, reaching 1.8 mm over the HAT instead of 2.5, with a 45° lead-in on its lower edge: checked clear tilting the pair up to about 19°, even with 0.4 mm of sag. Reprint `display-tray.stl`; the cover is unchanged.
- Display tray: the two snap tabs didn't click over the HAT. Their catches were 0.2 mm above it, which sagging as they print used up, so a catch rested on the HAT's edge and the tab stayed bent outwards; a bent-out tab also jams the clear cover, so the cover didn't click on either. Catches now 0.7 mm above the HAT, and the cover has 0.7 mm reliefs inside its walls over both tabs, so a tab slightly out of line can't block it. Reprint `display-tray.stl` and `display-cover.stl`.
- Display cover: the top is 0.6 mm (3 layers) instead of 1 mm over the 4-digit display and the LED arc, so both read more clearly through it; a 1 mm border keeps it stiff, and the light tunnel's tubes brace the thin part. Reprint `display-cover.stl`.
- New screen: the **Waveshare 2.13inch Touch e-Paper HAT** (V3/V4, 250x122). It updates without flashing (partial refresh, at most once a minute) with a full refresh every 20 updates or 30 minutes; tap it for a full refresh now, hold it to switch °F/°C. The driver is built in (`waveshare_epd.py`, adapted from Waveshare's MIT-licensed code), with time limits so a missing panel can't hang the display. The installer offers it, and `detect-screen` recognises its touch chip once it's running. New `DISPLAY_FLIP=1` turns the picture upside down on the e-paper, OLED and LCD screens.
- New: other indoor screens besides the Rainbow HAT. The installer asks which is fitted: **touchscreen or HDMI monitor** (such as the Raspberry Pi Touch Display 2; a full-screen page, `/kiosk`, opened by Chromium at login), **Pimoroni Inky e-paper** (wHAT recommended; any Inky is found automatically), a **128x64 I2C OLED** (SSD1306 or SH1106, address 0x3C or 0x3D) or the **Pimoroni Display HAT Mini**. They all use the same settings page, backup weather source, night schedule and NWS warnings; the big screens show every reading on one page. `--upgrade` keeps the chosen screen; existing installs stay on the Rainbow HAT. See the "Which screen" section of the display docs.
- Other screens: metric wind in m/s like the Rainbow HAT (it was km/h); a Lite battery without a percentage shows its voltage; the Display HAT Mini's temperature matches the kiosk colours. A screen that can't start no longer crash-loops the display: readings and the backup source keep going and the settings page's Status card says **Screen not working** and why. The kiosk waits at boot for the page to answer (Chromium used to stick on an error page if the desktop came up first), marks itself **OLD** when the page stops answering, and says when the display program isn't running. Uninstall removes the kiosk autostart entry, and the desktop user's config files stay theirs. New `tools/screen_previews.py` makes the screen pictures in the display docs; the display settings screenshot is retaken (the backup LED is magenta).
- The installer detects the screen and suggests it: Rainbow HAT, Inky, OLED (with its address) or a connected touchscreen/monitor. `sudo weatherctl detect-screen` does the same check later. The Display HAT Mini can't be detected and SSD1306/SH1106 can't be told apart, so those stay menu choices.
- Fix: the display's **lowest** LED brightness was off, and the other levels were uneven. The LEDs (APA102) have 32 whole steps and the library drops the fraction, so 0.02 came out as step 0. The levels are now steps 1, 2, 4 and 8. The "not the usual source" LED is magenta instead of blue, so it shows up when the temperature colour is blue too. The display docs now explain what each LED colour means.
- Display tray and cover redesigned: rounded corners and softened edges; the clear cover now runs the full height and stands on a base band around the tray, flush with it, with a fine seam line. Its three catches sit inside, just above the seam, and its thin walls flex, so there are no slots to see. Reprint both.
- New: a light tunnel over the Rainbow HAT's 7 LEDs, so each lights its own spot on the clear top instead of spreading. It's moulded into the cover: `display-cover.stl` is one piece.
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
