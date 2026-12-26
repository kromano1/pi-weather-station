# Dashboard

<sub>[Docs](../README.md) › Software › Dashboard</sub>

Open `https://<station>.local` and sign in (add `:8443`, or your own port, if the station was set up with one). Plain `http://<station>.local` works too: it leads to the `https://` page, whatever its port.

![Dashboard](../images/dashboard.png)

- Current conditions: temperature with today's high/low and dew point, humidity, sea-level pressure with its 3-hour trend, wind with Beaufort description and gusts, gas resistance, station health (CPU temperature and throttling), and **Indoors**: the temperature and pressure from a Rainbow HAT indoor display, and how much warmer or colder it is than outside (see [Indoor sensor](display.md#indoor-sensor-rainbow-hat)).
- Charts for 6 h, 24 h, 7 d, 30 d and 1 y: temperature and dew point (and indoors, when a Rainbow HAT display sends it), humidity, pressure, wind and gusts, gas resistance, CPU temperature. Each has its unit on the axis, ticks on round times, and a minimum scale (10 °F / 5 °C for temperature, 10 hPa for pressure) so a small wobble doesn't fill the chart. The small lines on the temperature and air-quality cards show the same range, with their top and bottom values and start and end times.
- °F/mph or °C/m/s toggle, CSV export, light and dark themes. Refreshes every minute.

## Customize

**Settings** in the menu holds everything else, in tabs: Display (with an indoor display), Customize, Pico (Lite), Exports, Updates and Account.

![Updates tab](../images/updates.png)

The **Customize** tab changes the dashboard for every device. Colour, theme and background choices preview live before you save.

- **Appearance:** title, light/dark/automatic theme, 8 accent colours, background (sky that changes with the time of day, gradient, or plain), comfortable or compact spacing.
- **Units and time:** °F/mph or °C/m/s, pressure in hPa, inHg or mmHg, 12- or 24-hour clock.
- **Layout:** show, hide and reorder the cards and charts.
- **Charts:** default range, smooth/straight/stepped lines, shaded area, height, charts per row, refresh rate.
- **Alerts:** frost, heat and gust thresholds, shown as a banner. Stale data and Pi throttling are always flagged.

![Customize](../images/customize.png)
