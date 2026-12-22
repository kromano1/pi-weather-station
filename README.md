# Pi Weather Station

A self-hosted weather station for the Raspberry Pi, with a secure dashboard, forecasts, an indoor LED display and exports to weather networks and home-lab tools. Two builds share the same software:

![Dashboard](docs/images/dashboard.png)

<sub>Screenshots use synthetic test data.</sub>

## Choose your build

| | **Full station** | **Lite station** |
|---|---|---|
| | ![Full station](docs/images/print/assembled-shield.jpg) | ![Lite station](docs/images/print/lite-assembled.jpg) |
| Measures | Temperature, humidity, pressure, gas, **wind and gusts** | Temperature, humidity, pressure, gas |
| Outdoors | Raspberry Pi 4 in a box on a pole, one PoE network cable | Pico 2 W on 2 AA batteries or a small solar panel, Wi-Fi |
| Indoors | Pi Zero (2 W, W or WH) + Rainbow HAT or [another screen](docs/software/display.md#which-screen) (optional) | Pi Zero 2 W + Rainbow HAT or another screen: the display **and** the station software |
| Cost | See the parts list | About $54–66 |
| **Start here** | **[Full station guide](docs/full/README.md)** | **[Lite station guide](docs/lite/README.md)** |

Each guide takes you through parts, printing, wiring, assembly and installing the software, in order.

## Install the software

The same installer goes on every Pi; you tell it what that Pi is for. Full steps, with every question explained: **[Install guide](docs/software/install.md)**.

1. **Flash the SD card** with Raspberry Pi Imager: Raspberry Pi OS Lite (64-bit; 32-bit on a Pi Zero W/WH). In its settings, set a hostname, user, Wi-Fi and turn on SSH.
2. **SSH in** to the Pi: `ssh pi@weather.local`
3. **Download and check** the latest release from the [Releases page](https://github.com/kromano1/pi-weather-station/releases/latest):

   ```bash
   V=2.0.12
   curl -LO https://github.com/kromano1/pi-weather-station/releases/download/v$V/pi-weather-station-$V.tar.gz
   curl -LO https://github.com/kromano1/pi-weather-station/releases/download/v$V/pi-weather-station-$V.tar.gz.sha256
   sha256sum -c pi-weather-station-$V.tar.gz.sha256 && tar xzf pi-weather-station-$V.tar.gz && cd pi-weather-station-$V
   ```

4. **Run the installer** and pick what this Pi is: `sudo ./install.sh`

   | Build | Pi | Choose |
   |---|---|---|
   | Full | outdoor Pi 4 (install this first) | 1 Full station |
   | Full | indoor Pi Zero + a screen (optional) | 2 Indoor display |
   | Lite | indoor Pi Zero + a screen | 3 Lite station, all on this Pi |

5. **Open the dashboard** at `https://weather.local:8443` and sign in.

## What it does

- **Dashboard** over HTTPS with a login: current conditions, charts from 6 hours to a year, themes and layout you can change. [More](docs/software/dashboard.md)
- **Indoor display** (Pi Zero 2 W, W or WH + Pimoroni Rainbow HAT): live readings, LEDs coloured by temperature, alarms for gusts, frost and weather warnings, a dim and night schedule. On Lite builds, stage Pico firmware from the station or upload a release ZIP from a separate display Pi. Or use a touchscreen/HDMI monitor, Inky e-paper, a Waveshare 2.13inch Touch e-Paper HAT, a 128x64 OLED or a Display HAT Mini instead. [More](docs/software/display.md)
- **Forecasts:** a barometer forecast from the station's own pressure, plus the National Weather Service forecast and warnings (US), and rain, mix or snow. [More](docs/software/forecast.md)
- **Exports:** CSV and backups to a NAS, Weather Underground, PWSweather, Windy, WOW, CWOP, openSenseMap, InfluxDB, Prometheus, Home Assistant, Uptime Kuma and webhooks. [More](docs/software/exports.md)
- **One installer** for every role, with an optional MQTT broker with TLS, certificates, a firewall and hardened services. [More](docs/software/install.md)

## Documentation

Everything is listed in **[docs/](docs/README.md)**:

| | |
|---|---|
| [Full station](docs/full/README.md) | Parts, wiring, assembly for the Pi 4 build |
| [Lite station](docs/lite/README.md) | Parts, wiring, Pico setup and assembly for the battery or solar build |
| [3D-printed parts](hardware/3d-print/README.md) | STLs, ready-made print plates, print settings, the Fusion design |
| [Software](docs/software/install.md) | Install, `weatherctl`, dashboard, display, forecast, exports, security |
| [Development](docs/development.md) | How it works, tests, releases |

Downloads (software, STL zips, Pico firmware) are on the **[Releases page](https://github.com/kromano1/pi-weather-station/releases/latest)**.

## Repository layout

```text
docs/               guides: full/, lite/, software/, development.md
hardware/3d-print/  stl/ (full, lite, shared), plates/ (full, lite), fusion/
firmware/pico/      MicroPython for the Lite station's Pico 2 W
src/weatherstation/ the station, dashboard, display and export software
install.sh          installer (run on the Pi); weatherctl, systemd/, mosquitto/ are what it installs
tests/  tools/      tests, screenshot and wiring-diagram generators
```

## Credits and licence

MIT licence (see [LICENSE](LICENSE)). Security policy: [SECURITY.md](SECURITY.md). Bundles [Chart.js](https://www.chartjs.org/) (MIT, `src/weatherstation/web/static/chartjs-LICENSE.md`). Uses Adafruit's CircuitPython BME680 and ADS1x15 drivers Pimoroni's Rainbow HAT, Inky and Display HAT Mini libraries, and luma.oled; `waveshare_epd.py` is adapted from Waveshare's Touch e-Paper HAT code (MIT).
