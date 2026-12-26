# Lite node settings. Copy to config.py on the Pico and fill in.
# On the station: sudo weatherctl lite      -> the MQTT lines below
#                 sudo weatherctl lite-ca   -> ca.py (copy it onto the Pico too)

WIFI_SSID = "your-network"
WIFI_PASSWORD = "your-wifi-password"      # 2.4 GHz network (the Pico 2 W has no 5 GHz)
WIFI_COUNTRY = "US"       # two-letter country for your local Wi-Fi channels, e.g. "US" or "GB"

WEB_PASSWORD = "your-8-char-password"   # 8+ characters; login user is "admin"
HOSTNAME = "weather-lite"               # optional: sets http://weather-lite.local

MQTT_HOST = "192.168.1.50"                # the station computer
MQTT_PORT = 8883
MQTT_USER = "lite"
MQTT_PASSWORD = "from weatherctl lite"
MQTT_TOPIC = "weather/outdoor/lite"
# If the broker certificate doesn't list the address above, put the name it
# does list here (e.g. "weatherpi.lan"). Normally leave as None.
MQTT_SERVER_NAME = None

INTERVAL = 300            # seconds between readings (60 or more; 300 = about 0.15 Wh/day)
NTP_HOST = "pool.ntp.org" # or your router / NTP server

OTA_ENABLED = True        # check Pi Zero for firmware updates after sending readings
OTA_PORT = 8080           # HTTP port serving /pico-ota/manifest.json on MQTT_HOST

WEBUI_ALWAYS_ON = False   # keep Wi-Fi and the web UI on while battery-powered (drains battery)
WEBUI_TIMEOUT_MINUTES = 10  # battery timeout only; ignored on USB; 0 = unlimited on battery
DEBUG_TIMEOUT_MINUTES = 10  # battery timeout for DEBUG stay-awake mode; 0 = unlimited

# Sensor: a BME688 (recommended), BME680, BME280 or BMP280 breakout. The node finds it
# and works out which one it is. A BME280 has no gas sensor (no air-quality reading);
# a BMP280 has no gas or humidity sensor either.
# Wiring (STEMMA QT / Qwiic cable, or 4 wires: 3V3, GND, SDA, SCL):
# SDA = GP4 (pin 6), SCL = GP5 (pin 7)
I2C_ID = 0
I2C_SDA = 4
I2C_SCL = 5
SENSOR_ADDRESS = None     # None: try 0x77 then 0x76. Or set 0x77 / 0x76 to use only that one

GAS = True                # BME688/BME680: read the gas sensor (heater runs 150 ms per reading)
HEATER_MS = 300           # BME688/BME680: heater on for this many milliseconds per reading (150-300)
BATTERY = "liion"         # "liion": solar build (18650 + charger); "aa2": 2 x lithium AA in series;
                          # "alk3" / "nimh3": 3 x alkaline / NiMH AA in series (also 6 as two
                          # 3-cell packs in parallel); "alk2": 2 x alkaline (poor below freezing);
                          # "lifepo4": one 3.2 V LiFePO4 cell (needs a LiFePO4 charger).
                          # Never more than 3 in series: VSYS takes 5.5 V at most
BATTERY_PIN = 29          # 29 = read VSYS (AA build, and solar option A: cell wired straight to VSYS).
                          # Solar option B (bq25185): 26, with two 100k resistors from the
                          # cell's + to GP26 to GND (see the guide)
BATTERY_DIVIDER = 2.0     # only for pins 26-28: (top + bottom) / bottom
TEMP_OFFSET = 0.0         # degrees C added to the temperature, if you calibrate against a reference
SENSOR_POWER_PIN = None   # None: the sensor's VIN goes to 3V3 OUT (pin 36) and is always on.
                          # 6, 7, 8 or 9: VIN goes to that GPIO instead and the sensor is powered
                          # only while reading, which turns off its power LED (and its regulator)
                          # between readings. The gas reading may be a little noisier.
# Low-battery mode (solar build): below LOW_BATTERY_V, stop using Wi-Fi and log a
# reading every LOW_BATTERY_SLEEP seconds; back to normal at RESUME_BATTERY_V.
# Defaults: 3.30 / 3.50 V for "liion", off for "aa2", 2.30 / 2.50 for "alk2", 3.45 / 3.75 for
# "alk3", 3.45 / 3.60 for "nimh3", 3.05 / 3.20 for "lifepo4". None turns it off.
# LOW_BATTERY_V = 3.30
# RESUME_BATTERY_V = 3.50
# LOW_BATTERY_SLEEP = 3600
BATTERY_OFFSET = 0.0      # volts added to the battery reading, to match a multimeter

DEBUG = False             # True: stay awake between readings even on battery (on USB power
                          # it always stays awake, so this is rarely needed)
