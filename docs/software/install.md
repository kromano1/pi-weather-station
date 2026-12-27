# Install and manage

<sub>[Docs](../README.md) › Software › Install and manage</sub>

One installer sets up every Pi in either build. You run it once on each Pi and tell it what that Pi is for.

| Your build | Run the installer on | Choose |
|---|---|---|
| Full station | 1. the outdoor Pi 4 | **1** Full station |
| | 2. the indoor Pi Zero, if you have the display (after the Pi 4) | **2** Indoor display |
| Lite station | the indoor Pi Zero with its screen | **3** Lite station, all on this Pi |

Each install takes about 10 minutes (20-40 on a Pi Zero W/WH) and needs the Pi on your network with internet access. The installer shows every step and command as it runs, and saves it all to `/var/log/weather-install.log`.

## Step 1: Put Raspberry Pi OS on the SD card

1. On your computer, install **[Raspberry Pi Imager](https://www.raspberrypi.com/software/)** and open it.
2. Choose your Pi model, then the operating system:
   - Pi 4 or Pi Zero 2 W: **Raspberry Pi OS Lite (64-bit)**
   - Pi Zero W or Zero WH: **Raspberry Pi OS Lite (32-bit)** (the 64-bit one doesn't run on them)
3. When it asks about OS customisation, choose **Edit settings** and set:
   - a **hostname**, such as `weather` (outdoor Pi) or `weather-display` (Pi Zero);
   - a **username and password**;
   - your **Wi-Fi** name and password (skip on a Pi 4 that uses the PoE network cable);
   - on the **Services** tab, **Enable SSH**.
4. Write the card, put it in the Pi, and power it on. Give it a couple of minutes to start.

## Step 2: Connect to the Pi

From a terminal on your computer (Terminal on a Mac, PowerShell on Windows), using the username and hostname you set:

```bash
ssh pi@weather.local
```

If `.local` doesn't resolve, use the Pi's IP address from your router instead.

## Step 3: Download the software

On the Pi, download the latest release and check it arrived intact. These commands use 2.0.17; use the newest version number shown on the **[Releases page](https://github.com/kromano1/pi-weather-station/releases/latest)**.

```bash
cd ~
V=2.0.17
curl -LO https://github.com/kromano1/pi-weather-station/releases/download/v$V/pi-weather-station-$V.tar.gz
curl -LO https://github.com/kromano1/pi-weather-station/releases/download/v$V/pi-weather-station-$V.tar.gz.sha256
sha256sum -c pi-weather-station-$V.tar.gz.sha256
tar xzf pi-weather-station-$V.tar.gz
cd pi-weather-station-$V
```

The check must print **OK**. If it doesn't, delete the file and download it again.

<details>
<summary>Or use git instead</summary>

```bash
sudo apt-get install -y git
git clone https://github.com/kromano1/pi-weather-station
cd pi-weather-station
```

</details>

## Step 4: Run the installer

```bash
sudo ./install.sh
```

It first asks **"What is this Pi?"**: pick the number from the table at the top. Then it asks a few questions; pressing Enter takes the default shown in brackets, which suits most people.

### Full station (outdoor Pi 4), choice 1

| Question | What to answer |
|---|---|
| Default units | Imperial or metric, for the dashboard |
| Where are the sensors? | **1** On this Pi |
| Station name, altitude | A name for the dashboard; your height above sea level in metres (for the pressure reading) |
| Seconds between readings, days of history | The defaults (60 s, 730 days) are fine |
| How should readings be published? | **1** Install a secured MQTT broker on this Pi, if you'll have the indoor display. **3** if not |
| Dashboard: port, listen on all interfaces, login | Keep port 443; **yes** to all interfaces; choose a username and a password (12+ characters) |
| Certificate source | **1** Create a private certificate authority on this Pi |
| Turn on the firewall? Cap the CPU? | **Yes** to both is recommended (the CPU cap keeps the Pi 4 cool in its box) |

At the end it prints:
- the **dashboard address**;
- the **certificate fingerprint**;
- if you chose the broker, the indoor display's **MQTT username and password**. These are shown only once, so save them now.

If you said yes to the CPU cap, finish with `sudo reboot`.

### Indoor display (Pi Zero + a screen), choice 2

Install the outdoor station first. The display needs three things from it:

1. **The station's certificate authority.** Copy it onto the Pi Zero. From the Pi Zero (use your own username and hostnames in place of `pi` and `weather`):

   ```bash
   scp pi@weather.local:/etc/weather/tls/ca.crt /home/pi/station-ca.crt
   ```

2. **The MQTT username and password** the station's installer printed. The username is `display`. Lost the password? Run `sudo weatherctl reconfigure` on the station to make a new one.
3. **The station's hostname**, such as `weather.local`.

Then run the installer on the Pi Zero and choose **2**:

| Question | What to answer |
|---|---|
| Indoor screen | It looks for the screen and suggests it. Which screen is on this Pi: Rainbow HAT, touchscreen or HDMI monitor, Inky e-paper, 128x64 OLED (then its chip and I2C address), Display HAT Mini or Waveshare 2.13inch Touch e-Paper HAT. See [Indoor display](display.md#which-screen) |
| Gust and frost alerts, quiet hours | When it should beep (Rainbow HAT only), and the times it stays quiet and dark, to the minute (`22` or `22:30`) |
| Display settings page | Keep port 443 and **yes** to all interfaces; choose a login for the page that sets brightness and the night schedule |
| MQTT broker | Host `weather.local`, TLS **yes**, port **8883**, CA file `/home/pi/station-ca.crt` (the full path), username `display`, and the password from the station |

### Lite station (Pi Zero + a screen), choice 3

This Pi receives the readings from the Pico 2 W outdoors. It also runs the dashboard and drives the indoor screen. Answer the station questions as above (if it asks where the sensors are, choose **2** On a Lite node). The broker is installed automatically, and you also get the screen and alert questions.

Then flash the Pico: see **[Lite station guide, step 4](../lite/README.md#4-flash-the-pico)**. It gets the station's settings from a setup file you download on the dashboard (**Settings → Pico**) and upload on the Pico's own page; nothing to copy by hand.

## Step 5: Open the dashboard

On your computer, go to **`https://weather.local`** (use your hostname), or the address the installer printed, and sign in.

At first the browser warns that the connection isn't private. That's expected: the station made its own certificate. To get rid of the warning:

1. On the station, run `sudo weatherctl show-ca`.
2. Save what it prints as `weather-ca.crt` on your computer.
3. Check that its fingerprint matches the one the installer printed.
4. Import it as a trusted certificate authority. On a Mac, open it in Keychain Access and set it to Always Trust. On Windows, import it into Trusted Root Certification Authorities.

Optional extras, on the station:
- `sudo weatherctl forecast` sets your location for the National Weather Service forecast and warnings. You can also set or change it on the web page, under **Settings → Location**; that one is used first.
- `sudo weatherctl exports` sends readings to a NAS, Weather Underground, Home Assistant and others (see [Exports](exports.md)).

## Updating

**From the web page** (stations and display Pis): open **Settings → Updates** and press **Install**. The page checks GitHub once a day and marks **Settings** with a dot when there's a new version; **Check for updates** looks right away. When it's done, the page says whether the update was successful, after checking that the services are running, and shows the log. (To turn the daily check off, set `UPDATE_CHECK=0` in `/etc/weather/weather.conf` and run `sudo weatherctl restart`.) It downloads the release from GitHub, checks its SHA-256 checksum and runs the upgrade below; the page shows progress and refreshes by itself (it's unreachable for a minute while the services restart). `sudo weatherctl update` does the same from the command line. This works from the first version that has it onward; an older install needs one update by hand first.

**By hand:** get the new version, then upgrade without any questions:

```bash
cd pi-weather-station
git pull                       # or download and unpack the new release (step 3)
sudo ./install.sh --upgrade
```

`--upgrade` installs the new code, Python libraries and services and restarts them. Your settings, passwords, certificates, broker, firewall and data stay exactly as they are. Run it from the new copy: `sudo weatherctl reconfigure` runs the installer saved by the last install, not the new one.

To change settings as well, run `sudo ./install.sh` (no option) instead: it asks every question again, with your current answers as the defaults.

## Managing it

```text
sudo weatherctl status            Service status, last reading, certificate expiry
sudo weatherctl logs [web|...]    Follow logs (publisher, web, uploader, forecast, nas, ...)
sudo weatherctl restart           Restart the services
sudo weatherctl passwd [user]     Set the dashboard login
sudo weatherctl backup [file]     Safe copy of the database while running
sudo weatherctl forecast          Set the location for the NWS forecast and warnings
sudo weatherctl exports           Set up NAS and weather-network exports (status | test)
sudo weatherctl renew-cert        New server certificate from the local CA (automatic in its last 60 days)
sudo weatherctl show-ca           Print the CA certificate to trust
sudo weatherctl lite | lite-ca    Settings and certificate for a Lite node's Pico
sudo weatherctl reconfigure       Re-run the questions (data kept)
sudo weatherctl uninstall         Remove (add --purge to delete data and settings)
```

Settings live in `/etc/weather/weather.conf`; change them with `weatherctl reconfigure`.

Port 80 (`http://`) only leads browsers to the HTTPS page. If another program already uses port 80, the installer says so and leaves it alone. To turn the redirect off, add `HTTP_REDIRECT=0` to `/etc/weather/weather.conf` and run `sudo weatherctl reconfigure`.

## Troubleshooting

**Wi-Fi power saving.** On a Pi with Wi-Fi the installer turns power saving off (`/etc/NetworkManager/conf.d/weather-wifi-powersave-off.conf`), because with it on a Pi Zero can vanish from the network for minutes at a time. To do it by hand on an older install:

```bash
printf '[connection]\nwifi.powersave = 2\n' | sudo tee /etc/NetworkManager/conf.d/weather-wifi-powersave-off.conf
sudo nmcli general reload conf
sudo iw wlan0 set power_save off
iw wlan0 get power_save      # Power save: off
```


| Problem | Try |
|---|---|
| `ssh: Could not resolve hostname` | Use the Pi's IP address from your router |
| The checksum doesn't say OK | Download the file again; don't run a file that fails the check |
| Dashboard won't load | `sudo weatherctl status` on the station; the dashboard is `https://` (an `http://` address leads there by itself). Stations set up before 2.0.13 usually use port 8443: add `:8443` to the address, or change the port with `sudo weatherctl reconfigure` |
| No readings on the dashboard | `sudo weatherctl logs publisher`; check the sensor wiring (`i2cdetect -y 1` should show 0x77 and 0x48) |
| Display shows nothing | On the Pi Zero, `sudo weatherctl logs display`: usually the broker address, password or CA file |
| A Pi Zero drops off the network (no ping or SSH) but is still running | Wi-Fi power saving. The installer turns it off; on a Pi installed before that, run `iw wlan0 get power_save` and see the note below |
