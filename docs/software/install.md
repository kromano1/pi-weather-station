# Install and manage

<sub>[Docs](../README.md) › Software › Install and manage</sub>

The same installer sets up every role: the full build's outdoor station and indoor display, or the Lite build's all-in-one Pi Zero.

## Install

Requirements: Raspberry Pi OS (Bookworm or newer), Lite recommended, with network access during installation.

1. Download the latest release `.tar.gz` and its `.sha256` file from the [Releases page](https://github.com/kromano1/pi-weather-station/releases/latest) onto the Pi, then verify it:

   ```bash
   sha256sum -c pi-weather-station-1.3.0.tar.gz.sha256
   tar xzf pi-weather-station-1.3.0.tar.gz
   cd pi-weather-station-1.3.0
   sudo ./install.sh
   ```

   Or from a clone: `git clone https://github.com/kromano1/pi-weather-station && cd pi-weather-station && sudo ./install.sh`

2. Answer the prompts. The installer asks which role the Pi has:

   **Outdoor station** asks for the station name, altitude, reading interval, history to keep, MQTT (install a broker on this Pi / use yours / none), dashboard port and login, certificate (local CA or your own), firewall and cooling tweaks.

   **Indoor display** asks for alert thresholds, quiet hours, the broker's address, CA file, username and password, and a login for its settings page.

   **Lite station, all on this Pi** (Pi Zero 2 W + Rainbow HAT) asks the station questions and the display's alert settings. One Pi then receives the Lite node and runs the dashboard and the display. See [Lite station guide](../lite/README.md).

3. Full build: install the station first. If you chose its built-in broker, it prints the display's MQTT password once. Copy `/etc/weather/tls/ca.crt` from the station to the display Pi, then run the installer there.

4. Open `https://<station>.local:8443`. To remove the browser warning, import the station's CA certificate (`sudo weatherctl show-ca`) into your computer's trust store, after checking the fingerprint the installer printed.

## Managing it

```text
sudo weatherctl status            Service status, last reading, certificate expiry
sudo weatherctl logs [web|...]    Follow logs (publisher, web, uploader, forecast, nas, ...)
sudo weatherctl restart           Restart the services
sudo weatherctl passwd [user]     Set the dashboard login
sudo weatherctl backup [file]     Safe copy of the database while running
sudo weatherctl forecast          Set the location for the NWS forecast and warnings
sudo weatherctl exports           Set up NAS and weather-network exports (status | test)
sudo weatherctl renew-cert        New server certificate from the local CA
sudo weatherctl show-ca           Print the CA certificate to trust
sudo weatherctl reconfigure       Re-run the prompts (data kept)
sudo weatherctl uninstall         Remove (add --purge to delete data and settings)
```

Settings live in `/etc/weather/weather.conf`; change them with `weatherctl reconfigure`.
