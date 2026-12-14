# Indoor display

<sub>[Docs](../README.md) › Software › Indoor display</sub>

The Pi Zero (2 W, W or WH) with the Pimoroni Rainbow HAT shows the live readings over MQTT, colours the LEDs by temperature and beeps on high gusts or frost.

## What the LEDs mean

| LEDs | Meaning |
|---|---|
| All 7, one colour | Outside temperature: blue at 20 °F (−7 °C) or colder, then cyan, green around 55 °F (13 °C), yellow, and red at 90 °F (32 °C) or hotter |
| Only the middle one, red | No readings yet, or the last one is older than the **Show OLD after** time |
| Rightmost (0) blinking red | An NWS warning is active for your area (the display also shows **ALRT WARN**) |
| Leftmost (6) magenta | Not the usual source: backup online readings (with a **SRC WEB** page), or, with **Use it first**, the station's readings because the online source is down |
| All off | Brightness off, or quiet hours set to off |

Brightness has five levels: off, lowest, low, medium and high. The LEDs have 32 brightness steps, and the levels use steps 1, 2, 4 and 8, each twice the last.

## Settings page

![Display settings page](../images/display-settings.png)

The Pi with the Rainbow HAT has a **Display** page: on its own web address for a display-only Pi Zero (`https://<pi>.local:8443`, its own login), or as an extra tab on the dashboard for a Lite station that runs on the same Pi. Changes apply within a few seconds.

- **Brightness:** daytime and dimmed levels. Dimming lowers the characters as well as the LEDs.
- **Night schedule:** starts from the quiet hours you set in the installer. During quiet hours the display turns off (or dims, or stays on), and it dims for an hour before (0 to skip). Quiet hours also silence the buzzer except for Extreme NWS warnings.
- **Button C:** in the daytime it steps through normal, dim and off; at night it wakes the display for a minute.
- **Status:** what the display is showing right now (station readings, backup readings or nothing yet), whether it's connected to the station, when the last reading came in, and how the backup source is doing.
- **Readings:** units, seconds per reading, which readings to cycle through (temperature, humidity, wind, gusts, pressure, Lite battery, indoor temperature, forecast word, chance of precipitation), and how long without data before it shows `OLD`.
- **Backup weather source:** see below.
- **Buzzer:** the frost and gust beeps.
- **Station connection** (display-only Pi): the station's hostname or IP, port, topic, TLS, the station's CA certificate and the display login. See below.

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
