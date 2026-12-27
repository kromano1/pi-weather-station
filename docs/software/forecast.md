# Forecast

<sub>[Docs](../README.md) › Software › Forecast</sub>

![Forecast and warnings](../images/dashboard.png)

- **Barometer forecast (always on, no internet needed):** the Zambretti method turns sea-level pressure, its 3-hour trend and the season into a short forecast for the next ~12 hours, such as "Unsettled, rain later". It's a rough local guide; the station has no wind vane, so it skips Zambretti's wind correction.
- **Rain or snow:** when precipitation is expected, the wet-bulb temperature (from temperature and humidity) decides between rain, a rain/snow mix and snow.
- **National Weather Service (US only, free, no account):** set the station's location under **Settings → Location** on the web page (look up your town, or type the coordinates). If the forecast was turned off during the install, turn it on with `sudo weatherctl forecast`. The dashboard then shows the NWS forecast for the coming days, a 48-hour chart of temperature and chance of precipitation, and any watches, warnings or advisories as banners you can tap for details.
- **Indoor display:** adds an `FCST` page (`RAIN`, `SNOW`, `MIX`, `ICE`, `STRM`, `DRY`, or the barometer's `FAIR`/`CHNG`) and `PCPN` with the 12-hour chance. A new NWS warning plays a two-tone alarm, shows `WARN` and blinks one LED red until it ends. Quiet hours are respected except for Extreme alerts.
- **Home Assistant:** discovery adds *Barometer forecast*, *Precipitation chance (12 h)*, *Expected precipitation* and *Weather alerts* sensors.

The station can't see rain or snow falling (that needs a rain gauge); these are predictions.
