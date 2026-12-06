# Pi Weather Station

A self-hosted weather station for the Raspberry Pi:

- **Outdoor station (Raspberry Pi 4):** BME688 (temperature, humidity, pressure, VOC gas) and an Adafruit analog anemometer read through an ADS1115. Readings are stored in SQLite and shown on a **secured HTTPS dashboard** with charts.
- **Indoor display (Pi Zero 2 W + Pimoroni Rainbow HAT):** shows the live readings over MQTT, colours the LEDs by temperature and beeps on high gusts or frost. A small web page on the Pi sets its brightness and night schedule: by default it dims an hour before your quiet hours and turns off during them.
- **Forecasts:** a barometer forecast from the station's own pressure trend, the **National Weather Service** forecast and official warnings (US), and whether it will fall as **rain, a mix or snow**. Shown on the dashboard, the indoor display (with an alarm for warnings) and in Home Assistant.
- **Customizable look:** themes, 8 accent colours, sky or gradient backgrounds, card and chart order, units, chart styles and alerts, saved on the station.
- **Exports:** daily CSV files and backups to a **NAS** (NFS or SMB), uploads to **Weather Underground, PWSweather, Windy, WOW, CWOP and openSenseMap**, and **InfluxDB, Prometheus, Home Assistant, Uptime Kuma** or a signed webhook.
- **Lite station (optional):** no wind sensor? A **Pico 2 W + BME688** (or a BME680, BME280 or BMP280) on two AA batteries or a small solar panel (about $50) sends its readings over Wi-Fi to the indoor Pi Zero 2 W display. That Pi runs the station software too, so you still get the dashboard, forecasts, display and exports from just two small boards. See **[docs/LITE.md](docs/LITE.md)**.
- **One installer** with prompts sets up either role, including an optional MQTT broker with TLS, certificates, firewall and hardened systemd services.

![Dashboard](docs/images/dashboard.png)

| Customized (dark, sunset accent) | Phone | 
|---|---|
| ![Dark dashboard](docs/images/dashboard-dark.png) | ![Phone](docs/images/mobile.png) |

<sub>Screenshots use synthetic test data.</sub>

## Choose your build

| | **Full station** | **Lite station** |
|---|---|---|
| | ![Full station](docs/images/print/assembled-shield.jpg) | ![Lite station](docs/images/print/lite-assembled.jpg) |
| Measures | Temperature, humidity, pressure, gas, **wind and gusts** | Temperature, humidity, pressure, gas |
| Outdoors | Raspberry Pi 4 in a box on a pole, one PoE network cable | Pico 2 W on 2 AA batteries or a small solar panel, Wi-Fi |
| Indoors | Pi Zero 2 W + Rainbow HAT display (optional) | Pi Zero 2 W + Rainbow HAT: the display **and** the station software, on one Pi |
| Build guide | [docs/HARDWARE.md](docs/HARDWARE.md), [docs/ASSEMBLY.md](docs/ASSEMBLY.md) | [docs/LITE.md](docs/LITE.md) |
| Downloads ([Releases](https://github.com/kromano1/pi-weather-station/releases/latest)) | `full-station-stl` zip | `lite-station-stl` and `lite-firmware` zips |

Both use the same software, dashboard, forecasts, indoor display and exports.

## Contents

- [Choose your build](#choose-your-build)
- [Hardware](#hardware)
- [Install](#install)
- [Managing it](#managing-it)
- [Dashboard](#dashboard)
- [Forecast](#forecast)
- [Customize](#customize)
- [Exports](#exports)
- [Security](#security)
- [How it works](#how-it-works)
- [Development](#development)

## Hardware

Full parts list, wiring, enclosure and mounting: [docs/HARDWARE.md](docs/HARDWARE.md) (also as a Word document: [docs/parts-list.docx](docs/parts-list.docx)).

**3D-printed parts** (radiation shield, box bracket, wedges, anemometer adapter, indoor display tray): support-free, sized for a 256 mm bed, and held together by printed pegs, wedges and clips. The only screws are four for the box and four for the anemometer: [hardware/3d-print](hardware/3d-print/README.md). Step-by-step build: **[docs/ASSEMBLY.md](docs/ASSEMBLY.md)**.

![Assembled station](docs/images/print/assembled.jpg)

Only want temperature, humidity and pressure? Build the **[Lite station](docs/LITE.md)** instead: a battery or solar Pico 2 W outside, and everything else on the Pi Zero 2 W display indoors.

| Part | Notes |
|---|---|
| Raspberry Pi 4 + Waveshare PoE HAT (C) | One Cat6 cable for power and data; the HAT's 12 V header powers the anemometer |
| Adafruit BME688 (#5046) | In a radiation shield, on a 400 mm STEMMA QT cable |
| Adafruit ADS1115 (#1085) | Reads the anemometer's 0.4–2.0 V signal on A0 |
| Adafruit anemometer (#1733) | Analog voltage output, 7–24 V supply |
| Adafruit Pi STEMMA QT Breakout (#6365) | Qwiic port on the Pi's GPIO header |
| Pi Zero 2 W + Pimoroni Rainbow HAT | Optional indoor display |

![Wiring](docs/images/system.png)

## Install

Requirements: Raspberry Pi OS (Bookworm or newer), Lite recommended, with network access during installation.

1. Download the latest release `.tar.gz` and its `.sha256` file from the [Releases page](https://github.com/kromano1/pi-weather-station/releases/latest) onto the Pi, then verify it:

   ```bash
   sha256sum -c pi-weather-station-1.3.0.tar.gz.sha256
   tar xzf pi-weather-station-1.3.0.tar.gz
   cd pi-weather-station-1.3.0
   sudo ./install.sh
   ```

   Or from a clone: `git clone https://github.com/kromano1/pi-weather-station && cd pi-weather-station && sudo ./install.sh`

2. Answer the prompts. The installer asks which role the Pi has:

   **Outdoor station** asks for the station name, altitude, reading interval, history to keep, MQTT (install a broker on this Pi / use yours / none), dashboard port and login, certificate (local CA or your own), firewall and cooling tweaks.

   **Indoor display** asks for alert thresholds, quiet hours, the broker's address, CA file, username and password, and a login for its settings page.

   **Lite station, all on this Pi** (Pi Zero 2 W + Rainbow HAT) asks the station questions and the display's alert settings. One Pi then receives the Lite node and runs the dashboard and the display. See [docs/LITE.md](docs/LITE.md).

3. Full build: install the station first. If you chose its built-in broker, it prints the display's MQTT password once. Copy `/etc/weather/tls/ca.crt` from the station to the display Pi, then run the installer there.

4. Open `https://<station>.local:8443`. To remove the browser warning, import the station's CA certificate (`sudo weatherctl show-ca`) into your computer's trust store, after checking the fingerprint the installer printed.

## Managing it

```text
sudo weatherctl status            Service status, last reading, certificate expiry
sudo weatherctl logs [web|...]    Follow logs (publisher, web, uploader, forecast, nas, ...)
sudo weatherctl restart           Restart the services
sudo weatherctl passwd [user]     Set the dashboard login
sudo weatherctl backup [file]     Safe copy of the database while running
sudo weatherctl forecast          Set the location for the NWS forecast and warnings
sudo weatherctl exports           Set up NAS and weather-network exports (status | test)
sudo weatherctl renew-cert        New server certificate from the local CA
sudo weatherctl show-ca           Print the CA certificate to trust
sudo weatherctl reconfigure       Re-run the prompts (data kept)
sudo weatherctl uninstall         Remove (add --purge to delete data and settings)
```

Settings live in `/etc/weather/weather.conf`; change them with `weatherctl reconfigure`.

## Dashboard

- Current conditions: temperature with today's high/low and dew point, humidity, sea-level pressure with its 3-hour trend, wind with Beaufort description and gusts, gas resistance, and station health (CPU temperature and throttling).
- Charts for 6 h, 24 h, 7 d, 30 d and 1 y: temperature and dew point, humidity, pressure, wind and gusts, gas resistance, CPU temperature. Each has its unit on the axis, ticks on round times, and a minimum scale (10 °F / 5 °C for temperature, 10 hPa for pressure) so a small wobble doesn't fill the chart. The small lines on the temperature and air-quality cards show the same range, with their top and bottom values and start and end times.
- °F/mph or °C/m/s toggle, CSV export, light and dark themes. Refreshes every minute.

## Indoor display settings

![Display settings page](docs/images/display-settings.png)

The Pi with the Rainbow HAT has a **Display** page: on its own web address for a display-only Pi Zero (`https://<pi>.local:8443`, its own login), or as an extra tab on the dashboard for a Lite station that runs on the same Pi. Changes apply within a few seconds.

- **Brightness:** daytime and dimmed levels. Dimming lowers the characters as well as the LEDs.
- **Night schedule:** starts from the quiet hours you set in the installer. During quiet hours the display turns off (or dims, or stays on), and it dims for an hour before (0 to skip). Quiet hours also silence the buzzer except for Extreme NWS warnings.
- **Button C:** in the daytime it steps through normal, dim and off; at night it wakes the display for a minute.
- **Readings and buzzer:** units, seconds per reading, and the frost and gust beeps.

## Forecast

![Forecast and warnings](docs/images/dashboard.png)

- **Barometer forecast (always on, no internet needed):** the Zambretti method turns sea-level pressure, its 3-hour trend and the season into a short forecast for the next ~12 hours, such as "Unsettled, rain later". It's a rough local guide; the station has no wind vane, so it skips Zambretti's wind correction.
- **Rain or snow:** when precipitation is expected, the wet-bulb temperature (from temperature and humidity) decides between rain, a rain/snow mix and snow.
- **National Weather Service (US only, free, no account):** run `sudo weatherctl forecast` and enter the station's latitude and longitude. The dashboard then shows the NWS forecast for the coming days, a 48-hour chart of temperature and chance of precipitation, and any watches, warnings or advisories as banners you can tap for details.
- **Indoor display:** adds an `FCST` page (`RAIN`, `SNOW`, `MIX`, `ICE`, `STRM`, `DRY`, or the barometer's `FAIR`/`CHNG`) and `PCPN` with the 12-hour chance. A new NWS warning plays a two-tone alarm, shows `WARN` and blinks one LED red until it ends. Quiet hours are respected except for Extreme alerts.
- **Home Assistant:** discovery adds *Barometer forecast*, *Precipitation chance (12 h)*, *Expected precipitation* and *Weather alerts* sensors.

The station can't see rain or snow falling (that needs a rain gauge); these are predictions.

## Customize

The **Customize** page changes the dashboard for every device. Colour, theme and background choices preview live before you save.

- **Appearance:** title, light/dark/automatic theme, 8 accent colours, background (sky that changes with the time of day, gradient, or plain), comfortable or compact spacing.
- **Units and time:** °F/mph or °C/m/s, pressure in hPa, inHg or mmHg, 12- or 24-hour clock.
- **Layout:** show, hide and reorder the six cards and six charts.
- **Charts:** default range, smooth/straight/stepped lines, shaded area, height, charts per row, refresh rate.
- **Alerts:** frost, heat and gust thresholds, shown as a banner. Stale data and Pi throttling are always flagged.

![Customize](docs/images/customize.png)

## Exports

Set exports up on the station with `sudo weatherctl exports` (or say yes at the end of the installer). Check them on the dashboard's **Exports** page or with `sudo weatherctl exports status`; send a test reading with `sudo weatherctl exports test`. Details and per-service setup: [docs/EXPORTS.md](docs/EXPORTS.md).

| Export | What it does |
|---|---|
| **NAS** (NFS or SMB) | Hourly job writes a CSV per finished day, a daily SQLite backup (keeps 14 by default) and `latest.json`. Mounted on demand, so the NAS can be off at night; missed days are caught up. |
| Weather Underground, PWSweather | Personal weather station uploads (WU protocol over HTTPS). |
| Windy | Windy Stations API v2 (2026), station password sent as a bearer token. |
| WOW | WOW-BE (wow.meteo.be), the successor to the UK Met Office WOW. |
| CWOP | Citizen Weather Observer Program over APRS-IS; feeds NOAA. |
| openSenseMap | Open-data sensor map. |
| InfluxDB 2.x | Line protocol for Grafana. |
| Prometheus | `/metrics` on the dashboard, bearer-token protected. |
| Home Assistant | MQTT discovery: sensors appear automatically. |
| Uptime Kuma | Push heartbeat that goes down when readings stop. |
| Webhook | JSON POST signed with HMAC-SHA256. |

The dashboard also downloads CSV or JSON for any range, and a full SQLite backup.

![Exports](docs/images/exports.png)

## Security

Designed for a home or lab network. Details are in [SECURITY.md](SECURITY.md). In summary:

- **HTTPS only** (TLS 1.2+), with a private CA or your own certificate. The key is root-only and passed to the service through systemd credentials.
- **Login required** for every page and API call. Passwords are hashed with scrypt; failed logins lock an address out for 15 minutes after 5 attempts.
- **Sessions:** `__Host-` cookie with `Secure`, `HttpOnly` and `SameSite=Strict`, 12-hour expiry, new session at login, and all sessions are signed out when the password changes.
- **CSRF tokens** on every form; strict **Content-Security-Policy** (no inline scripts, no third-party resources; Chart.js is bundled).
- **Least privilege:** each service runs as an unprivileged `weather` user with no capabilities, a read-only filesystem, and systemd sandboxing. The sensor service can only reach `/dev/i2c-1`.
- **MQTT:** the built-in broker requires a login, uses TLS on the LAN (port 8883), allows plain connections only from localhost, and restricts each account to its topic with ACLs. Display messages are validated and range-checked before use.
- **Secrets stay out of config files and process lists:** the MQTT password is passed through systemd credentials, and passwords are piped on stdin.
- **Exports:** API keys and passwords are root-only files passed to the uploader through systemd credentials, never shown in the web page. Uploads run in their own sandboxed service, never follow redirects, and send keys only over HTTPS. The NAS job refuses to write unless the share is really mounted.
- Optional **ufw firewall:** SSH stays open; the dashboard and MQTT are limited to the networks you choose.

## How it works

```text
BME688 ─┐                                    ┌─> SQLite (/var/lib/weather) ──> weather-web (gunicorn + Flask, HTTPS)
ADS1115 ┴─> weather-publisher (every 60 s) ──┤
(anemometer)                                 └─> MQTT weather/outdoor (retained JSON) ──> weather-display (Rainbow HAT)
```

| Service | Runs on | Does |
|---|---|---|
| `weather-publisher` | Station | Samples wind every second; every interval stores average/gust and BME688 readings, publishes JSON |
| `weather-web` | Station, display | Dashboard and JSON API (`/api/latest`, `/api/history?range=24h`, `/api/export.csv`); on a display-only Pi, just the Display settings page |
| `weather-display` | Display | Subscribes to the topic and drives the Rainbow HAT |
| `weather-uploader` | Station | Sends readings to the enabled weather networks and home-lab tools |
| `weather-forecast` | Station | Fetches the NWS forecast and alerts every few minutes (when turned on) |
| `weather-nas-export.timer` | Station (optional) | Hourly CSV and backup copy to the NAS |
| `mosquitto` | Station (optional) | MQTT broker with TLS, password auth and ACLs |

Message format (`weather/outdoor`, retained; `weather/outdoor/status` is `online`/`offline`):

```json
{"ts": 1796400000, "temp_c": 4.2, "humidity": 71.3, "pressure_hpa": 1012.4,
 "pressure_sl_hpa": 1015.4, "gas_ohms": 84213.0, "wind_ms": 3.1, "gust_ms": 7.8,
 "cpu_temp_c": 41.2, "throttled": 0}
```

Anemometer calibration (Adafruit #1733 defaults) can be changed in `weather.conf`: `ANEMO_V_MIN=0.4`, `ANEMO_V_MAX=2.0`, `ANEMO_WIND_MAX=32.4`.

## Development

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements/dev.txt
python -m pytest -q
./make-release.sh        # builds dist/: software tarball, STL and firmware zips, checksums
```

The sensor code talks to I2C through a small `smbus2` adapter, so the tests run without hardware.

`tools/screenshots.py` remakes the dashboard screenshots from made-up data (a generic station name and a fictional town), so nothing in them points at a real location.

To publish a release, bump `VERSION` (and `pyproject.toml`), add a `CHANGELOG.md` entry, then either push a tag such as `v1.3.0` or open **Actions → Release → Run workflow** on GitHub. The Release workflow runs the tests, builds the files with `make-release.sh` and attaches them to a GitHub release.

## Similar projects

- [WeeWX](https://github.com/weewx/weewx): mature weather station software with reports and uploads to weather services. Supporting this hardware there would need a custom driver.
- [kootnet-sensors](https://github.com/chad-ermacora/kootnet-sensors): Pi sensor logger with SQLite and MQTT.

## Credits and licence

MIT licence (see [LICENSE](LICENSE)). Bundles [Chart.js](https://www.chartjs.org/) (MIT, `src/weatherstation/web/static/chartjs-LICENSE.md`). Uses Adafruit's CircuitPython BME680 and ADS1x15 drivers and Pimoroni's Rainbow HAT library.
