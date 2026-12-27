# Exports

<sub>[Docs](../README.md) › Software › Exports</sub>

Run `sudo weatherctl exports` on the Pi that keeps the readings and pick what to set up: the outdoor station for a full build, or the indoor Pi Zero for a Lite station (it runs everything, so its exports, NAS backups included, are set up there). A display-only Pi has no exports. Nothing is sent anywhere until you turn it on.

```text
sudo weatherctl exports           menu
sudo weatherctl exports status    what's on, last success, last error
sudo weatherctl exports test      send the latest reading everywhere now (and run the NAS export)
sudo weatherctl logs uploader     follow the upload log
sudo weatherctl logs nas          follow the NAS export log
```

The dashboard's **Settings → Exports** tab shows the same status, plus CSV, JSON and full-database downloads.

![Exports](../images/exports.png)

| Export | What it does |
|---|---|
| **NAS** (NFS or SMB) | Hourly job writes a CSV per finished day, a daily SQLite backup (keeps 14 by default) and `latest.json`. Mounted on demand, so the NAS can be off at night; missed days are caught up. |
| Weather Underground, PWSweather | Personal weather station uploads (WU protocol over HTTPS). |
| Windy | Windy Stations API v2 (2026), station password sent as a bearer token. |
| WOW | WOW-BE (wow.meteo.be), the successor to the UK Met Office WOW. |
| CWOP | Citizen Weather Observer Program over APRS-IS; feeds NOAA. |
| openSenseMap | Open-data sensor map. |
| InfluxDB 2.x | Line protocol for Grafana. |
| Prometheus | `/metrics` on the dashboard, bearer-token protected. |
| Home Assistant | MQTT discovery: sensors appear automatically. |
| Uptime Kuma | Push heartbeat that goes down when readings stop. |
| Webhook | JSON POST signed with HMAC-SHA256. |

The dashboard also downloads CSV or JSON for any range, and a full SQLite backup.

Where things live:

| File | Contents | Permissions |
|---|---|---|
| `/etc/weather/exports.conf` | On/off switches, station IDs, URLs, intervals | root:weather 0640 |
| `/etc/weather/exports.secrets` | API keys and passwords | root 0600 |
| `/etc/weather/metrics_token` | Prometheus bearer token | root 0600 |
| `/etc/weather/nas-smb.cred` | SMB username/password | root 0600 |
| `/var/lib/weather/exports-status.json`, `nas-status.json` | Last results, shown on the dashboard | weather 0600 |

## Forecast (National Weather Service)

`sudo weatherctl forecast` (or the first item in the exports menu) asks for the station's latitude, longitude and an optional contact email, which the NWS asks apps to include in their User-Agent. A [location set on the web page](dashboard.md#location) is used instead of the one entered here. The `weather-forecast` service then refreshes the forecast every 30 minutes and alerts every 5 minutes, and saves them to `/var/lib/weather/forecast.json`. Coverage is the US only; elsewhere it stops with a message and the barometer forecast carries on.

## NAS (NFS or SMB)

An hourly timer (`weather-nas-export.timer`) writes, under a folder named after the station:

```text
<share>/<station>/csv/2026/weather-2026-12-03.csv    one file per finished day
<share>/<station>/backups/weather-20261203.db        daily SQLite snapshot (14 kept by default)
<share>/<station>/latest.json                        newest reading
```

- The share is mounted **on demand** (`mnt-weathernas.automount`) and unmounted after 5 idle minutes, so a NAS that shuts down overnight is fine. A run that can't reach it fails cleanly and the next run catches up every missed day (up to 400 days).
- Files are written to a temporary name and renamed, so a half-written file never appears.
- The job refuses to write if `/mnt/weathernas` isn't actually a mounted share, so a missing NAS can't fill the SD card.

**TrueNAS (NFS):**
1. Create a dataset, e.g. `tank/weather`.
2. Shares → NFS → add `/mnt/tank/weather`. Under *Networks/Hosts*, allow only the station's IP. Set *Mapall User/Group* to a user that owns the dataset (or give UID/GID of the station's `weather` user write access; the menu shows the numbers).
3. In the menu choose NFS, server `truenas.lan`, path `/mnt/tank/weather`, version 4.2.

**SMB (Windows, Synology, TrueNAS SMB):** give a dedicated user write access to the share. The menu asks for the user and password. SMB 3.1.1 is used, with encryption on by default.

## Weather networks

| Service | Sign up | You enter | Interval |
|---|---|---|---|
| Weather Underground | wunderground.com → My Devices → Add New Device → Other | Station ID, station key | 60 s (min 30) |
| PWSweather | pwsweather.com → add station | Station ID, API key | 5 min |
| Windy | stations.windy.com → add station → Connection | Station ID, station password | 5 min (Windy's minimum) |
| WOW | wow.meteo.be (WOW-BE replaces the UK Met Office WOW in 2026) | Site ID, authentication key | 5 min (WOW's minimum) |
| CWOP | wxqa.com for a CW/DW/EW/FW ID, or your ham callsign | ID, latitude, longitude (and APRS passcode for hams) | 10 min (min 5) |
| openSenseMap | opensensemap.org → new senseBox with the sensors you want | Box ID, sensor IDs, access token | 5 min |

Sent fields: temperature, humidity, dew point, sea-level pressure, wind speed and gust (no wind direction: the anemometer has no vane). Readings go out only when there's a new one, and failures back off up to 8× the interval.

## Home lab

**InfluxDB 2.x:** URL, org, bucket and a write-only token for that bucket. Measurement `weather`, tag `station`, fields `temp_c`, `humidity`, `pressure_hpa`, `pressure_sl_hpa`, `gas_ohms`, `wind_ms`, `gust_ms`, `wind_dir_deg` (with a wind vane), `cpu_temp_c`, `throttled`. Weather Underground, PWSWeather, WOW, Windy and CWOP get the wind direction too when a vane is fitted. For a private CA, give its file path.

**Prometheus:** turn on *Prometheus /metrics*; the menu prints a ready-made scrape job:

```yaml
- job_name: weather
  scheme: https
  authorization: { credentials: "<token from the menu>" }
  tls_config: { ca_file: /etc/prometheus/weather-ca.crt }   # copy of /etc/weather/tls/ca.crt
  static_configs: [{ targets: ["weatherpi.local:443"] }]
```

Metrics: `weather_temperature_celsius`, `weather_humidity_percent`, `weather_pressure_station_hpa`, `weather_pressure_sea_level_hpa`, `weather_wind_speed_mps`, `weather_wind_gust_mps`, `weather_gas_resistance_ohms`, `weather_cpu_temperature_celsius`, `weather_throttled_flags`, `weather_last_reading_timestamp_seconds`.

**Home Assistant:** turn on MQTT discovery. If the station runs its own broker, the menu can create a `homeassistant` login (shown once). In Home Assistant add the MQTT integration with the station's hostname, port 8883, TLS with the station's CA, and that login. Eight sensors appear under one device; they show *unavailable* if the station goes offline. With a Rainbow HAT indoor display sending indoor readings, *Indoor temperature* and *Indoor pressure* appear too (unavailable 15 minutes after the display stops sending).

**Uptime Kuma:** add a *Push* monitor and paste its push URL. The station reports *up* while readings are fresh and *down* (with a message) if no new reading arrives for 10 minutes.

**Webhook:** every reading is POSTed as JSON:

```json
{"station": "Backyard Weather", "ts": 1796400000, "reading": {"temp_c": 4.2, "humidity": 71.3, "...": "..."}}
```

Headers `X-Weather-Timestamp` and `X-Weather-Signature: sha256=<hex>`, where the signature is HMAC-SHA256 with the secret shown in the menu over `<timestamp>.<body>`. Check it, and reject old timestamps, before trusting the data. In Python:

```python
expected = "sha256=" + hmac.new(secret, ts.encode() + b"." + body, hashlib.sha256).hexdigest()
ok = hmac.compare_digest(expected, request.headers["X-Weather-Signature"])
```
