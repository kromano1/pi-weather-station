# Documentation

New here? Pick a build on the [main page](../README.md#choose-your-build), then follow its guide from the top.

## Full station (Raspberry Pi 4, with wind)

1. [Overview and build order](full/README.md)
2. [Parts and wiring](full/hardware.md) (also as a Word document: [parts-list.docx](full/parts-list.docx))
3. [3D-printed parts](../hardware/3d-print/README.md)
4. [Assembly](full/assembly.md)
5. [Install the software](software/install.md)

## Lite station (Pico 2 W, battery or solar)

1. [The Lite guide](lite/README.md): parts, wiring, software, the Pico, printing and assembly
2. [3D-printed parts](../hardware/3d-print/README.md#lite-station)
3. [Pico firmware](../firmware/pico/README.md)

## Software (both builds)

| | |
|---|---|
| [Install and manage](software/install.md) | The installer, roles, `weatherctl` |
| [Dashboard](software/dashboard.md) | Readings, charts, the Customize page |
| [Indoor display](software/display.md) | Which screen (Rainbow HAT, touchscreen/HDMI, Inky e-paper, Waveshare touch e-paper, OLED, Display HAT Mini), what it shows, settings page, brightness and night schedule |
| [Forecast](software/forecast.md) | Barometer forecast, NWS forecast and warnings, rain or snow |
| [Exports](software/exports.md) | NAS, weather networks, Home Assistant, InfluxDB, Prometheus and more |
| [Security](software/security.md) | How the station is locked down |

## Development

[How it works, tests and releases](development.md). Changes by version: [CHANGELOG.md](../CHANGELOG.md).
