# Lite node settings. Copy to config.py on the Pico and fill in.
# On the station: sudo weatherctl lite      -> the MQTT lines below
#                 sudo weatherctl lite-ca   -> ca.py (copy it onto the Pico too)

WIFI_SSID = "your-network"
WIFI_PASSWORD = "your-wifi-password"      # 2.4 GHz network (the Pico 2 W has no 5 GHz)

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

# Wiring (STEMMA QT cable to the BME688): SDA = GP4 (pin 6), SCL = GP5 (pin 7)
I2C_ID = 0
I2C_SDA = 4
I2C_SCL = 5
BME688_ADDRESS = 0x77     # 0x76 if the board's address jumper is bridged

GAS = True                # read the gas sensor (raw resistance; heater runs 150 ms per reading)
BATTERY = "liion"         # "liion": solar build (18650 + charger); "aa2": 2 x lithium AA in series
BATTERY_PIN = 29          # 29 = read VSYS (AA build, and solar option A: cell wired straight to VSYS).
                          # Solar option B (bq25185): 26, with two 100k resistors from the
                          # cell's + to GP26 to GND (see the guide)
BATTERY_DIVIDER = 2.0     # only for pins 26-28: (top + bottom) / bottom
TEMP_OFFSET = 0.0         # degrees C added to the temperature, if you calibrate against a reference
# Low-battery mode (solar build): below LOW_BATTERY_V, stop using Wi-Fi and log a
# reading every LOW_BATTERY_SLEEP seconds; back to normal at RESUME_BATTERY_V.
# Defaults: 3.30 / 3.50 V for "liion", off for "aa2". None turns it off.
# LOW_BATTERY_V = 3.30
# RESUME_BATTERY_V = 3.50
# LOW_BATTERY_SLEEP = 3600
BATTERY_OFFSET = 0.0      # volts added to the battery reading, to match a multimeter

DEBUG = False             # True: stay awake between readings even on battery (on USB power
                          # it always stays awake, so this is rarely needed)
