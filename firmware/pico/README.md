# Lite node firmware

<sub>[Docs](../../docs/README.md) › [Lite station](../../docs/lite/README.md) › Pico firmware</sub>

MicroPython for the Raspberry Pi Pico 2 W in the [Lite station](../../docs/lite/README.md): read a BME688 (or BME680, BME280, BMP280), send the reading to the station's MQTT broker over TLS, sleep.

| File | What it does |
|---|---|
| [firmware/main.py](main.py) | Wake, read the sensor and battery, connect, send (with any readings that couldn't be sent earlier), deep-sleep |
| [firmware/bme688.py](bme688.py) | Minimal BME688 / BME680 driver: one forced-mode reading, Bosch's compensation formulas |
| [firmware/bme280.py](bme280.py) | Minimal BME280 / BMP280 driver, the same way (no gas; no humidity on the BMP280) |
| [firmware/mqtt_lite.py](mqtt_lite.py) | Minimal MQTT 3.1.1 publisher: TLS with certificate and hostname checks, QoS 1 |
| [firmware/ota.py](ota.py) | Downloads and verifies staged firmware updates from the station |
| [firmware/webui.py](webui.py) | Password-protected status and settings GUI, served on port 80 over USB and for the first 10 minutes after battery-powered boot |
| [firmware/config_example.py](config_example.py) | Settings. Copy to `config.py` |
| `version.txt` | Generated in each firmware release ZIP; identifies the installed release |
| `ca.py` | Made on the station with `sudo weatherctl lite-ca > ca.py` |

Each message is JSON on `<MQTT_TOPIC>/lite`, for example:

```json
{"temp_c": 3.42, "humidity": 81.2, "pressure_hpa": 1009.6, "gas_ohms": 91240.5,
 "battery_v": 2.97, "battery_pct": 52, "rssi": -63, "age": 0, "firmware_version": "2.0.0"}
```

`age` is how many seconds ago the reading was taken; it's above 0 for readings that were queued while the station couldn't be reached. On the station, `weather-publisher` (the same service as the full build, with `SENSOR_SOURCE=lite`) checks the ranges, stores the reading and republishes it on the normal topics.

**Keep Web UI on while battery-powered** keeps Wi-Fi and the browser UI available; **Stay awake on battery (DEBUG)** additionally prints verbose logs for serial/REPL troubleshooting. You don't need both for browser access. Each has its own timeout in minutes (`WEBUI_TIMEOUT_MINUTES` and `DEBUG_TIMEOUT_MINUTES`, both 10 by default); set a timeout to `0` for unlimited on battery. They are added to the first 10 minutes after startup, and time on USB doesn't count. Both timeouts are ignored on USB power: the Pico stays awake and the Web UI remains available until USB power is removed. Low-battery mode still suspends the UI when battery-powered.

The driver and MQTT client also run on ordinary Python; [tests/test_lite.py](../../tests/test_lite.py) checks the BME688 and BME280 maths against Bosch's integer reference (and the datasheet's worked example), sensor detection, and the MQTT packets against a test broker.

The station stages updates from its checked-out `firmware/pico` files or an uploaded `lite-firmware-<version>.zip` on the Updates tab of Settings. A separate display-only Pi can send that ZIP to the Lite station from its own Updates tab. The Pico checks the station's `/pico-ota/manifest.json` and `/pico-ota/settings.json` endpoints at each reading, on USB power or with its battery at 20 % or more (after a failed send, on USB power only). `boot.py` undoes an update that won't load or can't finish a wake in three starts, from the `.bak` copies; updates install it once and never replace it. SHA-256 hashes are checked before replacing firmware files; `ca.py` and queued state are protected. `config.py` is preserved unless the uploaded ZIP includes it and the user explicitly confirms the overwrite. An existing installation without `ota.py` needs a one-time USB firmware copy first.

The Pico Web UI's **Upload** page also remains available and accepts one allowed `.py` file at a time (not the full firmware ZIP or `version.txt`). Use the station's Settings → Updates to stage a complete release bundle.
