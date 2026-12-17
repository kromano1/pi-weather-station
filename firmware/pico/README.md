# Lite node firmware

<sub>[Docs](../../docs/README.md) › [Lite station](../../docs/lite/README.md) › Pico firmware</sub>

MicroPython for the Raspberry Pi Pico 2 W in the [Lite station](../../docs/lite/README.md): read a BME688 (or BME680, BME280, BMP280), send the reading to the station's MQTT broker over TLS, sleep.

| File | What it does |
|---|---|
| [firmware/main.py](main.py) | Wake, read the sensor and battery, connect, send (with any readings that couldn't be sent earlier), deep-sleep |
| [firmware/bme688.py](bme688.py) | Minimal BME688 / BME680 driver: one forced-mode reading, Bosch's compensation formulas |
| [firmware/bme280.py](bme280.py) | Minimal BME280 / BMP280 driver, the same way (no gas; no humidity on the BMP280) |
| [firmware/mqtt_lite.py](mqtt_lite.py) | Minimal MQTT 3.1.1 publisher: TLS with certificate and hostname checks, QoS 1 |
| [firmware/webui.py](webui.py) | Password-protected status and settings GUI, served on port 80 over USB and for the first 10 minutes after battery-powered boot |
| [firmware/config_example.py](config_example.py) | Settings. Copy to `config.py` |
| `ca.py` | Made on the station with `sudo weatherctl lite-ca > ca.py` |

Each message is JSON on `<MQTT_TOPIC>/lite`, for example:

```json
{"temp_c": 3.42, "humidity": 81.2, "pressure_hpa": 1009.6, "gas_ohms": 91240.5,
 "battery_v": 2.97, "battery_pct": 52, "rssi": -63, "age": 0}
```

`age` is how many seconds ago the reading was taken; it's above 0 for readings that were queued while the station couldn't be reached. On the station, `weather-publisher` (the same service as the full build, with `SENSOR_SOURCE=lite`) checks the ranges, stores the reading and republishes it on the normal topics.

Set `WEBUI_ALWAYS_ON = True` in `config.py` or on the Web UI's Settings page to keep the GUI available on battery power; this keeps Wi-Fi active and uses more battery.

The driver and MQTT client also run on ordinary Python; [tests/test_lite.py](../../tests/test_lite.py) checks the BME688 and BME280 maths against Bosch's integer reference (and the datasheet's worked example), sensor detection, and the MQTT packets against a test broker.
