#!/usr/bin/env bash
# Pi Weather Station installer.
#
#   sudo ./install.sh                 # install, or change settings, with prompts
#   sudo ./install.sh --reconfigure   # change settings, keep data
#   sudo ./install.sh --upgrade       # new version, no questions: keeps settings,
#                                     # passwords, certificates and data
#
# Roles:
#   station  Outdoor Pi 4: sensors, local database, HTTPS dashboard,
#            optional local MQTT broker (mosquitto) with TLS.
#            Or, for the Lite build, any Pi/Debian machine indoors that
#            receives readings from a Pico 2 W sensor node over MQTT.
#   display  Indoor Pi Zero (2 W, W or WH) with a Rainbow HAT: shows the readings.
set -Eeuo pipefail
umask 022

APP_VERSION="$(cat "$(dirname "$0")/VERSION" 2>/dev/null || echo unknown)"
SRC_DIR="$(cd "$(dirname "$0")" && pwd)"
CONF_DIR=/etc/weather
CONF="$CONF_DIR/weather.conf"
TLS_DIR="$CONF_DIR/tls"
STATE_DIR=/var/lib/weather
APP_DIR=/opt/weather
VENV="$APP_DIR/venv"
SVC_USER=weather

trap 'echo; echo "ERROR: install failed at line $LINENO. Nothing further was changed." >&2; echo "Full output: /var/log/weather-install.log" >&2' ERR

# ---------------------------------------------------------------------------
# Output and prompt helpers
# ---------------------------------------------------------------------------
bold() { printf '\033[1m%s\033[0m\n' "$*"; }
info() { printf '  %s\n' "$*"; }
warn() { printf '\033[33mWARNING:\033[0m %s\n' "$*" >&2; }
die()  { printf '\033[31mERROR:\033[0m %s\n' "$*" >&2; exit 1; }

# Progress: numbered steps with timings, each command's output shown (indented) and
# kept in the install log.
LOG=/var/log/weather-install.log
STEP=0 STEPS=0 STEP_START=0 STEP_NAME=""
step() {
  step_done
  STEP=$((STEP + 1)); STEP_START=$SECONDS; STEP_NAME=$1
  echo
  printf '\033[1m[%d/%d] %s\033[0m  (%s)\n' "$STEP" "$STEPS" "$1" "$(date +%H:%M:%S)"
  printf '\n[%d/%d] %s  %s\n' "$STEP" "$STEPS" "$1" "$(date '+%F %T')" >>"$LOG"
}
step_done() {
  (( STEP > 0 )) || return 0
  local t=$((SECONDS - STEP_START))
  printf '  \033[32mdone\033[0m: %s in %dm %02ds\n' "$STEP_NAME" $((t / 60)) $((t % 60))
}
# run CMD...: show what's running, then its output indented; all of it also goes to $LOG
run() {
  printf '  \033[2m$ %s\033[0m\n' "$*"
  printf '$ %s\n' "$*" >>"$LOG"
  "$@" 2>&1 | tee -a "$LOG" | sed -u 's/^/    /'
}

# ask VAR "Question" "default" "regex" "hint"
ask() {
  local __var=$1 q=$2 def=${3-} re=${4-.*} hint=${5-} ans
  while true; do
    if [[ -n $def ]]; then read -r -p "  $q [$def]: " ans || exit 1; ans=${ans:-$def}
    else read -r -p "  $q: " ans || exit 1; fi
    if [[ $ans =~ $re ]]; then printf -v "$__var" '%s' "$ans"; return; fi
    echo "    Invalid value.${hint:+ $hint}"
  done
}

# ask_yn VAR "Question" y|n
ask_yn() {
  local __var=$1 q=$2 def=$3 ans
  while true; do
    read -r -p "  $q [$([[ $def == y ]] && echo Y/n || echo y/N)]: " ans || exit 1
    ans=${ans:-$def}
    case ${ans,,} in y|yes) printf -v "$__var" y; return ;; n|no) printf -v "$__var" n; return ;; esac
  done
}

# ask_secret VAR "Question" minlen  (input hidden, asked twice)
ask_secret() {
  local __var=$1 q=$2 min=${3:-1} a b
  while true; do
    read -r -s -p "  $q: " a || exit 1; echo
    if (( ${#a} < min )); then echo "    Must be at least $min characters."; continue; fi
    if [[ $a == *$'\n'* ]]; then echo "    No line breaks."; continue; fi
    read -r -s -p "  Repeat: " b || exit 1; echo
    [[ $a == "$b" ]] && { printf -v "$__var" '%s' "$a"; return; }
    echo "    They don't match, try again."
  done
}

# Choose from a numbered list. choose VAR "Question" default option...
choose() {
  local __var=$1 q=$2 def=$3; shift 3
  local i=1 o ans
  echo "  $q"
  for o in "$@"; do echo "    $i) $o"; i=$((i + 1)); done
  while true; do
    read -r -p "  Choice [$def]: " ans || exit 1; ans=${ans:-$def}
    if [[ $ans =~ ^[0-9]+$ ]] && (( ans >= 1 && ans <= $# )); then printf -v "$__var" '%s' "$ans"; return; fi
  done
}

RE_HOST='^[A-Za-z0-9]([A-Za-z0-9.:-]{0,252})$'
RE_PORT='^([1-9][0-9]{0,3}|[1-5][0-9]{4}|6[0-4][0-9]{3}|65[0-4][0-9]{2}|655[0-2][0-9]|6553[0-5])$'
RE_TOPIC='^[A-Za-z0-9_/-]{1,128}$'
RE_USER='^[A-Za-z0-9._-]{1,32}$'
RE_NAME='^[A-Za-z0-9 ._()-]{1,60}$'
RE_NUM='^-?[0-9]+(\.[0-9]+)?$'
RE_INT='^[0-9]+$'
RE_CLOCK='^([01]?[0-9]|2[0-3])(:[0-5][0-9])?$'
RE_CIDR='^([0-9]{1,3}\.){3}[0-9]{1,3}/([0-9]|[12][0-9]|3[0-2])(,([0-9]{1,3}\.){3}[0-9]{1,3}/([0-9]|[12][0-9]|3[0-2]))*$'

# Existing settings become the defaults when re-running.
declare -A OLD=()
# Wind vane on a spare ADS1115 input (the anemometer uses ADS1115_CHANNEL, 0 by default).
ask_wind_vane() {
  local ads; ads=$(old ADS1115_CHANNEL 0)
  WIND_VANE_TYPE=$(old WIND_VANE_TYPE resistor); WIND_VANE_PULLUP=$(old WIND_VANE_PULLUP 10000)
  WIND_VANE_SUPPLY_V=$(old WIND_VANE_SUPPLY_V 3.3); WIND_VANE_OFFSET=$(old WIND_VANE_OFFSET 0)
  ask_yn VANE_YN "Is a wind vane wired to the ADS1115?" "$([[ $(old WIND_VANE_CHANNEL -1) -ge 0 ]] && echo y || echo n)"
  if [[ $VANE_YN != y ]]; then
    WIND_VANE_CHANNEL=-1
    info "The display's DIR page uses the online wind direction (backup source) until one is fitted."
    return
  fi
  local def; def=$(old WIND_VANE_CHANNEL -1); [[ $def -ge 0 ]] || def=$(( ads == 1 ? 2 : 1 ))
  while true; do
    ask WIND_VANE_CHANNEL "ADS1115 input the vane is on (0-3, not $ads)" "$def" '^[0-3]$'
    [[ $WIND_VANE_CHANNEL != "$ads" ]] && break
    echo "    The anemometer is on input $ads; pick another."
  done
  choose VANE_KIND "Vane type" "$([[ $WIND_VANE_TYPE == pot ]] && echo 2 || echo 1)" \
    "Reed switches and resistors (SparkFun/Argent/Davis-style, 16 points) with a pull-up" \
    "Potentiometer or 0-3.3 V output (continuous)"
  WIND_VANE_TYPE=$([[ $VANE_KIND == 2 ]] && echo pot || echo resistor)
  if [[ $WIND_VANE_TYPE == resistor ]]; then
    ask WIND_VANE_PULLUP "Pull-up resistor in ohms" "$WIND_VANE_PULLUP" "$RE_NUM"
  fi
  ask WIND_VANE_OFFSET "Degrees to add so north reads 0 (0 if the vane's N mark faces north)" \
    "$WIND_VANE_OFFSET" "$RE_NUM"
}

load_old_config() {
  [[ -f $CONF ]] || return 0
  local k v
  while IFS='=' read -r k v; do
    [[ $k =~ ^[A-Z][A-Z0-9_]*$ ]] && OLD[$k]=$v
  done < "$CONF"
}
old() { printf '%s' "${OLD[$1]-${2-}}"; }

# ---------------------------------------------------------------------------
# Checks
# ---------------------------------------------------------------------------
preflight() {
  [[ $EUID -eq 0 ]] || die "Run with sudo: sudo ./install.sh"
  local os_ids
  # Read in a subshell so os-release variables don't leak into this script.
  # shellcheck disable=SC1091
  os_ids=$( [[ -r /etc/os-release ]] && . /etc/os-release && echo "${ID:-} ${ID_LIKE:-}" ) || true
  [[ " $os_ids " == *" debian "* || " $os_ids " == *" raspbian "* ]] \
    || die "This installer supports Raspberry Pi OS / Debian only."
  for f in pyproject.toml requirements/station.txt requirements/display.txt requirements/display-rainbowhat.txt systemd/weather-web.service weatherctl detect-screen kiosk-browser; do
    [[ -f $SRC_DIR/$f ]] || die "Missing $f. Run install.sh from inside the extracted folder."
  done
  MODEL=$( { tr -d '\0' < /proc/device-tree/model; } 2>/dev/null || echo "unknown")
  command -v systemctl >/dev/null || die "systemd is required."
}

# ---------------------------------------------------------------------------
# Questions
# ---------------------------------------------------------------------------
ask_common() {
  bold "General"
  local units_def; units_def=$(old UNITS imperial)
  choose UNITS_CHOICE "Default units" "$([[ $units_def == metric ]] && echo 2 || echo 1)" \
    "Imperial (°F, mph)" "Metric (°C, m/s)"
  UNITS=$([[ $UNITS_CHOICE == 2 ]] && echo metric || echo imperial)
}

# The station's base topic. The Lite node sends to <base>/lite by itself, so a base
# ending in /lite (easy to carry over from a node's or a display's settings) would make
# the node's topic <base>/lite/lite and its readings would never arrive.
ask_base_topic() {
  local def; def=$(old MQTT_TOPIC weather/outdoor)
  while [[ $def == */lite ]]; do def=${def%/lite}; done
  while true; do
    ask MQTT_TOPIC "MQTT topic" "${def:-weather/outdoor}" "$RE_TOPIC" "Letters, digits, _ - and / only."
    [[ $MQTT_TOPIC != */lite ]] && break
    echo "    Use the base topic (e.g. weather/outdoor): the Lite node adds /lite itself."
  done
}

# Rough location of this network from its public IP (ipinfo.io), then the ground
# elevation there (Open-Meteo). Sets GEO_CITY (cleaned to fit RE_NAME) and GEO_ALT_M
# (whole metres); leaves them empty if anything fails.
lookup_location() {
  GEO_CITY="" GEO_ALT_M=""
  command -v curl >/dev/null 2>&1 && command -v python3 >/dev/null 2>&1 || return 0
  local geo lat lon city alt
  geo=$(curl -fsS --max-time 8 https://ipinfo.io/json 2>/dev/null | python3 -c '
import json, sys, unicodedata
d = json.load(sys.stdin)
lat, _, lon = str(d.get("loc", "")).partition(",")
city = unicodedata.normalize("NFKD", str(d.get("city", ""))).encode("ascii", "ignore").decode()
city = "".join(c for c in city if c.isalnum() or c in " ._()-").strip()[:50]
print(lat, lon, city, sep="\t")' 2>/dev/null) || return 0
  IFS=$'\t' read -r lat lon city <<< "$geo"
  [[ $lat =~ ^-?[0-9]+(\.[0-9]+)?$ && $lon =~ ^-?[0-9]+(\.[0-9]+)?$ ]] || return 0
  alt=$(curl -fsS --max-time 8 "https://api.open-meteo.com/v1/elevation?latitude=$lat&longitude=$lon" 2>/dev/null \
    | python3 -c 'import json, sys; print(round(json.load(sys.stdin)["elevation"][0]))' 2>/dev/null) || return 0
  [[ $alt =~ ^-?[0-9]+$ ]] || return 0
  GEO_CITY=$city GEO_ALT_M=$alt
}

ask_station() {
  bold "Sensors"
  if [[ ${LOCAL_DISPLAY:-0} == 1 ]]; then
    info "Readings come from the Lite node (Pico 2 W + BME688) over Wi-Fi."
    SENSOR_SOURCE=lite
  else
    choose SOURCE_CHOICE "Where are the sensors?" "$([[ $(old SENSOR_SOURCE local) == lite ]] && echo 2 || echo 1)" \
      "On this Pi (full station: BME688 + anemometer)" \
      "On a Lite node (Pico 2 W + BME688 over Wi-Fi; this computer runs the dashboard)"
    SENSOR_SOURCE=$([[ $SOURCE_CHOICE == 2 ]] && echo lite || echo local)
  fi

  bold "Station"
  local name_def alt_def
  name_def=$(old STATION_NAME)
  [[ $(old ROLE) == display ]] && name_def=""   # a display's "<host> display" isn't a station name
  alt_def=$(old ALTITUDE_M)
  GEO_CITY="" GEO_ALT_M=""
  if [[ -z $name_def || -z $alt_def || $alt_def == 0 ]]; then
    ask_yn GEO_YN "Suggest the name and altitude from this network's location? (sends its public IP to ipinfo.io, then the rough location to open-meteo.com)" y
    if [[ $GEO_YN == y ]]; then
      lookup_location
      if [[ -n $GEO_ALT_M ]]; then
        info "This network looks to be near ${GEO_CITY:-an unnamed place}, about $GEO_ALT_M m above sea level."
        info "That's a guess from the IP address and can be kilometres off: correct it if you know better."
      else
        warn "Couldn't look up the location (no internet, or the service didn't answer). Enter them yourself."
      fi
    fi
  fi
  [[ -z $name_def && -n $GEO_CITY ]] && name_def="$GEO_CITY weather"
  [[ -z $alt_def || ( $alt_def == 0 && -n $GEO_ALT_M ) ]] && alt_def=${GEO_ALT_M:-0}
  ask STATION_NAME "Station name (shown on the dashboard)" "${name_def:-$(hostname) weather}" "$RE_NAME" \
    "Letters, digits, spaces and . _ ( ) - only, up to 60."
  ask ALTITUDE_M "Altitude above sea level in metres (for sea-level pressure)" "$alt_def" "$RE_NUM"
  if [[ $SENSOR_SOURCE == lite ]]; then
    PUBLISH_INTERVAL=300   # set on the node itself (INTERVAL in its config.py)
  else
    while true; do
      ask PUBLISH_INTERVAL "Seconds between readings (10-3600)" "$(old PUBLISH_INTERVAL 60)" "$RE_INT"
      (( 10#$PUBLISH_INTERVAL >= 10 && 10#$PUBLISH_INTERVAL <= 3600 )) && break
      echo "    Must be between 10 and 3600."
    done
    ask_wind_vane
  fi
  ask RETENTION_DAYS "Days of history to keep" "$(old RETENTION_DAYS 730)" "$RE_INT"

  bold "MQTT (feeds the indoor display$([[ ${LOCAL_DISPLAY:-0} == 1 ]] && echo ' and receives the Lite node'))"
  if [[ $SENSOR_SOURCE == lite ]]; then
    info "The Lite node sends its readings to a secured MQTT broker installed on this computer."
    MQTT_MODE=1
  else
    choose MQTT_MODE "How should readings be published?" "1" \
      "Install a secured MQTT broker on this Pi (recommended if you don't have one)" \
      "Use an existing MQTT broker" \
      "Don't publish (dashboard only)"
  fi
  ask_base_topic
  MQTT_PASSWORD=""
  MQTT_CA_SRC=""
  case $MQTT_MODE in
    1) MQTT_HOST=127.0.0.1; MQTT_PORT=1883; MQTT_TLS=0; MQTT_USERNAME=station ;;
    2) ask_mqtt_client ;;
    3) MQTT_HOST=""; MQTT_PORT=8883; MQTT_TLS=1; MQTT_USERNAME="" ;;
  esac

  ask_web "Web dashboard" "Dashboard"

  COOLING=n
  if [[ $SENSOR_SOURCE == local ]]; then
    bold "Cooling (outdoor box)"
    ask_yn COOLING "Cap the CPU at 1.0 GHz and turn off Bluetooth (and Wi-Fi if on Ethernet)? Needs a reboot." y
  fi
}

# The web page's address on this host; 443 is HTTPS's own port, so it's left out.
web_url() {
  if [[ $WEB_PORT == 443 ]]; then printf 'https://%s' "$1"; else printf 'https://%s:%s' "$1" "$WEB_PORT"; fi
}

# Whether http:// (port 80) should lead to the HTTPS page: yes, unless HTTP_REDIRECT=0 is in
# weather.conf, the page is for this Pi only (a reverse proxy in front has port 80 itself),
# or HTTPS is on port 80.
redirect_wanted() {
  [[ $(old HTTP_REDIRECT 1) != 0 && ${WEB_BIND:-0.0.0.0} != 127.0.0.1 && ${WEB_PORT:-443} != 80 ]]
}

# The HTTPS web page: the dashboard on a station, the settings page on a display Pi.
ask_web() {
  local title=$1 what=$2
  bold "$title"
  ask WEB_PORT "HTTPS port" "$(old WEB_PORT 443)" "$RE_PORT"
  ask_yn WEB_ALL "Listen on all network interfaces? (n = this Pi only, for use behind a reverse proxy)" \
    "$([[ $(old WEB_BIND 0.0.0.0) == 127.0.0.1 ]] && echo n || echo y)"
  WEB_BIND=$([[ $WEB_ALL == y ]] && echo 0.0.0.0 || echo 127.0.0.1)
  if [[ -f $STATE_DIR/auth.json ]]; then
    ask_yn SET_WEB_PW "A ${what,,} login already exists. Replace it?" n
  else
    SET_WEB_PW=y
  fi
  if [[ $SET_WEB_PW == y ]]; then
    ask WEB_USER "$what username" admin "$RE_USER"
    ask_secret WEB_PASSWORD "$what password (12+ characters)" 12
  fi

  bold "HTTPS certificate"
  if [[ -f $TLS_DIR/server.crt ]]; then
    ask_yn TLS_REGEN "Keep the existing certificate?" y
    [[ $TLS_REGEN == y ]] && TLS_MODE=keep || TLS_MODE=""
  fi
  if [[ ${TLS_MODE:-} != keep ]]; then
    choose TLS_CHOICE "Certificate source" 1 \
      "Create a private certificate authority on this Pi (recommended for a home network)" \
      "Use my own certificate and key files"
    if [[ $TLS_CHOICE == 2 ]]; then
      TLS_MODE=own
      ask OWN_CERT "Path to certificate (PEM, full chain)" "" '^/.+'
      ask OWN_KEY "Path to private key (PEM)" "" '^/.+'
      [[ -r $OWN_CERT && -r $OWN_KEY ]] || die "Can't read the certificate or key."
    else
      TLS_MODE=ca
    fi
  fi

  bold "Firewall"
  local cidr; cidr=$(ip -4 route show scope link 2>/dev/null | awk '/proto kernel/{print $1; exit}' || true)
  ask_yn USE_UFW "Turn on the ufw firewall? (SSH stays open; ${what,,}$([[ $ROLE == station ]] && echo ' and MQTT') limited to your networks)" n
  if [[ $USE_UFW == y ]]; then
    ask LAN_CIDRS "Networks allowed in (comma-separated)" "${cidr:-192.168.1.0/24}" "$RE_CIDR"
  fi
}

ask_mqtt_client() {
  ask MQTT_HOST "Broker hostname or IP" "$(old MQTT_HOST)" "$RE_HOST"
  ask_yn TLS_YN "Use TLS (encrypted)?" "$([[ $(old MQTT_TLS 1) == 0 ]] && echo n || echo y)"
  MQTT_TLS=$([[ $TLS_YN == y ]] && echo 1 || echo 0)
  ask MQTT_PORT "Broker port" "$(old MQTT_PORT "$([[ $MQTT_TLS == 1 ]] && echo 8883 || echo 1883)")" "$RE_PORT"
  if [[ $MQTT_TLS == 1 ]]; then
    ask MQTT_CA_SRC "CA certificate file for the broker (blank = system trust store)" "" '^(/.+)?$'
    [[ -z $MQTT_CA_SRC || -r $MQTT_CA_SRC ]] || die "Can't read $MQTT_CA_SRC"
  else
    warn "Without TLS, the MQTT password and readings cross the network unencrypted."
  fi
  ask MQTT_USERNAME "MQTT username (blank for none)" "$(old MQTT_USERNAME)" '^([A-Za-z0-9._-]{1,64})?$'
  if [[ -n $MQTT_USERNAME ]]; then
    local keep=n
    if [[ -s $CONF_DIR/mqtt_password ]]; then ask_yn keep "Keep the saved MQTT password?" y; fi
    [[ $keep == y ]] || ask_secret MQTT_PASSWORD "MQTT password" 1
  fi
}

# Look for the screen (see detect-screen) so the menu can suggest it. Turns I2C on
# for now if it's off: a display role turns it on for good later anyway.
detect_screen() {
  DETECTED_TYPE="" DETECTED_OLED_ADDRESS="" DETECTED_NOTE="" DETECTED_I2C=0
  if [[ ! -e /dev/i2c-1 ]] && command -v dtparam >/dev/null; then
    dtparam i2c_arm=on >/dev/null 2>&1 && modprobe i2c-dev >/dev/null 2>&1 && sleep 1
  fi
  local k v
  while IFS='=' read -r k v; do
    case $k in
      DETECTED_TYPE) [[ $v =~ ^(rainbowhat|kiosk|inky|oled|waveshare213)$ ]] && DETECTED_TYPE=$v ;;
      DETECTED_OLED_ADDRESS) [[ $v =~ ^0x3[CD]$ ]] && DETECTED_OLED_ADDRESS=$v ;;
      DETECTED_NOTE) DETECTED_NOTE=$v ;;
      DETECTED_I2C) DETECTED_I2C=$v ;;
    esac
  done < <("$SRC_DIR/detect-screen" --env 2>/dev/null)
  if [[ -n $DETECTED_TYPE ]]; then
    info "Found: $DETECTED_NOTE (suggested below; a monitor plugged in just for set-up is found too)"
  elif [[ $DETECTED_I2C == 1 ]]; then
    info "No screen found (a Display HAT Mini can't be detected; choose it below)."
  else
    info "Couldn't check for HATs or an OLED (I2C is off); choose the screen below."
  fi
}

# Which indoor screen. Sets DISPLAY_TYPE (rainbowhat|kiosk|inky|oled|lcd), and for an
# OLED its chip and address, for the kiosk the desktop user that shows it.
ask_display_type() {
  bold "Indoor screen"
  detect_screen
  local types=(rainbowhat kiosk inky oled lcd waveshare213) def=1 i want
  want=${DETECTED_TYPE:-$(old DISPLAY_TYPE rainbowhat)}
  for i in "${!types[@]}"; do [[ ${types[$i]} == "$want" ]] && def=$((i + 1)); done
  choose DTYPE_CHOICE "Which screen is on this Pi?" "$def" \
    "Pimoroni Rainbow HAT (4 characters, 7 LEDs, buzzer)" \
    "Touchscreen or HDMI monitor (e.g. Raspberry Pi Touch Display 2): full-screen page; needs Raspberry Pi OS with desktop" \
    "Pimoroni Inky e-paper (wHAT, pHAT or Impression; found automatically)" \
    "Small OLED, 128x64 I2C (SSD1306 or SH1106)" \
    "Pimoroni Display HAT Mini (2-inch colour LCD)" \
    "Waveshare 2.13inch Touch e-Paper HAT, V3 or V4 (250x122, touch)"
  DISPLAY_TYPE=${types[$((DTYPE_CHOICE - 1))]}
  OLED_DRIVER=$(old OLED_DRIVER ssd1306)
  OLED_ADDRESS=${DETECTED_OLED_ADDRESS:-$(old OLED_ADDRESS 0x3C)}
  if [[ $DISPLAY_TYPE == oled ]]; then
    choose OLED_CHOICE "OLED chip (most 0.96-inch boards are SSD1306, most 1.3-inch SH1106)" \
      "$([[ $OLED_DRIVER == sh1106 ]] && echo 2 || echo 1)" "SSD1306" "SH1106"
    OLED_DRIVER=$([[ $OLED_CHOICE == 2 ]] && echo sh1106 || echo ssd1306)
    choose OLED_ADDR_CHOICE "OLED I2C address (sudo i2cdetect -y 1 shows 3c or 3d)" \
      "$([[ ${OLED_ADDRESS,,} == 0x3d ]] && echo 2 || echo 1)" "0x3C" "0x3D"
    OLED_ADDRESS=$([[ $OLED_ADDR_CHOICE == 2 ]] && echo 0x3D || echo 0x3C)
  fi
  KIOSK_USER=$(old KIOSK_USER "${SUDO_USER:-pi}")
  if [[ $DISPLAY_TYPE == kiosk ]]; then
    info "The page opens full screen in Chromium when this desktop user logs in."
    ask KIOSK_USER "Desktop user" "$KIOSK_USER" '^[a-z_][a-z0-9_-]{0,31}$'
    id "$KIOSK_USER" >/dev/null 2>&1 || die "There's no user called $KIOSK_USER on this Pi."
  fi
}

ask_display_alerts() {
  if [[ ${DISPLAY_TYPE:-rainbowhat} != rainbowhat ]]; then   # no buzzer: quiet hours only
    GUST_ALERT_MPH=$(old GUST_ALERT_MPH 40); FROST_ALERT_F=$(old FROST_ALERT_F 32)
    bold "Night schedule"
    ask QUIET_START "Quiet hours start (24-hour time, such as 22 or 22:30)" "$(old QUIET_START 22)" "$RE_CLOCK" "Use a time from 0:00 to 23:59."
    ask QUIET_END "Quiet hours end (such as 7 or 7:30)" "$(old QUIET_END 7)" "$RE_CLOCK" "Use a time from 0:00 to 23:59."
    return
  fi
  bold "Display alerts"
  if [[ ${SENSOR_SOURCE:-local} == lite ]]; then
    GUST_ALERT_MPH=$(old GUST_ALERT_MPH 40)   # no wind sensor on a Lite station
  else
    ask GUST_ALERT_MPH "Beep when gusts reach (mph)" "$(old GUST_ALERT_MPH 40)" "$RE_NUM"
  fi
  ask FROST_ALERT_F "Beep at or below (°F)" "$(old FROST_ALERT_F 32)" "$RE_NUM"
  ask QUIET_START "Quiet hours start (24-hour time, such as 22 or 22:30)" "$(old QUIET_START 22)" "$RE_CLOCK" "Use a time from 0:00 to 23:59."
  ask QUIET_END "Quiet hours end (such as 7 or 7:30)" "$(old QUIET_END 7)" "$RE_CLOCK" "Use a time from 0:00 to 23:59."
}

ask_display() {
  ask_display_type
  ask_display_alerts
  echo
  info "This Pi gets a small web page for the display's settings (brightness, the"
  info "night schedule, alerts). It needs its own login."
  ask_web "Display settings page" "Settings page"
  bold "MQTT broker (usually the outdoor station)"
  echo "  If the station runs the built-in broker, use its hostname, port 8883, TLS on,"
  echo "  the CA file copied from the station (/etc/weather/tls/ca.crt), and the"
  echo "  'display' username and password the station installer printed."
  ask_base_topic
  MQTT_PASSWORD=""; MQTT_CA_SRC=""
  ask_mqtt_client
}

# ---------------------------------------------------------------------------
# Install steps
# ---------------------------------------------------------------------------
apt_install() {
  step "Installing system packages"
  export DEBIAN_FRONTEND=noninteractive
  local apt=(apt-get -y -o Dpkg::Progress-Fancy=0 -o Dpkg::Use-Pty=0)
  local pkgs=(python3-venv python3-pip openssl i2c-tools)
  [[ $ROLE == display || ${LOCAL_DISPLAY:-0} == 1 ]] && pkgs+=(python3-smbus)
  [[ ${MQTT_MODE:-} == 1 ]] && pkgs+=(mosquitto mosquitto-clients)
  [[ ${USE_UFW:-n} == y ]] && pkgs+=(ufw)
  info "Refreshing the package lists..."
  run "${apt[@]}" update
  info "Installing: ${pkgs[*]}"
  run "${apt[@]}" install "${pkgs[@]}"
  if [[ $ROLE == display || ${LOCAL_DISPLAY:-0} == 1 ]]; then
    local dpk=()
    case ${DISPLAY_TYPE:-rainbowhat} in
      rainbowhat|lcd) ;;
      inky) dpk=(python3-spidev python3-numpy python3-pil python3-dev fonts-dejavu-core) ;;
      oled) dpk=(python3-pil fonts-dejavu-core) ;;
      kiosk) dpk=(libnss3-tools curl) ;;
    esac
    [[ ${DISPLAY_TYPE:-rainbowhat} == lcd ]] && dpk=(python3-spidev python3-numpy python3-pil fonts-dejavu-core)
    [[ ${DISPLAY_TYPE:-rainbowhat} == waveshare213 ]] && dpk=(python3-spidev python3-pil fonts-dejavu-core)
    if [[ ${DISPLAY_TYPE:-rainbowhat} =~ ^(rainbowhat|lcd|waveshare213)$ ]]; then
      # rpi-lgpio first: the original RPi.GPIO can't watch pins on newer kernels (Bookworm,
      # Trixie), so the touch pads failed with "Failed to add edge detection". It's a
      # drop-in replacement (same 'import RPi.GPIO') and replaces python3-rpi.gpio.
      info "Installing the GPIO library (rpi-lgpio)..."
      run "${apt[@]}" install python3-rpi-lgpio \
        || run "${apt[@]}" install python3-rpi.gpio \
        || die "Couldn't install a GPIO library (python3-rpi-lgpio or python3-rpi.gpio)."
    fi
    if (( ${#dpk[@]} )); then
      info "Installing for the screen: ${dpk[*]}"
      run "${apt[@]}" install "${dpk[@]}"
    fi
    if [[ ${DISPLAY_TYPE:-} == inky ]]; then
      run "${apt[@]}" install python3-libgpiod || true   # v2 on Trixie; pip builds it otherwise
    fi
    if [[ ${DISPLAY_TYPE:-} == kiosk ]]; then
      info "Installing Chromium for the full-screen page..."
      run "${apt[@]}" install chromium || run "${apt[@]}" install chromium-browser \
        || die "Couldn't install Chromium (chromium or chromium-browser)."
    fi
  fi
}

enable_i2c() {
  if command -v raspi-config >/dev/null; then
    info "Turning on I2C"
    raspi-config nonint do_i2c 0 || warn "Couldn't enable I2C automatically; use raspi-config."
  else
    warn "raspi-config not found; make sure I2C is enabled."
  fi
  set_spi_for_screen
}

# SPI: on for the screens that use it (Inky, Display HAT Mini, Waveshare e-paper), and
# OFF for the Rainbow HAT, whose LEDs are driven on GPIO 8, 10 and 11: SPI's own pins,
# which the SPI driver holds while it's on (with rpi-lgpio the LEDs then fail with
# "GPIO not allocated"). Other screens leave SPI as it is. Takes effect after a reboot.
set_spi_for_screen() {
  [[ $ROLE == display || ${LOCAL_DISPLAY:-0} == 1 ]] || return 0
  command -v raspi-config >/dev/null || return 0
  local want
  case ${DISPLAY_TYPE:-rainbowhat} in
    rainbowhat) want=1 ;;                 # raspi-config: 1 = off
    inky|lcd|waveshare213) want=0 ;;      # 0 = on
    *) return 0 ;;
  esac
  [[ $(raspi-config nonint get_spi 2>/dev/null) == "$want" ]] && return 0
  if [[ $want == 1 ]]; then
    info "Turning SPI off: the Rainbow HAT's LEDs use its pins (GPIO 8, 10 and 11)"
  else
    info "Turning on SPI (for the screen)"
  fi
  if raspi-config nonint do_spi "$want"; then
    SPI_REBOOT=y
  else
    warn "Couldn't change SPI automatically; use sudo raspi-config (Interface Options, SPI)."
  fi
}

# Wi-Fi power saving makes a Pi (a Pi Zero especially) drop off the network for minutes
# at a time: pings and SSH fail and the display or the Lite node can't reach the broker.
# Turn it off for good on any Pi with Wi-Fi. No reconnect, so an SSH session survives.
wifi_powersave_off() {
  [[ -d /sys/class/net/wlan0 ]] || return 0
  if command -v nmcli >/dev/null && systemctl is-active --quiet NetworkManager; then
    info "Turning off Wi-Fi power saving (it makes the Pi drop off the network)"
    install -d -m 0755 /etc/NetworkManager/conf.d
    printf '# Pi Weather Station: keep Wi-Fi awake (power saving drops the Pi off the network)\n[connection]\nwifi.powersave = 2\n' \
      > /etc/NetworkManager/conf.d/weather-wifi-powersave-off.conf
    nmcli general reload conf >/dev/null 2>&1 || true
    # a connection's own setting overrides the default: set it on each Wi-Fi connection
    local c t
    while IFS=: read -r c t; do
      [[ $t == 802-11-wireless ]] && nmcli connection modify "$c" 802-11-wireless.powersave 2 >/dev/null 2>&1 || true
    done < <(nmcli -t -f NAME,TYPE connection show 2>/dev/null)
  else
    warn "NetworkManager not found: turning Wi-Fi power saving off until the next reboot only."
  fi
  command -v iw >/dev/null && iw dev wlan0 set power_save off 2>/dev/null || true   # now, without a reconnect
}

create_user() {
  info "Service account '$SVC_USER' and folders $STATE_DIR, $CONF_DIR"
  if ! id "$SVC_USER" >/dev/null 2>&1; then
    useradd --system --home-dir "$STATE_DIR" --no-create-home --shell /usr/sbin/nologin "$SVC_USER"
  fi
  local g
  for g in i2c gpio spi; do
    getent group "$g" >/dev/null && usermod -aG "$g" "$SVC_USER"
  done
  install -d -m 0750 -o "$SVC_USER" -g "$SVC_USER" "$STATE_DIR"
  install -d -m 0750 -o root -g "$SVC_USER" "$CONF_DIR"
}

# True if pip put the original RPi.GPIO inside the venv itself (not apt's, which the
# venv also sees): that copy would be imported ahead of apt's rpi-lgpio.
venv_has_pip_gpio() {
  "$VENV/bin/python" - <<'PY'
import importlib.metadata as m, sys
try:
    d = m.distribution("RPi.GPIO")
except m.PackageNotFoundError:
    sys.exit(1)
sys.exit(0 if str(d.locate_file("")).startswith(sys.prefix) else 1)
PY
}

install_app() {
  step "Installing the application (Python packages)"
  info "Copying the software to $APP_DIR"
  install -d -m 0755 -o root -g root "$APP_DIR"
  : > "$APP_DIR/.incomplete"      # removed by install_done: lets an update be tried again
  # 'weatherctl reconfigure' runs the kept copy in $APP_DIR/installer, which is about
  # to be replaced: copy it aside first so there's still something to install from.
  local stage=""
  if [[ $(realpath -m "$SRC_DIR") == "$(realpath -m "$APP_DIR/installer")" ]]; then
    stage=$(mktemp -d)
    cp -R "$SRC_DIR/." "$stage/"
    SRC_DIR=$stage
  fi
  rm -rf "$APP_DIR/src" "$APP_DIR/installer"
  install -d -m 0755 "$APP_DIR/src" "$APP_DIR/installer"
  cp -R "$SRC_DIR/src" "$SRC_DIR/pyproject.toml" "$SRC_DIR/README.md" "$SRC_DIR/LICENSE" "$APP_DIR/src/"
  # Keep a copy of the installer for 'weatherctl reconfigure'.
  cp -R "$SRC_DIR/." "$APP_DIR/installer/"
  if [[ -n $stage ]]; then   # the rest of the install reads from the fresh copy
    SRC_DIR="$APP_DIR/installer"
    rm -rf "$stage"
  fi
  chown -R root:root "$APP_DIR"
  chmod -R go-w "$APP_DIR"

  local reqs=(-r "$SRC_DIR/requirements/$ROLE.txt") site=()
  if [[ $ROLE == display || ${LOCAL_DISPLAY:-0} == 1 ]]; then
    site=(--system-site-packages)    # smbus and RPi.GPIO come from apt
    [[ $ROLE == station ]] && reqs+=(-r "$SRC_DIR/requirements/display.txt")
    # A venv made earlier for a station alone can't see the apt packages: rebuild it.
    if [[ -f $VENV/pyvenv.cfg ]] && ! grep -qi '^include-system-site-packages *= *true' "$VENV/pyvenv.cfg"; then
      rm -rf "$VENV"
    fi
  fi
  if [[ ! -x $VENV/bin/python ]]; then
    info "Creating the Python environment in $VENV"
    run python3 -m venv "${site[@]}" "$VENV"
  fi
  local pip=("$VENV/bin/pip" install --disable-pip-version-check --no-cache-dir --progress-bar off)
  info "Updating pip..."
  run "${pip[@]}" --upgrade pip
  info "Installing the Python libraries (the slowest part on a Pi Zero)..."
  run "${pip[@]}" "${reqs[@]}"
  if [[ $ROLE == display || ${LOCAL_DISPLAY:-0} == 1 ]]; then
    # The Rainbow HAT library without its RPi.GPIO dependency (apt provides it), and
    # take out a pip-installed RPi.GPIO left by earlier versions: in the venv it comes
    # before apt's rpi-lgpio and breaks the touch pads on newer kernels.
    run "${pip[@]}" --no-deps -r "$SRC_DIR/requirements/display-rainbowhat.txt"
    if venv_has_pip_gpio; then
      info "Removing the old RPi.GPIO from the Python environment (apt's rpi-lgpio replaces it)"
      run "$VENV/bin/pip" uninstall --disable-pip-version-check -y RPi.GPIO
    fi
    case ${DISPLAY_TYPE:-rainbowhat} in
      inky|oled)
        info "Installing the ${DISPLAY_TYPE} screen driver..."
        run "${pip[@]}" -r "$SRC_DIR/requirements/display-$DISPLAY_TYPE.txt" ;;
      lcd)
        info "Installing the Display HAT Mini driver..."
        run "${pip[@]}" --no-deps -r "$SRC_DIR/requirements/display-lcd.txt" ;;
    esac
  fi
  info "Installing Pi Weather Station $APP_VERSION..."
  run "${pip[@]}" --no-deps "$APP_DIR/src"
  install -m 0755 "$SRC_DIR/weatherctl" /usr/local/sbin/weatherctl
  chmod 0755 "$APP_DIR/installer/detect-screen" "$APP_DIR/installer/kiosk-browser"
}

write_config() {
  local tmp; tmp=$(mktemp)
  {
    echo "# Pi Weather Station settings. Edit with: sudo weatherctl reconfigure"
    echo "# Secrets are not stored here (see /etc/weather/mqtt_password)."
    echo "ROLE=$ROLE"
    echo "UNITS=$UNITS"
    echo "MQTT_HOST=$MQTT_HOST"
    echo "MQTT_PORT=$MQTT_PORT"
    echo "MQTT_TLS=$MQTT_TLS"
    echo "MQTT_CA_FILE=${MQTT_CA_FILE:-}"
    echo "MQTT_USERNAME=$MQTT_USERNAME"
    echo "MQTT_TOPIC=$MQTT_TOPIC"
    if [[ $ROLE == station ]]; then
      echo "MQTT_MODE=$MQTT_MODE"
      echo "SENSOR_SOURCE=$SENSOR_SOURCE"
      echo "STATION_NAME=$STATION_NAME"
      echo "ALTITUDE_M=$ALTITUDE_M"
      echo "PUBLISH_INTERVAL=$PUBLISH_INTERVAL"
      if [[ $SENSOR_SOURCE == local ]]; then
        echo "WIND_VANE_CHANNEL=${WIND_VANE_CHANNEL:--1}"
        echo "WIND_VANE_TYPE=${WIND_VANE_TYPE:-resistor}"
        echo "WIND_VANE_PULLUP=${WIND_VANE_PULLUP:-10000}"
        echo "WIND_VANE_SUPPLY_V=${WIND_VANE_SUPPLY_V:-3.3}"
        echo "WIND_VANE_OFFSET=${WIND_VANE_OFFSET:-0}"
      fi
      echo "RETENTION_DAYS=$RETENTION_DAYS"
      echo "DB_PATH=$STATE_DIR/weather.db"
      echo "STATE_DIR=$STATE_DIR"
      echo "WEB_BIND=$WEB_BIND"
      echo "WEB_PORT=$WEB_PORT"
      echo "HTTP_REDIRECT=$(old HTTP_REDIRECT 1)"
      echo "UPDATE_CHECK=$(old UPDATE_CHECK 1)"
      echo "SESSION_HOURS=12"
      echo "LOCAL_DISPLAY=${LOCAL_DISPLAY:-0}"
    fi
    if [[ $ROLE == display ]]; then   # the settings page
      echo "STATION_NAME=$(hostname -s) display"
      echo "STATE_DIR=$STATE_DIR"
      echo "WEB_BIND=$WEB_BIND"
      echo "WEB_PORT=$WEB_PORT"
      echo "HTTP_REDIRECT=$(old HTTP_REDIRECT 1)"
      echo "UPDATE_CHECK=$(old UPDATE_CHECK 1)"
      echo "SESSION_HOURS=12"
    fi
    if [[ $ROLE == display || ${LOCAL_DISPLAY:-0} == 1 ]]; then
      echo "DISPLAY_TYPE=${DISPLAY_TYPE:-rainbowhat}"
      echo "OLED_DRIVER=${OLED_DRIVER:-ssd1306}"
      echo "OLED_ADDRESS=${OLED_ADDRESS:-0x3C}"
      echo "DISPLAY_FLIP=$(old DISPLAY_FLIP 0)"
      [[ ${DISPLAY_TYPE:-} == kiosk ]] && echo "KIOSK_USER=$KIOSK_USER"
      echo "# Starting values; the web page's Display settings take over once saved."
      echo "GUST_ALERT_MPH=$GUST_ALERT_MPH"
      echo "FROST_ALERT_F=$FROST_ALERT_F"
      echo "QUIET_START=$QUIET_START"
      echo "QUIET_END=$QUIET_END"
    fi
  } > "$tmp"
  install -m 0640 -o root -g "$SVC_USER" "$tmp" "$CONF"
  rm -f "$tmp"
  if [[ $ROLE == display ]]; then
    # The connection just typed here wins over one saved on the settings page.
    local f had=0
    for f in display_connection.json display_ca.crt display_mqtt_password; do
      [[ -e $STATE_DIR/$f ]] && { rm -f "$STATE_DIR/$f"; had=1; }
    done
    (( had )) && info "Cleared the station connection saved on the settings page (using the answers above)"
  fi

  if [[ $ROLE == station ]]; then
    # Export settings (made with 'weatherctl exports'); created empty the first time.
    [[ -f $CONF_DIR/exports.conf ]] || printf '# Edit with: sudo weatherctl exports\n' > "$CONF_DIR/exports.conf"
    chown root:"$SVC_USER" "$CONF_DIR/exports.conf"; chmod 0640 "$CONF_DIR/exports.conf"
    [[ -f $CONF_DIR/exports.secrets ]] || ( umask 077; : > "$CONF_DIR/exports.secrets" )
    chown root:root "$CONF_DIR/exports.secrets"; chmod 0600 "$CONF_DIR/exports.secrets"
  fi
  # weather-web.service loads this credential, so the display's settings page needs one too.
  [[ -s $CONF_DIR/metrics_token ]] || ( umask 077; openssl rand -hex 32 > "$CONF_DIR/metrics_token" )
  chown root:root "$CONF_DIR/metrics_token"; chmod 0600 "$CONF_DIR/metrics_token"

  # MQTT password: root-only; systemd passes it to the service as a credential.
  if [[ -n ${MQTT_PASSWORD:-} || ! -f $CONF_DIR/mqtt_password ]]; then
    ( umask 077; printf '%s' "${MQTT_PASSWORD:-}" > "$CONF_DIR/mqtt_password" )
  fi
  chown root:root "$CONF_DIR/mqtt_password"; chmod 0600 "$CONF_DIR/mqtt_password"
}

copy_mqtt_ca() {
  MQTT_CA_FILE=""
  if [[ -n ${MQTT_CA_SRC:-} ]]; then
    install -d -m 0755 "$TLS_DIR"
    install -m 0644 -o root -g root "$MQTT_CA_SRC" "$TLS_DIR/mqtt-ca.crt"
    MQTT_CA_FILE="$TLS_DIR/mqtt-ca.crt"
  elif [[ ${MQTT_TLS:-0} == 1 && -f $TLS_DIR/mqtt-ca.crt && $(old MQTT_CA_FILE) == "$TLS_DIR/mqtt-ca.crt" ]]; then
    MQTT_CA_FILE="$TLS_DIR/mqtt-ca.crt"
  fi
}

make_certs() {
  step "Certificates"
  install -d -m 0755 -o root -g root "$TLS_DIR"
  case $TLS_MODE in
    keep) info "Keeping the existing certificate"; return 0 ;;
    own)
      info "Installing your certificate and key"
      install -m 0644 -o root -g root "$OWN_CERT" "$TLS_DIR/server.crt"
      install -m 0600 -o root -g root "$OWN_KEY" "$TLS_DIR/server.key"
      return 0 ;;
  esac
  info "Creating a private certificate authority and this Pi's HTTPS certificate"
  local host; host=$(hostname -s)
  if [[ ! -f $TLS_DIR/ca.key ]]; then
    ( umask 077
      openssl ecparam -name prime256v1 -genkey -noout -out "$TLS_DIR/ca.key"
      openssl req -x509 -new -key "$TLS_DIR/ca.key" -sha256 -days 3650 \
        -subj "/CN=Weather Station Local CA ($host)" \
        -addext "basicConstraints=critical,CA:TRUE,pathlen:0" \
        -addext "keyUsage=critical,keyCertSign,cRLSign" \
        -out "$TLS_DIR/ca.crt" )
    chmod 0644 "$TLS_DIR/ca.crt"
  fi
  /usr/local/sbin/weatherctl renew-cert --quiet
}

setup_broker() {
  [[ ${MQTT_MODE:-} == 1 ]] || return 0
  step "Configuring the MQTT broker"
  local regen=y
  if [[ -s /etc/mosquitto/weather.passwd && -s $CONF_DIR/mqtt_password ]]; then
    if [[ ${SENSOR_SOURCE:-local} == lite && ! -s $CONF_DIR/lite_password ]]; then
      info "Adding a login for the Lite node, so all MQTT passwords are renewed."
    else
      ask_yn regen "Create new MQTT passwords? (a separate indoor display will need its new one)" n
    fi
  fi
  # The Lite node is usually outdoors and can only get a new password by having its
  # setup file uploaded again, so by default it keeps the one it has.
  local new_lite=y
  if [[ $regen == y && ${SENSOR_SOURCE:-local} == lite && -s $CONF_DIR/lite_password ]]; then
    ask_yn new_lite "Also a new password for the Lite node? (it then needs a new pico-setup.json uploaded)" n
  fi
  if [[ $regen == y ]]; then
    local st_pw dp_pw lt_pw ha_line
    st_pw=$(openssl rand -base64 24 | tr -d '/+=')
    dp_pw=$(openssl rand -base64 24 | tr -d '/+=')
    MQTT_PASSWORD=$st_pw
    DISPLAY_MQTT_PASSWORD=$dp_pw
    # A Home Assistant login made with 'weatherctl exports' is kept (it's already hashed).
    ha_line=$(grep '^homeassistant:' /etc/mosquitto/weather.passwd 2>/dev/null || true)
    ( umask 077
      printf 'station:%s\ndisplay:%s\n' "$st_pw" "$dp_pw" > /etc/mosquitto/weather.passwd
      if [[ ${SENSOR_SOURCE:-local} == lite ]]; then
        if [[ $new_lite == y ]]; then
          lt_pw=$(openssl rand -base64 24 | tr -d '/+=')
          printf '%s' "$lt_pw" > "$CONF_DIR/lite_password"
        else
          lt_pw=$(cat "$CONF_DIR/lite_password")
        fi
        printf 'lite:%s\n' "$lt_pw" >> /etc/mosquitto/weather.passwd
      else
        rm -f "$CONF_DIR/lite_password"
      fi )
    # mosquitto_passwd (run as root) warns about a file root doesn't own outright.
    chown root:root /etc/mosquitto/weather.passwd
    chmod 0600 /etc/mosquitto/weather.passwd
    mosquitto_passwd -U /etc/mosquitto/weather.passwd   # hash in place
    if [[ -n $ha_line ]]; then printf '%s\n' "$ha_line" >> /etc/mosquitto/weather.passwd; fi
    [[ $new_lite == y ]] || info "The Lite node keeps its password: nothing to change on it."
  fi
  write_acl
  # The broker reads both files as the mosquitto user, and warns unless it owns them.
  chown mosquitto:mosquitto /etc/mosquitto/weather.passwd /etc/mosquitto/weather.acl
  chmod 0640 /etc/mosquitto/weather.passwd /etc/mosquitto/weather.acl
  install -d -m 0750 -o mosquitto -g mosquitto /etc/mosquitto/certs
  install -m 0644 -o mosquitto -g mosquitto "$TLS_DIR/server.crt" /etc/mosquitto/certs/weather-server.crt
  install -m 0600 -o mosquitto -g mosquitto "$TLS_DIR/server.key" /etc/mosquitto/certs/weather-server.key
  install -m 0644 "$SRC_DIR/mosquitto/weather.conf" /etc/mosquitto/conf.d/weather.conf
  systemctl enable mosquitto >/dev/null 2>&1
  systemctl restart mosquitto
}

# The broker's permissions: who may send and read which topics. Written by a fresh
# install and by --upgrade (so new topics reach existing stations).
write_acl() {
  cat > /etc/mosquitto/weather.acl <<EOF
user station
topic write ${MQTT_TOPIC}
topic write ${MQTT_TOPIC}/status
topic write ${MQTT_TOPIC}/forecast
topic readwrite ${MQTT_TOPIC}/location
topic write homeassistant/#
topic read ${MQTT_TOPIC}/lite
topic read ${MQTT_TOPIC}/indoor
topic read ${MQTT_TOPIC}/pico-ota/upload/+
topic read ${MQTT_TOPIC}/pico-ota/upload-config/+
topic write ${MQTT_TOPIC}/pico-ota/ack/+
topic write ${MQTT_TOPIC}/pico-ota/status
$([[ ${LOCAL_DISPLAY:-0} == 1 ]] && printf '%s\n' "# The indoor display on this Pi reads (and sends its indoor readings) with the station's login." \
  "topic read ${MQTT_TOPIC}" "topic read ${MQTT_TOPIC}/status" "topic read ${MQTT_TOPIC}/forecast" \
  "topic read ${MQTT_TOPIC}/pico-ota/status" "topic write ${MQTT_TOPIC}/indoor")

# The Lite sensor node may only send raw readings (unused without one).
user lite
topic write ${MQTT_TOPIC}/lite

# The indoor display reads the readings and sends its Rainbow HAT's indoor readings.
user display
topic read ${MQTT_TOPIC}
topic read ${MQTT_TOPIC}/status
topic read ${MQTT_TOPIC}/forecast
topic readwrite ${MQTT_TOPIC}/location
topic write ${MQTT_TOPIC}/indoor
topic write ${MQTT_TOPIC}/pico-ota/upload/+
topic write ${MQTT_TOPIC}/pico-ota/upload-config/+
topic read ${MQTT_TOPIC}/pico-ota/ack/+
topic read ${MQTT_TOPIC}/pico-ota/status

# Only used if a 'homeassistant' login is created with 'weatherctl exports'.
user homeassistant
topic read ${MQTT_TOPIC}
topic read ${MQTT_TOPIC}/status
topic read ${MQTT_TOPIC}/forecast
topic read ${MQTT_TOPIC}/indoor
topic readwrite homeassistant/#
EOF
  chown mosquitto:mosquitto /etc/mosquitto/weather.acl   # the broker warns unless it owns it
  chmod 0640 /etc/mosquitto/weather.acl
}

setup_firewall() {
  [[ ${USE_UFW:-n} == y ]] || return 0
  step "Configuring the firewall"
  ufw default deny incoming >/dev/null
  ufw default allow outgoing >/dev/null
  ufw allow OpenSSH >/dev/null
  local c
  IFS=',' read -r -a nets <<< "$LAN_CIDRS"
  for c in "${nets[@]}"; do
    ufw allow from "$c" to any port "$WEB_PORT" proto tcp >/dev/null
    [[ ${MQTT_MODE:-} == 1 ]] && ufw allow from "$c" to any port 8883 proto tcp >/dev/null
    # A Lite station's publisher serves Pico firmware updates over HTTP on 8080
    [[ $ROLE == station && ${SENSOR_SOURCE:-local} == lite ]] \
      && ufw allow from "$c" to any port 8080 proto tcp >/dev/null
  done
  ufw --force enable >/dev/null
}

# Upgrades from before firmware updates: open 8080 to the networks that may already reach MQTT.
open_pico_ota_port() {
  [[ $ROLE == station && ${SENSOR_SOURCE:-local} == lite ]] || return 0
  command -v ufw >/dev/null 2>&1 || return 0
  [[ $(ufw status 2>/dev/null) == "Status: active"* ]] || return 0
  local src
  while read -r src; do
    ufw allow from "$src" to any port 8080 proto tcp >/dev/null && info "Firewall: Pico updates (port 8080) allowed from $src"
  done < <(ufw status 2>/dev/null | awk '$1 == "8883/tcp" && $2 == "ALLOW" {print $3}' | sort -u)
}

# http:// to https://. systemd holds port 80 and starts the small redirect program when
# a browser connects. Another program may have port 80 already: leave it alone.
setup_redirect() {
  local by
  systemctl disable --now weather-redirect.socket >/dev/null 2>&1 || true
  systemctl stop weather-redirect.service >/dev/null 2>&1 || true   # it may have the old port
  install -m 0644 "$SRC_DIR/systemd/weather-redirect.socket" "$SRC_DIR/systemd/weather-redirect.service" \
    /etc/systemd/system/
  systemctl daemon-reload
  redirect_wanted || return 0
  # Ask for the state: "enable --now" can report success when the port was taken.
  systemctl enable --now weather-redirect.socket >/dev/null 2>&1 || true
  if systemctl is-active --quiet weather-redirect.socket; then
    info "http:// addresses (port 80) lead to the HTTPS page"
  else
    systemctl disable weather-redirect.socket >/dev/null 2>&1 || true
    systemctl reset-failed weather-redirect.socket >/dev/null 2>&1 || true
    by=$(ss -H -ltnp 'sport = :80' 2>/dev/null | grep -o '"[^"]*"' | head -n1 | tr -d '"' || true)
    warn "Port 80 is used by ${by:-another program}, so http:// won't lead to the page. Use $(web_url "$(hostname -s).local")"
  fi
}

# With the firewall on, let the networks that may reach the HTTPS page reach port 80 too.
# Only while the redirect has that port, so no other program's page is opened up.
open_redirect_port() {
  command -v ufw >/dev/null 2>&1 || return 0
  [[ $(ufw status 2>/dev/null) == "Status: active"* ]] || return 0
  systemctl is-active --quiet weather-redirect.socket || return 0
  local src
  while read -r src; do
    ufw allow from "$src" to any port 80 proto tcp >/dev/null && info "Firewall: http redirect (port 80) allowed from $src"
  done < <(ufw status 2>/dev/null | awk -v p="$WEB_PORT/tcp" \
    '$1 == p && $2 == "ALLOW" {print ($3 == "Anywhere" ? "any" : $3)}' | sort -u)
}

setup_cooling() {
  [[ ${COOLING:-n} == y ]] || return 0
  local cfg=/boot/firmware/config.txt
  [[ -f $cfg ]] || cfg=/boot/config.txt
  [[ -f $cfg ]] || { warn "config.txt not found; skipping cooling tweaks."; return 0; }
  sed -i '/^# weather-station BEGIN$/,/^# weather-station END$/d' "$cfg"
  {
    echo "# weather-station BEGIN"
    echo "arm_freq=1000"
    echo "dtoverlay=disable-bt"
    if [[ $(ip -4 route show default 2>/dev/null) == *' dev eth'* ]]; then
      echo "dtoverlay=disable-wifi"
    fi
    echo "# weather-station END"
  } >> "$cfg"
  NEEDS_REBOOT=y
  if ! [[ $(ip -4 route show default 2>/dev/null) == *' dev eth'* ]]; then
    warn "Wi-Fi left on because this Pi isn't using Ethernet for its default route."
  fi
}

# Touchscreen / HDMI: Chromium opens this Pi's /kiosk page full screen when the desktop
# user logs in. The page needs no login from the Pi itself. The browser is told to
# trust this Pi's own CA (in that user's certificate store), so no warning appears.
setup_kiosk() {
  [[ ${DISPLAY_TYPE:-} == kiosk && ( $ROLE == display || ${LOCAL_DISPLAY:-0} == 1 ) ]] || return 0
  step "Setting up the full-screen page"
  local home; home=$(getent passwd "$KIOSK_USER" | cut -d: -f6)
  [[ -n $home && -d $home ]] || { warn "No home folder for $KIOSK_USER: skipping the kiosk set-up."; return 0; }
  if ! command -v labwc >/dev/null && ! command -v wayfire >/dev/null; then
    warn "No desktop found (labwc or wayfire). The touchscreen/HDMI page needs Raspberry Pi"
    warn "OS with desktop. The page is ready at $(web_url localhost)/kiosk; open it full"
    warn "screen in any browser, or install the desktop and run: sudo ./install.sh --upgrade"
    return 0
  fi
  command -v chromium >/dev/null || command -v chromium-browser >/dev/null \
    || { warn "Chromium isn't installed: skipping the kiosk set-up."; return 0; }
  local url; url="$(web_url localhost)/kiosk"
  # trust this Pi's CA for that user (Chromium on Linux reads ~/.pki/nssdb)
  if [[ -s $TLS_DIR/ca.crt ]]; then
    if sudo -u "$KIOSK_USER" -H bash -c '
      set -e; d="$HOME/.pki/nssdb"; mkdir -p "$d"
      [[ -f $d/cert9.db ]] || certutil -d "sql:$d" -N --empty-password
      certutil -d "sql:$d" -D -n "Pi Weather Station CA" 2>/dev/null || true
      certutil -d "sql:$d" -A -n "Pi Weather Station CA" -t "C,," -i "$1"' _ "$TLS_DIR/ca.crt"; then
      info "Chromium trusts this Pi's certificate for $KIOSK_USER"
    else
      warn "Couldn't add the certificate to $KIOSK_USER's browser; the page may show a warning."
    fi
  fi
  local cmd="$APP_DIR/installer/kiosk-browser $url"
  # labwc (Raspberry Pi OS from late 2024): ~/.config/labwc/autostart
  local auto="$home/.config/labwc/autostart"
  sudo -u "$KIOSK_USER" mkdir -p "$(dirname "$auto")"
  sudo -u "$KIOSK_USER" touch "$auto"
  sed -i '/# >>> weather kiosk >>>/,/# <<< weather kiosk <<</d' "$auto"
  printf '# >>> weather kiosk >>>\n%s &\n# <<< weather kiosk <<<\n' "$cmd" >> "$auto"
  chown "$KIOSK_USER:" "$auto"        # sed -i leaves a new file owned by root
  # wayfire (older Bookworm desktops): [autostart] in ~/.config/wayfire.ini
  local wf="$home/.config/wayfire.ini"
  if [[ -f $wf ]]; then
    sed -i '/^weather_kiosk *=/d' "$wf"
    grep -q '^\[autostart\]' "$wf" || printf '\n[autostart]\n' >> "$wf"
    sed -i "/^\[autostart\]/a weather_kiosk = $cmd" "$wf"
    chown "$KIOSK_USER:" "$wf"
  fi
  info "Chromium opens $url full screen when $KIOSK_USER logs in"
  if command -v raspi-config >/dev/null; then
    if raspi-config nonint do_boot_behaviour B4; then
      info "Desktop logs in by itself at boot"
    else
      warn "Couldn't turn on desktop auto-login; use raspi-config (System, Boot / Auto login)."
    fi
    if raspi-config nonint do_blanking 1; then info "Screen blanking off"; fi
  fi
}

install_units() {
  step "Starting services"
  local u units=()
  if [[ $ROLE == station ]]; then
    # Same services for the full and Lite builds: weather-publisher reads SENSOR_SOURCE.
    units=(weather-publisher weather-web weather-uploader weather-forecast)
    if [[ ${LOCAL_DISPLAY:-0} == 1 ]]; then
      units+=(weather-display)
    elif [[ -f /etc/systemd/system/weather-display.service ]]; then
      systemctl disable --now weather-display >/dev/null 2>&1 || true   # no longer drives a display
      rm -f /etc/systemd/system/weather-display.service
    fi
    # The service file asks for the i2c group; a Lite station on a VM may not have it.
    getent group i2c >/dev/null || groupadd --system i2c
    # Early Lite installs had a separate receiver service.
    if [[ -f /etc/systemd/system/weather-lite.service ]]; then
      systemctl disable --now weather-lite >/dev/null 2>&1 || true
      rm -f /etc/systemd/system/weather-lite.service
    fi
  else
    units=(weather-display weather-web)   # the Rainbow HAT and its settings page
  fi
  for u in "${units[@]}"; do
    install -m 0644 "$SRC_DIR/systemd/$u.service" "/etc/systemd/system/$u.service"
  done
  if [[ $ROLE == station ]]; then  # started by 'weatherctl exports' when a NAS is set up
    install -m 0644 "$SRC_DIR/systemd/weather-nas-export.service" "$SRC_DIR/systemd/weather-nas-export.timer" \
      /etc/systemd/system/
  fi
  # The web service may not bind privileged ports. A port below 1024 (e.g. 443) gets
  # just that one capability, through a drop-in; any other port removes it again.
  local dropin=/etc/systemd/system/weather-web.service.d/low-port.conf
  if (( 10#$WEB_PORT < 1024 )); then
    info "Port $WEB_PORT is below 1024: letting weather-web bind it (CAP_NET_BIND_SERVICE only)"
    install -d -m 0755 "$(dirname "$dropin")"
    printf '[Service]\nAmbientCapabilities=CAP_NET_BIND_SERVICE\nCapabilityBoundingSet=CAP_NET_BIND_SERVICE\n' > "$dropin"
  else
    rm -f "$dropin"
  fi
  # A Lite station's web page offers the Pico's setup file, which holds the Pico's MQTT
  # password: systemd hands weather-web a private copy of that root-only file.
  dropin=/etc/systemd/system/weather-web.service.d/lite-setup.conf
  if [[ $ROLE == station && ${SENSOR_SOURCE:-local} == lite && -s $CONF_DIR/lite_password ]]; then
    install -d -m 0755 "$(dirname "$dropin")"
    printf '[Service]\nLoadCredential=lite_password:%s/lite_password\n' "$CONF_DIR" > "$dropin"
  else
    rm -f "$dropin"
  fi
  # Updates requested on the web page (both roles). Only the watcher is (re)started:
  # weather-update.service itself may be what's running this upgrade.
  install -m 0644 "$SRC_DIR/systemd/weather-update.service" "$SRC_DIR/systemd/weather-update.path" \
    /etc/systemd/system/
  # The local certificate lasts 825 days; this renews it before it runs out.
  install -m 0644 "$SRC_DIR/systemd/weather-cert.service" "$SRC_DIR/systemd/weather-cert.timer" \
    /etc/systemd/system/
  systemctl daemon-reload
  systemctl enable --now weather-cert.timer >/dev/null 2>&1 || true
  systemctl enable weather-update.path >/dev/null 2>&1
  systemctl restart weather-update.path
  for u in "${units[@]}"; do
    systemctl enable "$u" >/dev/null 2>&1
    systemctl restart "$u"
    info "$u: $(systemctl is-active "$u" 2>/dev/null || true)"
  done
  setup_redirect
  if [[ " ${units[*]} " == *" weather-web "* ]]; then
    sleep 5
    if ! systemctl is-active --quiet weather-web; then
      warn "The web page (weather-web) didn't start. Its last messages:"
      journalctl -u weather-web -n 15 --no-pager 2>/dev/null | sed 's/^/    /' || true
    fi
  fi
}

# Everything is in place: weatherctl update may call this version installed.
install_done() { rm -f "$APP_DIR/.incomplete"; }

set_web_password() {
  [[ ${SET_WEB_PW:-n} == y ]] || return 0
  # Password goes through stdin, never on a command line.
  printf '%s\n' "$WEB_PASSWORD" | runuser -u "$SVC_USER" -- \
    env STATE_DIR="$STATE_DIR" "$VENV/bin/weather-admin" set-password "$WEB_USER" >/dev/null
  unset WEB_PASSWORD
}

# Save what the Lite node needs (its MQTT lines and ca.py) in the installing user's
# home, ready to copy onto the Pico, instead of leaving two commands to run by hand.
write_lite_node_files() {
  local user=${SUDO_USER:-root} home dir
  home=$(getent passwd "$user" | cut -d: -f6)
  dir=${home:-/root}/lite-node
  if ! install -d -m 0700 -o "$user" "$dir" \
     || ! /usr/local/sbin/weatherctl lite > "$dir/mqtt-settings.txt" 2>/dev/null \
     || ! /usr/local/sbin/weatherctl lite-ca > "$dir/ca.py" 2>/dev/null; then
    info "Put these in the node's config.py (see docs/lite/README.md):"
    info "  sudo weatherctl lite      prints the settings, including the password"
    info "  sudo weatherctl lite-ca   prints ca.py to copy onto the node"
    return 0
  fi
  chown "$user" "$dir/mqtt-settings.txt" "$dir/ca.py"
  chmod 0600 "$dir/mqtt-settings.txt"
  info "To set up the Pico: on the dashboard open Settings -> Pico, download pico-setup.json,"
  info "and upload it on the Pico's own page (Upload, then Restart)."
  info "(By hand instead: $dir has ca.py and mqtt-settings.txt, its config.py lines.)"
  local ip; ip=$(hostname -I 2>/dev/null | awk '{print $1}')
  info "The setup file gives the Pico this Pi's full DNS name if your router has one, and its IP"
  info "(${ip:-?}) as a fallback. Reserving that IP in your router (DHCP reservation) is still safest."
}

summary() {
  step_done
  local total=$((SECONDS - INSTALL_START))
  info "Total install time: $((total / 60))m $((total % 60))s. Full output: $LOG"
  echo
  bold "Done. Pi Weather Station $APP_VERSION ($ROLE$([[ ${LOCAL_DISPLAY:-0} == 1 ]] && echo ' + display')) is installed."
  if [[ $ROLE == station ]]; then
    local ip; ip=$(hostname -I 2>/dev/null | awk '{print $1}')
    info "Dashboard:  $(web_url "$(hostname -s).local")  or  $(web_url "${ip:-<pi-ip>}")"
    if [[ -f $TLS_DIR/ca.crt && $TLS_MODE != own ]]; then
      info "To avoid browser warnings, import this CA into your computer's trust store:"
      info "  $TLS_DIR/ca.crt   (fingerprint below)"
      openssl x509 -in "$TLS_DIR/ca.crt" -noout -fingerprint -sha256 | sed 's/^/    /'
    fi
    if [[ ${LOCAL_DISPLAY:-0} == 1 ]]; then
      info "Rainbow HAT:  showing this station's readings (sudo weatherctl logs display)"
    fi
    if [[ ${MQTT_MODE:-} == 1 && ${LOCAL_DISPLAY:-0} == 0 ]]; then
      echo
      bold "Indoor display settings (shown once; store them in your password manager)"
      info "Broker:    $(hostname -s).local  port 8883, TLS on"
      info "CA file:   copy $TLS_DIR/ca.crt to the display Pi"
      info "Username:  display"
      if [[ -n ${DISPLAY_MQTT_PASSWORD:-} ]]; then info "Password:  $DISPLAY_MQTT_PASSWORD"
      else info "Password:  unchanged"; fi
    fi
    if [[ ${SENSOR_SOURCE:-local} == lite ]]; then
      echo
      bold "Lite node"
      write_lite_node_files
    fi
  fi
  if [[ $ROLE == display ]]; then
    local dip; dip=$(hostname -I 2>/dev/null | awk '{print $1}')
    info "Display settings:  $(web_url "$(hostname -s).local")  or  $(web_url "${dip:-<pi-ip>}")"
    if [[ -f $TLS_DIR/ca.crt && $TLS_MODE != own ]]; then
      info "To avoid browser warnings, import $TLS_DIR/ca.crt (this Pi's own CA) into your trust store."
    fi
  fi
  info "Manage it with: sudo weatherctl status | logs | passwd | backup | exports | reconfigure"
  [[ ${NEEDS_REBOOT:-n} == y ]] && warn "Reboot to apply the CPU and radio changes: sudo reboot"
  [[ ${SPI_REBOOT:-n} == y ]] && warn "Reboot to apply the SPI change for the screen: sudo reboot"
  echo
}

# ---------------------------------------------------------------------------
# --upgrade: install this version's code, Python libraries and services over an existing
# install, asking nothing. Settings (weather.conf), passwords, certificates, the broker,
# firewall, boot config and data are left exactly as they are.
upgrade() {
  preflight
  load_old_config
  ROLE=$(old ROLE)
  [[ $ROLE == station || $ROLE == display ]] \
    || die "Nothing to upgrade: no install found ($CONF). Run: sudo ./install.sh"
  LOCAL_DISPLAY=$(old LOCAL_DISPLAY 0)
  MQTT_MODE=$(old MQTT_MODE)
  SENSOR_SOURCE=$(old SENSOR_SOURCE local)
  WEB_PORT=$(old WEB_PORT 8443)       # an existing install keeps its port
  WEB_BIND=$(old WEB_BIND 0.0.0.0)
  DISPLAY_TYPE=$(old DISPLAY_TYPE rainbowhat)
  KIOSK_USER=$(old KIOSK_USER "${SUDO_USER:-pi}")
  local from
  from=$(cat "$APP_DIR/installer/VERSION" 2>/dev/null || echo unknown)
  echo
  bold "Pi Weather Station upgrade: $from -> $APP_VERSION"
  info "Detected: $MODEL, role $ROLE$([[ $LOCAL_DISPLAY == 1 ]] && echo ' (Lite, with the display)')"
  info "Keeping your settings, passwords, certificates and data."
  STEPS=3
  [[ $DISPLAY_TYPE == kiosk && ( $ROLE == display || $LOCAL_DISPLAY == 1 ) ]] && STEPS=4
  INSTALL_START=$SECONDS
  : >"$LOG"; chmod 0600 "$LOG"
  echo "Pi Weather Station upgrade $from -> $APP_VERSION, $(date '+%F %T'), $MODEL, role $ROLE" >>"$LOG"
  [[ $(uname -m) == armv6l ]] && warn "On a Pi Zero W / WH this takes 10-30 minutes; lines will keep scrolling."
  apt_install         # also picks up any package a new version needs
  wifi_powersave_off
  create_user         # makes sure the folders and groups are right
  install_app
  install_units
  set_spi_for_screen   # earlier versions turned SPI on for the Rainbow HAT too
  if [[ -f /etc/mosquitto/weather.acl ]]; then   # this Pi runs the broker: new topics
    MQTT_TOPIC=$(old MQTT_TOPIC weather/outdoor)
    write_acl
    systemctl restart mosquitto && info "Broker permissions updated"
  fi
  open_pico_ota_port
  open_redirect_port
  setup_kiosk
  install_done
  local mins=$(( (SECONDS - INSTALL_START + 30) / 60 ))
  echo
  bold "Upgraded to $APP_VERSION in about $mins min."
  info "Check it with: sudo weatherctl status    Logs: sudo weatherctl logs"
  info "Change settings with: sudo weatherctl reconfigure"
  [[ ${SPI_REBOOT:-n} == y ]] && warn "Reboot to apply the SPI change for the screen: sudo reboot"
  return 0
}

main() {
  case ${1-} in
    -h|--help) sed -n '2,14p' "$0"; exit 0 ;;
    --upgrade) upgrade; exit 0 ;;
    --reconfigure|"") ;;
    *) die "Unknown option: $1" ;;
  esac
  preflight
  load_old_config
  echo
  bold "Pi Weather Station $APP_VERSION installer"
  info "Detected: $MODEL"
  echo
  local role_def=1
  [[ $(old ROLE) == display || ( -z $(old ROLE) && $MODEL == *Zero* ) ]] && role_def=2
  [[ $(old LOCAL_DISPLAY 0) == 1 ]] && role_def=3
  choose ROLE_CHOICE "What is this Pi?" "$role_def" \
    "Full station: sensors on this Pi + web dashboard (or the dashboard for a Lite node)" \
    "Indoor display (Rainbow HAT, touchscreen/HDMI, e-paper, OLED or LCD), showing a station's readings" \
    "Lite station, all on this Pi: receives the Lite node, runs the dashboard and drives an indoor display"
  ROLE=$([[ $ROLE_CHOICE == 2 ]] && echo display || echo station)
  LOCAL_DISPLAY=$([[ $ROLE_CHOICE == 3 ]] && echo 1 || echo 0)

  ask_common
  if [[ $ROLE == station ]]; then ask_station; else ask_display; fi
  [[ $LOCAL_DISPLAY == 1 ]] && { ask_display_type; ask_display_alerts; }
  SETUP_EXPORTS=n SETUP_FORECAST=n
  if [[ $ROLE == station ]]; then
    echo
    bold "Forecast"
    info "The dashboard always shows a barometer-based forecast. It can also show the"
    info "National Weather Service forecast and official warnings (US only, free)."
    ask_yn SETUP_FORECAST "Set up the NWS forecast after installing? (or later: sudo weatherctl forecast)" y
    echo
    bold "Exports"
    info "Readings can also go to a NAS, Weather Underground, PWSweather, Windy, WOW, CWOP,"
    info "openSenseMap, InfluxDB, Prometheus, Home Assistant, Uptime Kuma or a webhook."
    ask_yn SETUP_EXPORTS "Set any of these up after installing? (or later: sudo weatherctl exports)" n
  fi

  echo
  ask_yn GO "Install now?" y
  [[ $GO == y ]] || die "Cancelled."

  # Steps that will run: packages, application, certificates, services, plus the broker
  # and firewall when chosen.
  STEPS=4
  [[ $ROLE == station && ${MQTT_MODE:-} == 1 ]] && STEPS=$((STEPS + 1))
  [[ ${USE_UFW:-n} == y ]] && STEPS=$((STEPS + 1))
  [[ ${DISPLAY_TYPE:-} == kiosk && ( $ROLE == display || ${LOCAL_DISPLAY:-0} == 1 ) ]] && STEPS=$((STEPS + 1))
  INSTALL_START=$SECONDS
  : >"$LOG"; chmod 0600 "$LOG"
  echo "Pi Weather Station $APP_VERSION install, $(date '+%F %T'), $MODEL, role $ROLE" >>"$LOG"
  echo
  info "Installing in $STEPS steps. Each command's output is shown below and saved to $LOG."
  case $(uname -m) in
    armv6l) warn "This is a Pi Zero W / WH (single core): installing takes about 20-40 minutes. Lines will keep scrolling; that's normal." ;;
    *) [[ $MODEL == *Zero* ]] && info "On a Pi Zero 2 W this takes about 10-15 minutes." ;;
  esac

  apt_install
  # I2C for the sensors (full station) or the Rainbow HAT (display); a Lite-only station needs neither.
  [[ $ROLE == station && ${SENSOR_SOURCE:-local} == lite && $LOCAL_DISPLAY == 0 ]] || enable_i2c
  wifi_powersave_off
  create_user
  install_app
  make_certs          # HTTPS for the dashboard, or the display's settings page
  if [[ $ROLE == station ]]; then
    setup_broker
    setup_cooling
  fi
  setup_firewall
  copy_mqtt_ca
  write_config
  set_web_password
  install_units
  open_redirect_port
  setup_kiosk
  install_done
  summary
  # Optional extras after the install: a problem here mustn't report the install as failed.
  if [[ $SETUP_FORECAST == y ]] && ! "$SRC_DIR/exports.sh" forecast; then
    warn "The forecast setup didn't finish (the install itself is done). Try again: sudo weatherctl forecast"
  fi
  if [[ $SETUP_EXPORTS == y ]] && ! "$SRC_DIR/exports.sh"; then
    warn "The exports setup didn't finish (the install itself is done). Try again: sudo weatherctl exports"
  fi
}

main "$@"
