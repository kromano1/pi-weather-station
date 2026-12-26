# Development

<sub>[Docs](README.md) › Development</sub>

## How it works

```text
BME688 ─┐                                    ┌─> SQLite (/var/lib/weather) ──> weather-web (gunicorn + Flask, HTTPS)
ADS1115 ┴─> weather-publisher (every 60 s) ──┤
(anemometer)                                 └─> MQTT weather/outdoor (retained JSON) ──> weather-display (screen)
```

| Service | Runs on | Does |
|---|---|---|
| `weather-publisher` | Station | Samples wind every second; every interval stores average/gust and BME688 readings, publishes JSON |
| `weather-web` | Station, display | Dashboard and JSON API (`/api/latest`, `/api/history?range=24h`, `/api/export.csv`); on a display-only Pi, just the Display settings page |
| `weather-redirect.socket` | Station, display | Holds port 80 and starts `weather-redirect` when a browser uses an `http://` address: it answers with a redirect to the HTTPS page and stops after 5 quiet minutes |
| `weather-display` | Display | Subscribes to the topic and drives the screen: the Rainbow HAT (`display.py`), or e-paper, OLED or LCD (`panels.py`); for a touchscreen/HDMI it only feeds the `/kiosk` page. Writes `/run/weather-display/display_status.json` (in memory) for the settings page and kiosk |
| `weather-uploader` | Station | Sends readings to the enabled weather networks and home-lab tools |
| `weather-forecast` | Station | Fetches the NWS forecast and alerts every few minutes (when turned on) |
| `weather-nas-export.timer` | Station (optional) | Hourly CSV and backup copy to the NAS |
| `weather-cert.timer` | Station, display | Weekly: renews the local certificate in its last 60 days |
| `mosquitto` | Station (optional) | MQTT broker with TLS, password auth and ACLs |

Message format (`weather/outdoor`, retained; `weather/outdoor/status` is `online`/`offline`):

```json
{"ts": 1796400000, "temp_c": 4.2, "humidity": 71.3, "pressure_hpa": 1012.4,
 "pressure_sl_hpa": 1015.4, "gas_ohms": 84213.0, "wind_ms": 3.1, "gust_ms": 7.8,
 "cpu_temp_c": 41.2, "throttled": 0}
```

`weather-publisher` and `weather-display` report to systemd every 20 seconds (`sdnotify.py`); if their main loop gets stuck for 5 minutes, systemd restarts them. A sensor that stops answering doesn't stop the publisher: its fields are empty and it's tried again every 30 seconds.

Anemometer calibration (Adafruit #1733 defaults) can be changed in `weather.conf`: `ANEMO_V_MIN=0.4`, `ANEMO_V_MAX=2.0`, `ANEMO_WIND_MAX=32.4`.

## Building and testing

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements/dev.txt
python -m pytest -q
./make-release.sh        # builds dist/: software tarball, STL and firmware zips, checksums
```

The sensor code talks to I2C through a small `smbus2` adapter, so the tests run without hardware. The other screens are drawn with Pillow (`panels.py`), so their pictures can be checked without one too: `tools/screen_previews.py` remakes the screen images in the display docs. `detect-screen` is tested with a fake `i2cdetect`.

`tools/screenshots.py` remakes the dashboard screenshots from made-up data (a generic station name and a fictional town), so nothing in them points at a real location.

To publish a release, bump `VERSION` (and `pyproject.toml`), add a `CHANGELOG.md` entry and push to `main`. Once CI has passed, the Release workflow publishes it by itself; a push without a new version publishes nothing. (Pushing a tag such as `v2.0.0`, or **Actions → Release → Run workflow**, still works.) The Release workflow runs the tests, builds the files with `make-release.sh` and attaches them to a GitHub release.

## Similar projects

- [WeeWX](https://github.com/weewx/weewx): mature weather station software with reports and uploads to weather services. Supporting this hardware there would need a custom driver.
- [kootnet-sensors](https://github.com/chad-ermacora/kootnet-sensors): Pi sensor logger with SQLite and MQTT.
