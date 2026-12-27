#!/usr/bin/env bash
# Set up where the station's readings are sent: a NAS, weather networks
# (Weather Underground, PWSweather, Windy, WOW, CWOP, openSenseMap) and
# home-lab tools (InfluxDB, Prometheus, Home Assistant, Uptime Kuma, webhooks).
#
#   sudo weatherctl exports           # menu
#   sudo weatherctl exports status    # what's on and how it's going
#   sudo weatherctl exports test      # send the latest reading everywhere now
#   sudo weatherctl forecast          # NWS forecast and warnings location
#
# Settings: /etc/weather/exports.conf  (root:weather 0640, no secrets)
# Secrets:  /etc/weather/exports.secrets, /etc/weather/metrics_token,
#           /etc/weather/nas-smb.cred  (root 0600; services get private copies)
set -Eeuo pipefail
umask 077

CONF_DIR=/etc/weather
MAIN_CONF=$CONF_DIR/weather.conf
XCONF=$CONF_DIR/exports.conf
SECRETS=$CONF_DIR/exports.secrets
METRICS_TOKEN=$CONF_DIR/metrics_token
SMB_CRED=$CONF_DIR/nas-smb.cred
VENV=/opt/weather/venv
SVC_USER=weather
NAS_MOUNT=/mnt/weathernas
MOUNT_UNIT=mnt-weathernas

bold() { printf '\033[1m%s\033[0m\n' "$*"; }
info() { printf '  %s\n' "$*"; }
warn() { printf '\033[33mWARNING:\033[0m %s\n' "$*" >&2; }
die()  { printf '\033[31mERROR:\033[0m %s\n' "$*" >&2; exit 1; }

# ask VAR "Question" "default" "regex" "hint"   (VAR may be an array element, e.g. X[KEY])
ask() {
  local __var=$1 q=$2 def=${3-} re=${4-.*} hint=${5-} ans
  while true; do
    if [[ -n $def ]]; then read -r -p "  $q [$def]: " ans || exit 1; ans=${ans:-$def}
    else read -r -p "  $q: " ans || exit 1; fi
    if [[ $ans =~ $re ]]; then printf -v "$__var" '%s' "$ans"; return; fi
    echo "    Invalid value.${hint:+ $hint}"
  done
}
ask_yn() {
  local __var=$1 q=$2 def=$3 ans
  while true; do
    read -r -p "  $q [$([[ $def == y ]] && echo Y/n || echo y/N)]: " ans || exit 1
    ans=${ans:-$def}
    case ${ans,,} in y|yes) printf -v "$__var" y; return ;; n|no) printf -v "$__var" n; return ;; esac
  done
}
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

RE_ID='^[A-Za-z0-9_.-]{1,64}$'
RE_HOST='^[A-Za-z0-9]([A-Za-z0-9.-]{0,252})$'
RE_URL='^https?://[A-Za-z0-9._~:/?#@!&()*+,;=%-]{3,490}$'
RE_HTTPS='^https://[A-Za-z0-9._~:/?#@!&()*+,;=%-]{3,490}$'
RE_NUM='^-?[0-9]{1,3}(\.[0-9]{1,8})?$'
RE_INT='^[0-9]{1,6}$'
RE_HEX24='^([0-9a-fA-F]{24})?$'
RE_KEY='^[^[:space:]]{1,512}$'

declare -A X=() S=()
load() {
  local k v
  if [[ -f $XCONF ]]; then
    # if/fi, not &&: a comment on the last line would make the loop (and load) fail.
    while IFS='=' read -r k v; do if [[ $k =~ ^[A-Z][A-Z0-9_]*$ ]]; then X[$k]=$v; fi; done < "$XCONF"
  fi
  if [[ -f $SECRETS ]]; then
    # if/fi, not &&: a comment on the last line would make the loop (and load) fail.
    while IFS='=' read -r k v; do if [[ $k =~ ^[A-Z][A-Z0-9_]*$ ]]; then S[$k]=$v; fi; done < "$SECRETS"
  fi
}
x() { printf '%s' "${X[$1]-${2-}}"; }
on() { [[ ${X[$1]-0} == 1 ]]; }
yn() { on "$1" && echo y || echo n; }
conf() { sed -n "s/^$1=//p" "$MAIN_CONF" 2>/dev/null || true; }

save() {
  local tmp k
  tmp=$(mktemp)
  {
    echo "# Pi Weather Station exports. Edit with: sudo weatherctl exports"
    echo "# Keys and passwords are in $SECRETS (root only), not here."
    for k in $(printf '%s\n' "${!X[@]}" | sort); do printf '%s=%s\n' "$k" "${X[$k]}"; done
  } > "$tmp"
  install -m 0640 -o root -g "$SVC_USER" "$tmp" "$XCONF"
  {
    echo "# Pi Weather Station export secrets. Root only; edit with: sudo weatherctl exports"
    for k in $(printf '%s\n' "${!S[@]}" | sort); do printf '%s=%s\n' "$k" "${S[$k]}"; done
  } > "$tmp"
  install -m 0600 -o root -g root "$tmp" "$SECRETS"
  rm -f "$tmp"
}

# ask_key KEY "label": hidden entry; keeps the saved value if there is one.
ask_key() {
  local key=$1 label=$2 keep a
  if [[ -n ${S[$key]-} ]]; then
    ask_yn keep "Keep the saved $label?" y
    [[ $keep == y ]] && return
  fi
  while true; do
    read -r -s -p "  $label (hidden): " a || exit 1; echo
    [[ $a =~ $RE_KEY ]] && { S[$key]=$a; return; }
    echo "    Paste the value with no spaces."
  done
}
ask_interval() {
  local key=$1 def=$2 min=$3 v
  while true; do
    ask v "Seconds between uploads (minimum $min)" "$(x "$key" "$def")" "$RE_INT"
    (( 10#$v >= min )) && { X[$key]=$((10#$v)); return; }
    echo "    Must be at least $min."
  done
}
disable() { X[$1]=0; }

# ---------------------------------------------------------------------------
# Targets
# ---------------------------------------------------------------------------
cfg_wu() {
  local en; ask_yn en "Send readings to Weather Underground?" "$(yn WU_ENABLED)"
  [[ $en == y ]] || { disable WU_ENABLED; return; }
  info "Register the station at wunderground.com (My Devices > Add New Device > Other)."
  ask "X[WU_STATION_ID]" "Station ID (e.g. KILSPRIN12)" "$(x WU_STATION_ID)" "$RE_ID"
  ask_key WU_KEY "station key"
  ask_interval WU_INTERVAL 60 30
  X[WU_ENABLED]=1
}
cfg_pws() {
  local en; ask_yn en "Send readings to PWSweather?" "$(yn PWS_ENABLED)"
  [[ $en == y ]] || { disable PWS_ENABLED; return; }
  info "Add the station at pwsweather.com; the API key is on the station's page."
  ask "X[PWS_STATION_ID]" "Station ID" "$(x PWS_STATION_ID)" "$RE_ID"
  ask_key PWS_KEY "API key"
  ask_interval PWS_INTERVAL 300 60
  X[PWS_ENABLED]=1
}
cfg_windy() {
  local en; ask_yn en "Send readings to Windy?" "$(yn WINDY_ENABLED)"
  [[ $en == y ]] || { disable WINDY_ENABLED; return; }
  info "Create the station at stations.windy.com; the ID and password are under Connection."
  ask "X[WINDY_STATION_ID]" "Station ID" "$(x WINDY_STATION_ID)" "$RE_ID"
  ask_key WINDY_PASSWORD "station password"
  ask_interval WINDY_INTERVAL 300 300
  X[WINDY_ENABLED]=1
}
cfg_wow() {
  local en; ask_yn en "Send readings to WOW (Weather Observations Website)?" "$(yn WOW_ENABLED)"
  [[ $en == y ]] || { disable WOW_ENABLED; return; }
  info "The UK Met Office WOW is being replaced by WOW-BE: register at wow.meteo.be."
  ask "X[WOW_SITE_ID]" "Site ID" "$(x WOW_SITE_ID)" "$RE_ID"
  ask_key WOW_KEY "authentication key"
  ask "X[WOW_URL]" "Upload URL" "$(x WOW_URL https://wow.meteo.be/api/v2/send)" "$RE_HTTPS" "Must start with https://"
  ask_interval WOW_INTERVAL 300 300
  X[WOW_ENABLED]=1
}
cfg_cwop() {
  local en; ask_yn en "Send readings to CWOP (feeds NOAA)?" "$(yn CWOP_ENABLED)"
  [[ $en == y ]] || { disable CWOP_ENABLED; return; }
  info "Sign up at wxqa.com for a station ID (like FW1234), or use your ham callsign."
  ask "X[CWOP_CALLSIGN]" "Station ID or callsign" "$(x CWOP_CALLSIGN)" '^[A-Za-z0-9]{3,6}(-[A-Za-z0-9]{1,2})?$'
  X[CWOP_CALLSIGN]=${X[CWOP_CALLSIGN]^^}
  ask "X[CWOP_LAT]" "Latitude in decimal degrees (e.g. 39.7392)" "$(x CWOP_LAT "$(x STATION_LAT)")" "$RE_NUM"
  ask "X[CWOP_LON]" "Longitude in decimal degrees, west is negative (e.g. -104.9903)" "$(x CWOP_LON "$(x STATION_LON)")" "$RE_NUM"
  if [[ ${X[CWOP_CALLSIGN]} =~ ^[A-Z]W[0-9] ]]; then
    S[CWOP_PASSCODE]=-1
  else
    info "Licensed hams: enter your APRS-IS passcode, or -1."
    ask "S[CWOP_PASSCODE]" "APRS-IS passcode" "${S[CWOP_PASSCODE]:--1}" '^-?[0-9]{1,6}$'
  fi
  ask_interval CWOP_INTERVAL 600 300
  X[CWOP_ENABLED]=1
}
cfg_osem() {
  local en f; ask_yn en "Send readings to openSenseMap?" "$(yn OSEM_ENABLED)"
  [[ $en == y ]] || { disable OSEM_ENABLED; return; }
  info "Create a senseBox at opensensemap.org with the sensors you want, then copy their IDs."
  ask "X[OSEM_BOX_ID]" "senseBox ID (24 hex characters)" "$(x OSEM_BOX_ID)" '^[0-9a-fA-F]{24}$'
  info "Sensor IDs (leave blank to skip a measurement):"
  for f in TEMP HUMIDITY PRESSURE WIND GUST GAS; do
    ask "X[OSEM_SENSOR_$f]" "  ${f,,} sensor ID" "$(x "OSEM_SENSOR_$f")" "$RE_HEX24"
  done
  local tok; ask_yn tok "Does the box use an access token?" "$([[ -n ${S[OSEM_TOKEN]-} ]] && echo y || echo n)"
  if [[ $tok == y ]]; then ask_key OSEM_TOKEN "access token"; else unset 'S[OSEM_TOKEN]'; fi
  ask_interval OSEM_INTERVAL 300 60
  X[OSEM_ENABLED]=1
}
cfg_influx() {
  local en; ask_yn en "Write readings to InfluxDB 2.x?" "$(yn INFLUX_ENABLED)"
  [[ $en == y ]] || { disable INFLUX_ENABLED; return; }
  ask "X[INFLUX_URL]" "InfluxDB URL (e.g. https://influx.lan:8086)" "$(x INFLUX_URL)" "$RE_URL"
  [[ ${X[INFLUX_URL]} == http://* ]] && warn "Plain http sends the token unencrypted; prefer https on a LAN you don't fully trust."
  ask "X[INFLUX_ORG]" "Organisation" "$(x INFLUX_ORG)" '^[^[:space:]&$`"\\]{1,64}$'
  ask "X[INFLUX_BUCKET]" "Bucket" "$(x INFLUX_BUCKET weather)" '^[^[:space:]&$`"\\]{1,64}$'
  ask "X[INFLUX_MEASUREMENT]" "Measurement name" "$(x INFLUX_MEASUREMENT weather)" "$RE_ID"
  ask "X[INFLUX_CA_FILE]" "CA certificate file for a private CA (blank = system CAs)" "$(x INFLUX_CA_FILE)" '^(/[A-Za-z0-9._/-]{1,200})?$'
  info "Create a token with write access to that bucket only."
  ask_key INFLUX_TOKEN "API token"
  ask_interval INFLUX_INTERVAL 60 10
  X[INFLUX_ENABLED]=1
}
cfg_prometheus() {
  local en new
  ask_yn en "Serve Prometheus metrics at /metrics on the dashboard?" "$(yn METRICS_ENABLED)"
  [[ $en == y ]] || { disable METRICS_ENABLED; return; }
  new=n
  if [[ -s $METRICS_TOKEN ]]; then ask_yn new "Make a new bearer token? (the old one stops working)" n; fi
  if [[ $new == y || ! -s $METRICS_TOKEN ]]; then new_metrics_token; fi
  X[METRICS_ENABLED]=1
  echo
  info "Add this to prometheus.yml (copy the CA from /etc/weather/tls/ca.crt):"
  cat <<EOF
    - job_name: weather
      scheme: https
      authorization: { credentials: "$(cat "$METRICS_TOKEN")" }
      tls_config: { ca_file: /etc/prometheus/weather-ca.crt }
      static_configs: [{ targets: ["$(hostname -s).local:$(conf WEB_PORT)"] }]
EOF
  echo
}
new_metrics_token() {
  ( umask 077; openssl rand -hex 32 > "$METRICS_TOKEN" )
  chown root:root "$METRICS_TOKEN"; chmod 0600 "$METRICS_TOKEN"
}
cfg_ha() {
  local en; ask_yn en "Publish Home Assistant MQTT discovery (sensors appear automatically)?" "$(yn HA_DISCOVERY)"
  [[ $en == y ]] || { disable HA_DISCOVERY; return; }
  [[ $(conf MQTT_MODE) == 3 ]] && { warn "MQTT is off on this station. Turn it on with 'sudo weatherctl reconfigure' first."; disable HA_DISCOVERY; return; }
  ask "X[HA_DISCOVERY_PREFIX]" "Discovery prefix" "$(x HA_DISCOVERY_PREFIX homeassistant)" '^[A-Za-z0-9_-]{1,64}$'
  X[HA_DISCOVERY]=1
  if [[ $(conf MQTT_MODE) == 1 ]]; then
    local mk; ask_yn mk "Create (or reset) a 'homeassistant' login on this station's MQTT broker?" "$(grep -q '^homeassistant:' /etc/mosquitto/weather.passwd 2>/dev/null && echo n || echo y)"
    if [[ $mk == y ]]; then
      local pw; pw=$(openssl rand -base64 24 | tr -d '/+=')
      add_broker_user homeassistant "$pw"
      echo
      bold "Home Assistant MQTT settings (shown once; store them in your password manager)"
      info "Broker: $(hostname -s).local  port 8883  (TLS, CA = /etc/weather/tls/ca.crt)"
      info "Username: homeassistant"
      info "Password: $pw"
      echo
    fi
  fi
}
add_broker_user() {
  local user=$1 pw=$2 one all
  [[ -f /etc/mosquitto/weather.passwd ]] || die "The station's MQTT broker isn't set up."
  one=$(mktemp); all=$(mktemp)
  printf '%s:%s\n' "$user" "$pw" > "$one"
  mosquitto_passwd -U "$one"
  grep -v "^$user:" /etc/mosquitto/weather.passwd > "$all" || true
  cat "$one" >> "$all"
  install -m 0640 -o mosquitto -g mosquitto "$all" /etc/mosquitto/weather.passwd
  rm -f "$one" "$all"
  systemctl restart mosquitto
}
cfg_kuma() {
  local en; ask_yn en "Send a heartbeat to an Uptime Kuma push monitor?" "$(yn KUMA_ENABLED)"
  [[ $en == y ]] || { disable KUMA_ENABLED; return; }
  info "In Uptime Kuma add a monitor of type 'Push' and copy its push URL."
  if [[ -n ${S[KUMA_PUSH_URL]-} ]]; then
    local keep; ask_yn keep "Keep the saved push URL?" y
    [[ $keep == y ]] || ask "S[KUMA_PUSH_URL]" "Push URL" "" "$RE_URL"
  else
    ask "S[KUMA_PUSH_URL]" "Push URL" "" "$RE_URL"
  fi
  ask_interval KUMA_INTERVAL 60 20
  ask "X[KUMA_STALE_SECONDS]" "Report 'down' when the newest reading is older than (seconds)" "$(x KUMA_STALE_SECONDS 600)" "$RE_INT"
  X[KUMA_ENABLED]=1
}
cfg_webhook() {
  local en; ask_yn en "POST each reading as JSON to a webhook (Node-RED, n8n, ...)?" "$(yn WEBHOOK_ENABLED)"
  [[ $en == y ]] || { disable WEBHOOK_ENABLED; return; }
  ask "X[WEBHOOK_URL]" "Webhook URL" "$(x WEBHOOK_URL)" "$RE_URL"
  ask "X[WEBHOOK_CA_FILE]" "CA certificate file for a private CA (blank = system CAs)" "$(x WEBHOOK_CA_FILE)" '^(/[A-Za-z0-9._/-]{1,200})?$'
  if [[ -z ${S[WEBHOOK_SECRET]-} ]]; then
    S[WEBHOOK_SECRET]=$(openssl rand -hex 32)
    info "Signing secret (verify X-Weather-Signature = HMAC-SHA256 of '<X-Weather-Timestamp>.<body>'):"
    info "  ${S[WEBHOOK_SECRET]}"
  else
    local keep; ask_yn keep "Keep the saved signing secret?" y
    if [[ $keep == n ]]; then S[WEBHOOK_SECRET]=$(openssl rand -hex 32); info "New secret: ${S[WEBHOOK_SECRET]}"; fi
  fi
  ask_interval WEBHOOK_INTERVAL 60 10
  X[WEBHOOK_ENABLED]=1
}

# ---------------------------------------------------------------------------
# Forecast (National Weather Service)
# ---------------------------------------------------------------------------
# Whether a location was set on the web page: it comes before the one asked for here.
web_location() {
  grep -Eq '"lat": -?[0-9]' "${WEATHER_STATE:-/var/lib/weather}/location.json" 2>/dev/null
}

cfg_forecast() {
  local en
  info "The NWS forecast and alerts are free and need no account, but cover the US only."
  ask_yn en "Show the National Weather Service forecast and warnings?" "$([[ -n ${X[FORECAST_NWS]-} ]] && yn FORECAST_NWS || echo y)"
  [[ $en == y ]] || { disable FORECAST_NWS; return; }
  if web_location; then
    info "The location set on the web page is used: change it there, under Settings > Location."
  else
    info "Find your coordinates by right-clicking your house in Google Maps (first number is latitude)."
    ask "X[STATION_LAT]" "Latitude (e.g. 39.7392)" "$(x STATION_LAT "$(x CWOP_LAT)")" "$RE_NUM"
    ask "X[STATION_LON]" "Longitude, west is negative (e.g. -104.9903)" "$(x STATION_LON "$(x CWOP_LON)")" "$RE_NUM"
  fi
  info "The NWS asks apps to include a contact (an email address) in case of problems."
  ask "X[NWS_CONTACT]" "Contact email (optional, Enter to skip)" "$(x NWS_CONTACT)" '^([A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]{1,100})?$'
  X[FORECAST_NWS]=1
}

# ---------------------------------------------------------------------------
# NAS
# ---------------------------------------------------------------------------
cfg_nas() {
  local en t
  ask_yn en "Copy daily CSV files and database backups to a NAS?" "$(yn NAS_ENABLED)"
  [[ $en == y ]] || { disable NAS_ENABLED; return; }
  choose t "Share type" "$([[ $(x NAS_TYPE nfs) == smb ]] && echo 2 || echo 1)" \
    "NFS (TrueNAS, Synology, Unraid, Linux)" "SMB / Windows share"
  ask "X[NAS_SERVER]" "NAS hostname or IP" "$(x NAS_SERVER)" "$RE_HOST"
  if [[ $t == 1 ]]; then
    X[NAS_TYPE]=nfs
    ask "X[NAS_SHARE]" "Export path (e.g. /mnt/tank/weather)" "$(x NAS_SHARE)" '^/[A-Za-z0-9._/-]{0,200}$'
    local v; choose v "NFS version" "$(case $(x NAS_NFS_VERSION 4.2) in 4.1) echo 2;; 3) echo 3;; *) echo 1;; esac)" "4.2" "4.1" "3"
    X[NAS_NFS_VERSION]=$(case $v in 2) echo 4.1;; 3) echo 3;; *) echo 4.2;; esac)
    info "Files are written as the 'weather' user (UID $(id -u "$SVC_USER"), GID $(id -g "$SVC_USER"))."
    info "On the NAS, give that UID write access to the share, or map all clients to a"
    info "user that owns it (TrueNAS: NFS share > Advanced > Mapall User). Limit the share"
    info "to this Pi's IP address."
  else
    X[NAS_TYPE]=smb
    ask "X[NAS_SHARE]" "Share name (e.g. weather)" "$(x NAS_SHARE)" '^[A-Za-z0-9._$-]{1,80}$'
    ask "X[NAS_SMB_USER]" "Username" "$(x NAS_SMB_USER)" '^[A-Za-z0-9._@-]{1,64}$'
    ask "X[NAS_SMB_DOMAIN]" "Domain or workgroup (blank if none)" "$(x NAS_SMB_DOMAIN)" '^([A-Za-z0-9._-]{1,64})?$'
    local keep=n pw
    [[ -s $SMB_CRED ]] && ask_yn keep "Keep the saved SMB password?" y
    if [[ $keep == n ]]; then
      while true; do
        read -r -s -p "  SMB password (hidden): " pw || exit 1; echo
        [[ -n $pw && $pw != *$'\n'* && $pw != *,* ]] && break
        echo "    Enter a password (commas aren't supported by mount.cifs credential files)."
      done
      NEW_SMB_PW=$pw
    fi
    local seal; ask_yn seal "Require SMB3 encryption?" "$([[ $(x NAS_SMB_SEAL 1) == 1 ]] && echo y || echo n)"
    X[NAS_SMB_SEAL]=$([[ $seal == y ]] && echo 1 || echo 0)
  fi
  ask "X[NAS_SUBDIR]" "Folder for this station on the share" "$(x NAS_SUBDIR "$(hostname -s)")" "$RE_ID"
  ask "X[NAS_KEEP_BACKUPS]" "Daily database backups to keep" "$(x NAS_KEEP_BACKUPS 14)" "$RE_INT"
  local c b
  ask_yn c "Write a CSV file for each day?" "$([[ $(x NAS_CSV 1) == 1 ]] && echo y || echo n)"
  ask_yn b "Write a daily database backup?" "$([[ $(x NAS_BACKUP 1) == 1 ]] && echo y || echo n)"
  X[NAS_CSV]=$([[ $c == y ]] && echo 1 || echo 0)
  X[NAS_BACKUP]=$([[ $b == y ]] && echo 1 || echo 0)
  X[NAS_PATH]=$NAS_MOUNT
  X[NAS_ENABLED]=1
}

apply_nas() {
  if ! on NAS_ENABLED; then
    systemctl disable --now weather-nas-export.timer "$MOUNT_UNIT.automount" >/dev/null 2>&1 || true
    systemctl stop "$MOUNT_UNIT.mount" >/dev/null 2>&1 || true
    rm -f "/etc/systemd/system/$MOUNT_UNIT.mount" "/etc/systemd/system/$MOUNT_UNIT.automount"
    systemctl daemon-reload
    return
  fi
  local what type opts
  if [[ ${X[NAS_TYPE]} == nfs ]]; then
    command -v mount.nfs >/dev/null || { info "Installing nfs-common..."; apt-get install -y -qq nfs-common >/dev/null; }
    what="${X[NAS_SERVER]}:${X[NAS_SHARE]}"
    type=nfs
    opts="nfsvers=${X[NAS_NFS_VERSION]},soft,timeo=150,retrans=3,noatime,nosuid,nodev,noexec,_netdev"
  else
    command -v mount.cifs >/dev/null || { info "Installing cifs-utils..."; apt-get install -y -qq cifs-utils >/dev/null; }
    if [[ -n ${NEW_SMB_PW:-} ]]; then
      local tmp; tmp=$(mktemp)
      { echo "username=${X[NAS_SMB_USER]}"; echo "password=$NEW_SMB_PW"
        [[ -n ${X[NAS_SMB_DOMAIN]-} ]] && echo "domain=${X[NAS_SMB_DOMAIN]}"; } > "$tmp"
      install -m 0600 -o root -g root "$tmp" "$SMB_CRED"
      rm -f "$tmp"; unset NEW_SMB_PW
    elif [[ -s $SMB_CRED ]]; then  # keep the password, update the username/domain
      sed -i "s/^username=.*/username=${X[NAS_SMB_USER]}/" "$SMB_CRED"
    fi
    what="//${X[NAS_SERVER]}/${X[NAS_SHARE]}"
    type=cifs
    opts="credentials=$SMB_CRED,uid=$(id -u "$SVC_USER"),gid=$(id -g "$SVC_USER"),file_mode=0640,dir_mode=0750,vers=3.1.1,nosuid,nodev,noexec,_netdev"
    [[ ${X[NAS_SMB_SEAL]-1} == 1 ]] && opts+=",seal"
  fi
  install -d -m 0755 "$NAS_MOUNT"
  cat > "/etc/systemd/system/$MOUNT_UNIT.mount" <<EOF
# Generated by 'weatherctl exports'. Mounted on demand by $MOUNT_UNIT.automount.
[Unit]
Description=Weather station NAS share
After=network-online.target
Wants=network-online.target

[Mount]
What=$what
Where=$NAS_MOUNT
Type=$type
Options=$opts
TimeoutSec=30
EOF
  cat > "/etc/systemd/system/$MOUNT_UNIT.automount" <<EOF
# Generated by 'weatherctl exports'. Mounts the NAS when it's used and unmounts it
# after 5 idle minutes, so the NAS can be switched off between exports.
[Unit]
Description=Weather station NAS share (on demand)

[Automount]
Where=$NAS_MOUNT
TimeoutIdleSec=300

[Install]
WantedBy=multi-user.target
EOF
  chmod 0644 "/etc/systemd/system/$MOUNT_UNIT.mount" "/etc/systemd/system/$MOUNT_UNIT.automount"
  systemctl daemon-reload
  systemctl stop "$MOUNT_UNIT.mount" >/dev/null 2>&1 || true  # pick up changed options
  systemctl enable --now "$MOUNT_UNIT.automount" >/dev/null 2>&1
  systemctl enable --now weather-nas-export.timer >/dev/null 2>&1
}

# ---------------------------------------------------------------------------
apply_all() {
  bold "Saving and restarting services"
  save
  apply_nas
  [[ -s $METRICS_TOKEN ]] || new_metrics_token
  systemctl enable weather-uploader weather-forecast >/dev/null 2>&1 || true
  systemctl restart weather-uploader weather-forecast weather-web
  systemctl try-restart weather-display 2>/dev/null || true   # its backup weather uses the location
  systemctl restart weather-publisher  # picks up Home Assistant discovery changes
  info "Done. Check progress with: sudo weatherctl exports status"
}

cmd_status() {
  load
  local k label
  bold "Exports"
  for k in FORECAST_NWS:"NWS forecast" NAS_ENABLED:NAS WU_ENABLED:"Weather Underground" PWS_ENABLED:PWSweather WINDY_ENABLED:Windy \
           WOW_ENABLED:WOW CWOP_ENABLED:CWOP OSEM_ENABLED:openSenseMap INFLUX_ENABLED:InfluxDB \
           METRICS_ENABLED:Prometheus HA_DISCOVERY:"Home Assistant" KUMA_ENABLED:"Uptime Kuma" WEBHOOK_ENABLED:Webhook; do
    label=${k#*:}
    printf '  %-22s %s\n' "$label" "$(on "${k%%:*}" && echo on || echo off)"
  done
  echo
  runuser -u "$SVC_USER" -- "$VENV/bin/python" - <<'PY' || true
import json, time
now = time.time()
def ago(t):
    if not t: return "never"
    s = int(now - t)
    return f"{s} s ago" if s < 90 else f"{s // 60} min ago" if s < 5400 else f"{s // 3600} h ago"
for f in ("/var/lib/weather/exports-status.json", "/var/lib/weather/nas-status.json"):
    try:
        d = json.load(open(f))
    except (OSError, ValueError):
        continue
    for err in (d.get("config_errors") or {}).values():
        print(f"  SETUP PROBLEM  {err}")
    for name, t in sorted((d.get("targets") or {}).items()):
        state = "FAILING" if t.get("last_error") else "ok" if t.get("last_ok") else "waiting"
        line = f"  {t.get('label', name):<38} {state:<8} last success {ago(t.get('last_ok'))}"
        print(line + (f"\n      {t['last_error']}" if t.get("last_error") else ""))
PY
  if [[ -f /etc/systemd/system/$MOUNT_UNIT.automount ]]; then
    echo; systemctl list-timers weather-nas-export.timer --no-pager | head -2
  fi
}

cmd_test() {
  load
  bold "Sending the latest reading to every enabled export"
  systemd-run --quiet --wait --pipe --collect --service-type=exec \
    -p User="$SVC_USER" -p Group="$SVC_USER" \
    -p EnvironmentFile="$MAIN_CONF" -p EnvironmentFile=-"$XCONF" \
    -p LoadCredential=exports.secrets:"$SECRETS" -p StateDirectory=weather \
    "$VENV/bin/weather-uploader" --once || warn "Some exports failed; see the messages above."
  if on NAS_ENABLED; then
    bold "Running the NAS export"
    if systemctl start weather-nas-export.service; then
      info "NAS export finished."
    else
      warn "NAS export failed:"; journalctl -u weather-nas-export.service -n 8 --no-pager -o cat
    fi
  fi
}

menu() {
  load
  local c
  while true; do
    echo
    bold "Exports  (on/off shown; changes are saved when you choose 'Save')"
    choose c "What would you like to set up?" 16 \
      "NWS forecast and warnings          [$(on FORECAST_NWS && echo on || echo off)]" \
      "NAS (NFS/SMB) daily CSV + backups  [$(on NAS_ENABLED && echo on || echo off)]" \
      "Weather Underground                [$(on WU_ENABLED && echo on || echo off)]" \
      "PWSweather                         [$(on PWS_ENABLED && echo on || echo off)]" \
      "Windy                              [$(on WINDY_ENABLED && echo on || echo off)]" \
      "WOW (wow.meteo.be)                 [$(on WOW_ENABLED && echo on || echo off)]" \
      "CWOP / APRS                        [$(on CWOP_ENABLED && echo on || echo off)]" \
      "openSenseMap                       [$(on OSEM_ENABLED && echo on || echo off)]" \
      "InfluxDB (Grafana)                 [$(on INFLUX_ENABLED && echo on || echo off)]" \
      "Prometheus /metrics                [$(on METRICS_ENABLED && echo on || echo off)]" \
      "Home Assistant (MQTT discovery)    [$(on HA_DISCOVERY && echo on || echo off)]" \
      "Uptime Kuma heartbeat              [$(on KUMA_ENABLED && echo on || echo off)]" \
      "Webhook (JSON)                     [$(on WEBHOOK_ENABLED && echo on || echo off)]" \
      "Save, then send a test reading" \
      "Quit without saving" \
      "Save and quit"
    case $c in
      1) cfg_forecast ;; 2) cfg_nas ;; 3) cfg_wu ;; 4) cfg_pws ;; 5) cfg_windy ;; 6) cfg_wow ;; 7) cfg_cwop ;;
      8) cfg_osem ;; 9) cfg_influx ;; 10) cfg_prometheus ;; 11) cfg_ha ;; 12) cfg_kuma ;; 13) cfg_webhook ;;
      14) apply_all; cmd_test ;;
      15) echo "  Nothing saved."; return ;;
      16) apply_all; return ;;
    esac
  done
}

main() {
  [[ $EUID -eq 0 ]] || die "Run with sudo: sudo weatherctl exports"
  [[ $(conf ROLE) == station ]] || die "Exports run on the Pi that keeps the readings (the station, or the Pi Zero in a Lite all-in-one build), not on a display-only Pi."
  case ${1-} in
    ""|menu) menu ;;
    status) cmd_status ;;
    test) cmd_test ;;
    forecast) load; cfg_forecast; apply_all ;;
    -h|--help) sed -n '2,15p' "$0" ;;
    *) die "Unknown command: $1 (use: status, test, forecast)" ;;
  esac
}

main "$@"
