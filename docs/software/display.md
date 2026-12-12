# Indoor display

<sub>[Docs](../README.md) › Software › Indoor display</sub>

The Pi Zero (2 W, W or WH) with the Pimoroni Rainbow HAT shows the live readings over MQTT, colours the LEDs by temperature and beeps on high gusts or frost.

## Settings page

![Display settings page](../images/display-settings.png)

The Pi with the Rainbow HAT has a **Display** page: on its own web address for a display-only Pi Zero (`https://<pi>.local:8443`, its own login), or as an extra tab on the dashboard for a Lite station that runs on the same Pi. Changes apply within a few seconds.

- **Brightness:** daytime and dimmed levels. Dimming lowers the characters as well as the LEDs.
- **Night schedule:** starts from the quiet hours you set in the installer. During quiet hours the display turns off (or dims, or stays on), and it dims for an hour before (0 to skip). Quiet hours also silence the buzzer except for Extreme NWS warnings.
- **Button C:** in the daytime it steps through normal, dim and off; at night it wakes the display for a minute.
- **Readings and buzzer:** units, seconds per reading, and the frost and gust beeps.
