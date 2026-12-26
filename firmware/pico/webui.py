# Small web page for the Lite node: live status, settings and a few actions.
#
# It runs on USB, during the first 10 minutes after battery-powered boot, or when
# WEBUI_ALWAYS_ON / DEBUG is enabled. Plain HTTP on your own network, behind a
# password (WEB_PASSWORD in config.py, user "admin").
# Settings are written back into config.py, keeping its comments, and take effect
# after a restart; the previous file is kept as config.bak.
#
# No threads and no asyncio: main.py calls Server.serve() between readings and it
# returns when the next reading is due, or when a button asks for one. Also runs
# under CPython, for tests.
import binascii
import gc
import json
import os
import socket
import time

try:
    ticks_ms, ticks_diff, ticks_add = time.ticks_ms, time.ticks_diff, time.ticks_add
except AttributeError:  # CPython (tests)
    def ticks_ms():
        return int(time.monotonic() * 1000)

    def ticks_diff(a, b):
        return a - b

    def ticks_add(a, b):
        return a + b

USER = "admin"
MAX_HEADER = 4096
MAX_BODY = 32768
MAX_STR = 64


class _Auto:
    """Setting left unset, so main.py uses its default (LOW_BATTERY_V etc.)."""

    def __repr__(self):
        return "AUTO"


AUTO = _Auto()

# (key, kind, label, default, note). Kinds: str, addr (no spaces), optaddr (blank =
# None), name (hostname), secret (write-only; blank = keep), int, float, bool,
# choice, auto (blank = unset, "off" = None).
SECTIONS = (
    ("Wi-Fi", (
        ("WIFI_SSID", "str", "Network name", "", "2.4 GHz only"),
        ("WIFI_PASSWORD", "secret", "Password", "", ""),
        ("WIFI_COUNTRY", "addr", "Country", "US", "Two letters, e.g. US or GB, for your local Wi-Fi channels"),
        ("HOSTNAME", "name", "Node name", "weather-lite", "Letters, digits and hyphens; also its name on the network"),
    )),
    ("Station (MQTT)", (
        ("MQTT_HOST", "addr", "Station address", "", "Its full name (e.g. weather.lan.example.net) or IP"),
        ("MQTT_FALLBACK", "optaddr", "Fallback address", None, "Tried if the address above doesn't answer: the station's IP"),
        ("MQTT_DOMAIN", "optaddr", "Local domain", None, "Added to a short station name (e.g. lan.example.net), so a name with or without it works"),
        ("MQTT_PORT", "int", "Port", 8883, ""),
        ("MQTT_USER", "str", "User", "lite", ""),
        ("MQTT_PASSWORD", "secret", "Password", "", ""),
        ("MQTT_TOPIC", "str", "Topic", "weather/outdoor/lite", ""),
        ("MQTT_SERVER_NAME", "optaddr", "Certificate name", None, "Blank: the address above"),
        ("NTP_HOST", "addr", "Time server", "pool.ntp.org", ""),
    )),
    ("Readings", (
        ("INTERVAL", "int", "Seconds between readings", 300, "60 to 3600"),
        ("SENSOR_ADDRESS", "choice", "Sensor address", None, ""),
        ("GAS", "bool", "Read the gas sensor (BME688 / BME680)", True, ""),
        ("TEMP_OFFSET", "float", "Temperature offset (°C)", 0.0, "Added to every reading"),
        ("SENSOR_POWER_PIN", "choice", "Sensor power", 6,
         "Where the sensor's VIN (red) wire goes. On a GP pin the sensor, its power LED included, "
         "is off between readings; wired to 3V3 OUT it stays on"),
    )),
    ("Battery", (
        ("BATTERY", "choice", "Battery", "liion", ""),
        ("BATTERY_PIN", "choice", "Battery pin", 29, ""),
        ("BATTERY_DIVIDER", "float", "Divider ratio", 2.0, "Pins 26-28 only: (top + bottom) / bottom"),
        ("BATTERY_OFFSET", "float", "Voltage offset (V)", 0.0, "To match a multimeter"),
        ("LOW_BATTERY_V", "auto", "Low-battery mode below (V)", None, "Blank: the default for the battery; off: never"),
        ("RESUME_BATTERY_V", "auto", "Back to normal at (V)", None, "Blank: the default"),
        ("CUTOFF_V", "auto", "Stop everything below (V)", None, "Protects the cell: no readings or Wi-Fi until it's back to normal. Blank: 3.00 for Li-ion and NiMH, 2.80 for LiFePO4, off for other AAs"),
        ("LOW_BATTERY_SLEEP", "int", "Seconds between readings in low-battery mode", 3600, ""),
    )),
    ("Updates & Access", (
        ("OTA_ENABLED", "bool", "Check station for firmware updates", True, ""),
        ("OTA_PORT", "int", "OTA HTTP port", 8080, ""),
        ("WEB_PASSWORD", "secret", "New password", "", "8 or more characters. Also the setup network's password"),
        ("WEBUI_ALWAYS_ON", "bool", "Keep Web UI on while battery-powered", False, "Keeps Wi-Fi active; timeout below"),
        ("WEBUI_TIMEOUT_MINUTES", "int", "Web UI timeout on battery (minutes)", 10, "Added to the 10 minutes after every start; 0 = unlimited. Ignored on USB"),
        ("DEBUG", "bool", "Stay awake on battery (DEBUG)", False, "Also prints verbose logs; timeout below"),
        ("DEBUG_TIMEOUT_MINUTES", "int", "Stay-awake timeout on battery (minutes)", 10, "Added to the 10 minutes after every start; 0 = unlimited"),
    )),
)

CHOICES = {
    "SENSOR_ADDRESS": ((None, "Find it (0x77, then 0x76)"), (0x77, "0x77"), (0x76, "0x76")),
    "SENSOR_POWER_PIN": ((6, "Switched: VIN to GP6 (pin 9)"),     # first: also what an old None means
                         (7, "Switched: VIN to GP7 (pin 10)"), (8, "Switched: VIN to GP8 (pin 11)"),
                         (9, "Switched: VIN to GP9 (pin 12)"), (0, "Always on: VIN to 3V3 OUT (pin 36)")),
    "BATTERY": (("liion", "Li-ion cell (solar build)"), ("aa2", "2 x lithium AA"),
                ("alk3", "3 x alkaline AA (or 6 in two packs)"), ("alk2", "2 x alkaline AA (not below freezing)"),
                ("nimh3", "3 x NiMH AA (or 6 in two packs)"), ("lifepo4", "LiFePO4 cell, 3.2 V (needs its own charger)")),
    "BATTERY_PIN": ((29, "29: VSYS (AA build, solar option A)"), (26, "26: own divider (solar option B)"),
                    (27, "27: own divider"), (28, "28: own divider")),
}

LIMITS = {
    # Deep sleep on the Pico tops out at about 71 minutes: an hour at most.
    "MQTT_PORT": (1, 65535), "OTA_PORT": (1, 65535), "INTERVAL": (60, 3600),
    "LOW_BATTERY_SLEEP": (60, 3600), "WEBUI_TIMEOUT_MINUTES": (0, 1440),
    "DEBUG_TIMEOUT_MINUTES": (0, 1440),
    "TEMP_OFFSET": (-20, 20), "BATTERY_DIVIDER": (1, 20), "BATTERY_OFFSET": (-1, 1),
    "LOW_BATTERY_V": (1.5, 4.5), "RESUME_BATTERY_V": (1.5, 4.5), "CUTOFF_V": (1.5, 4.5),
}


def fields():
    for _, fs in SECTIONS:
        for f in fs:
            yield f


# ---- form and config.py handling ---------------------------------------------------

def unquote_plus(b):
    b = b.replace(b"+", b" ")
    out = bytearray()
    i = 0
    while i < len(b):
        c = b[i]
        if c == 37 and i + 2 < len(b) + 0 and i + 2 <= len(b) - 1:
            try:
                out.append(int(b[i + 1:i + 3].decode(), 16))
                i += 3
                continue
            except ValueError:
                pass
        out.append(c)
        i += 1
    return bytes(out).decode()


def parse_form(body):
    form = {}
    for part in body.split(b"&"):
        if not part:
            continue
        k, _, v = part.partition(b"=")
        form[unquote_plus(k)] = unquote_plus(v)
    return form


def _text(raw):
    if len(raw) > MAX_STR:
        raise ValueError("%d characters at most" % MAX_STR)
    for ch in raw:
        if ord(ch) < 32 or ord(ch) == 127:
            raise ValueError("no control characters")
    return raw


def _number(key, raw, conv):
    try:
        v = conv(raw.strip())
    except ValueError:
        raise ValueError("not a number")
    lo, hi = LIMITS.get(key, (None, None))
    if lo is not None and not lo <= v <= hi:
        raise ValueError("between %s and %s" % (lo, hi))
    return v


def parse_field(key, kind, raw):
    """Form text -> the value to store. Raises ValueError with a short reason."""
    if kind == "bool":
        return raw not in ("", "0")
    if kind == "int":
        return _number(key, raw, int)
    if kind == "float":
        return _number(key, raw, float)
    if kind == "auto":
        raw = raw.strip().lower()
        if raw == "":
            return AUTO
        if raw == "off":
            return None
        return _number(key, raw, float)
    if kind == "choice":
        try:
            return CHOICES[key][int(raw)][0]
        except (ValueError, IndexError):
            raise ValueError("pick one of the options")
    raw = _text(raw.strip() if kind != "secret" else raw)
    if kind in ("addr", "optaddr"):
        if " " in raw:
            raise ValueError("no spaces")
        if kind == "optaddr" and raw == "":
            return None
        if raw == "":
            raise ValueError("required")
    if kind == "name":
        if not raw or len(raw) > 32 or raw[0] == "-" or \
                any(not (c.isalpha() or c.isdigit() or c == "-") or ord(c) > 127 for c in raw):
            raise ValueError("1-32 letters, digits or hyphens")
    if kind == "secret" and raw and key == "WEB_PASSWORD" and len(raw) < 8:
        raise ValueError("8 characters or more")
    return raw


def form_changes(config, form):
    """(changes, errors) for a submitted settings form. Only settings that differ from
    what config.py has now are changed; a blank password field keeps the old one."""
    changes, errors = {}, {}
    for key, kind, _, default, _ in fields():
        try:
            val = parse_field(key, kind, form.get(key, ""))
        except ValueError as e:
            errors[key] = str(e)
            continue
        if kind == "secret":
            if val != "" and val != getattr(config, key, ""):
                changes[key] = val
        elif kind == "auto":
            if val is AUTO:
                if hasattr(config, key):
                    changes[key] = AUTO
            elif not hasattr(config, key) or getattr(config, key) != val:
                changes[key] = val
        else:
            cur = getattr(config, key, default)
            if cur != val or type(cur) is not type(val) and not (kind == "float" and isinstance(cur, int)):
                changes[key] = val
    return changes, errors


def literal(key, v):
    if key == "SENSOR_ADDRESS" and isinstance(v, int):
        return "0x%02x" % v
    return repr(v)


def assigned_key(line):
    """'NAME = ...' at the start of the line -> NAME, else None."""
    n = 0
    while n < len(line) and (line[n].isupper() or line[n].isdigit() or line[n] == "_"):
        n += 1
    if n == 0:
        return None
    rest = line[n:].lstrip()
    if rest.startswith("=") and not rest.startswith("=="):
        return line[:n]
    return None


def comment_at(line):
    """Index of a # that starts a comment (not one inside a string), or -1."""
    quote = None
    i = 0
    while i < len(line):
        c = line[i]
        if quote:
            if c == "\\":
                i += 1
            elif c == quote:
                quote = None
        elif c in "'\"":
            quote = c
        elif c == "#":
            return i
        i += 1
    return -1


def _render(line, key, val):
    if val is AUTO:
        return "# " + line
    new = "%s = %s" % (key, literal(key, val))
    c = comment_at(line)
    if c >= 0:
        new += " " * max(2, c - len(new)) + line[c:]
    return new


def update_config_text(text, changes):
    """config.py text with the changed settings rewritten in place. Comments and
    settings this page doesn't know about are kept. A setting that's only in a
    comment (like '# LOW_BATTERY_V = 3.30' in config_example.py) is filled in there;
    anything else is added at the end. AUTO comments a setting out."""
    lines = text.split("\n")
    found = set()
    for i, line in enumerate(lines):
        key = assigned_key(line)
        if key in changes:
            found.add(key)
            lines[i] = _render(line, key, changes[key])
    tail = []
    for key, val in changes.items():
        if key in found or val is AUTO:
            continue
        for i, line in enumerate(lines):
            if line.startswith("#") and assigned_key(line[1:].lstrip()) == key:
                lines[i] = _render(line[1:].lstrip(), key, val)
                break
        else:
            tail.append("%s = %s" % (key, literal(key, val)))
    if tail:
        end = len(lines) - 1 if lines and lines[-1] == "" else len(lines)
        lines[end:end] = tail
    return "\n".join(lines)


def write_config(path, changes):
    with open(path) as f:
        text = f.read()
    new = update_config_text(text, changes)
    tmp, bak = path + ".new", path.rsplit(".", 1)[0] + ".bak"
    with open(tmp, "w") as f:
        f.write(new)
    try:
        os.remove(bak)
    except OSError:
        pass
    os.rename(path, bak)
    os.rename(tmp, path)


# ---- settings sent by the station (applied at a firmware-update check) -----------------

# Safe to change from afar: nothing here can cut the node off from Wi-Fi or the station
# (no Wi-Fi, address, password or update switch).
REMOTE_KEYS = ("INTERVAL", "SENSOR_ADDRESS", "GAS", "TEMP_OFFSET", "BATTERY", "BATTERY_PIN",
               "BATTERY_DIVIDER", "BATTERY_OFFSET", "LOW_BATTERY_V", "RESUME_BATTERY_V", "CUTOFF_V",
               "LOW_BATTERY_SLEEP", "WEBUI_ALWAYS_ON", "WEBUI_TIMEOUT_MINUTES", "DEBUG",
               "DEBUG_TIMEOUT_MINUTES")


def remote_changes(config, settings):
    """(changes, errors) for settings from the station: JSON values, checked with the
    same rules as this page's form. Unknown keys are reported, never applied."""
    kinds = dict((f[0], (f[1], f[3])) for f in fields())
    changes, errors = {}, {}
    for key, value in settings.items():
        if key not in REMOTE_KEYS:
            errors[key] = "can't be set from the station"
            continue
        kind, default = kinds[key]
        try:
            if kind == "choice":
                opts = [c[0] for c in CHOICES[key]]
                if value not in opts:
                    raise ValueError("not one of the options")
                val = value
            elif kind == "bool":
                if not isinstance(value, bool):
                    raise ValueError("true or false")
                val = value
            elif kind == "auto":
                val = AUTO if value == "auto" else None if value is None else \
                    parse_field(key, kind, str(value))
            else:
                if isinstance(value, bool) or not isinstance(value, (int, float)):
                    raise ValueError("a number")
                val = parse_field(key, kind, str(value))
        except ValueError as e:
            errors[key] = str(e)
            continue
        if val is AUTO:
            if hasattr(config, key):
                changes[key] = AUTO
        elif not hasattr(config, key) or getattr(config, key) != val:
            changes[key] = val
    return changes, errors


# ---- setup file from the station (pico-setup.json) and ca.py ---------------------------

SETUP_KEYS = ("MQTT_HOST", "MQTT_PORT", "MQTT_USER", "MQTT_PASSWORD", "MQTT_TOPIC", "MQTT_SERVER_NAME")
PEM_CHARS = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/=\n"


def ca_pem(pem):
    """A single PEM certificate, checked character by character (it goes into ca.py)."""
    pem = pem.replace("\r\n", "\n").strip() + "\n"
    head, tail = "-----BEGIN CERTIFICATE-----\n", "-----END CERTIFICATE-----\n"
    body = pem[len(head):-len(tail)]
    if not (pem.startswith(head) and pem.endswith(tail)) or not body or \
            any(c not in PEM_CHARS for c in body) or len(pem) > 8000:
        raise ValueError("the CA isn't a PEM certificate")
    return pem


def ca_py(pem):
    return '# CA certificate of the weather station broker (public, not secret)\nCA = """\n%s"""\n' % ca_pem(pem)


def ca_from_py(text):
    """The certificate out of an uploaded ca.py (without running it)."""
    a = text.find('"""')
    b = text.find('"""', a + 3)
    if a < 0 or b < 0 or "CA" not in text[:a]:
        raise ValueError("this ca.py has no CA = \"\"\"...\"\"\" certificate")
    return ca_pem(text[a + 3:b])


def setup_changes(text):
    """pico-setup.json -> (config changes, ca.py text). Raises ValueError."""
    try:
        data = json.loads(text)
    except ValueError:
        raise ValueError("not a setup file (it isn't JSON)")
    if not isinstance(data, dict) or data.get("format") != 1:
        raise ValueError("not a setup file from the station (format 1)")
    kinds = dict((f[0], f[1]) for f in fields())
    changes = {}
    for key in SETUP_KEYS + ("MQTT_FALLBACK", "MQTT_DOMAIN"):
        if key not in data:
            if key in ("MQTT_FALLBACK", "MQTT_DOMAIN"):   # older setup files don't have them
                continue
            raise ValueError("%s is missing" % key)
        raw = data[key]
        raw = "" if raw is None else str(raw)
        try:
            changes[key] = parse_field(key, kinds[key], raw)
        except ValueError as e:
            raise ValueError("%s: %s" % (key, e))
        if kinds[key] == "secret" and not raw:
            raise ValueError("%s is empty" % key)
    return changes, ca_py(str(data.get("CA", "")))


def write_text(path, text):
    """Write path through path.new; the old file is kept as path.bak."""
    tmp, bak = path + ".new", path + ".bak"
    with open(tmp, "w") as f:
        f.write(text)
    try:
        os.remove(bak)
    except OSError:
        pass
    try:
        os.rename(path, bak)
    except OSError:
        pass   # there wasn't one yet
    os.rename(tmp, path)


# ---- HTML -----------------------------------------------------------------------------

def esc(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;").replace("'", "&#39;"))


CSS = """:root{--bg:#f5f6f8;--card:#fff;--fg:#1b2330;--mute:#5c6777;--line:#dce1e7;--acc:#1f6feb;--bad:#c62828;--ok:#2e7d32}
@media(prefers-color-scheme:dark){:root{--bg:#10141a;--card:#19202a;--fg:#e5e9ee;--mute:#97a2b1;--line:#2a3340;--acc:#5e9fff;--bad:#ff6b6b;--ok:#5fc46a}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.45 system-ui,-apple-system,Segoe UI,sans-serif}
main{max-width:760px;margin:0 auto;padding:16px}a{color:var(--acc)}
header{display:flex;align-items:center;gap:10px;margin-bottom:14px}h1{font-size:20px;margin:0;flex:1;overflow-wrap:anywhere}
h2{font-size:15px;margin:0 0 8px}section,fieldset{margin:12px 0 0}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:10px}
.card,fieldset{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px}
.l{color:var(--mute);font-size:13px}.v{font-size:24px;font-weight:600;font-variant-numeric:tabular-nums}
table{width:100%;border-collapse:collapse}td{padding:5px 0;border-bottom:1px solid var(--line);vertical-align:top;overflow-wrap:anywhere}
td:first-child{color:var(--mute);width:42%;padding-right:8px}tr:last-child td{border:0}
.row{display:flex;gap:8px;flex-wrap:wrap}
button{font:inherit;padding:8px 14px;border-radius:8px;border:1px solid var(--line);background:var(--card);color:var(--fg);cursor:pointer}
button.p{background:var(--acc);border-color:var(--acc);color:#fff}
.dot{width:11px;height:11px;border-radius:50%;background:var(--mute);flex:none}.ok{background:var(--ok)}.bad{background:var(--bad)}
pre{white-space:pre-wrap;font-size:12px;color:var(--mute);margin:0;max-height:260px;overflow:auto}
legend{font-weight:600;padding:0 4px}label{display:block;margin:10px 0 3px}
input,select{width:100%;font:inherit;padding:7px 9px;border:1px solid var(--line);border-radius:7px;background:var(--bg);color:var(--fg)}
input[type=checkbox]{width:auto;margin-right:6px}.n{color:var(--mute);font-size:12px;margin:2px 0 0}
.err{color:var(--bad);font-size:13px;margin:2px 0 0}.msg{padding:10px 12px;border-radius:8px;border:1px solid var(--line);background:var(--card);margin-bottom:12px}
.msg.good{border-color:var(--ok)}.msg.warn{border-color:var(--bad)}"""

HEAD = """<!doctype html><html lang=en><head><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1"><title>@TITLE@</title><style>""" + CSS + "</style></head><body><main>"

STATUS_PAGE = """<header><span class=dot id=dot></span><h1 id=name>Lite node</h1><a href=/upload>Upload</a><a href=/settings>Settings</a></header>
<div class=grid>
<div class=card><div class=l>Temperature</div><div class=v id=temp>&ndash;</div></div>
<div class=card><div class=l>Humidity</div><div class=v id=hum>&ndash;</div></div>
<div class=card><div class=l>Pressure</div><div class=v id=pres>&ndash;</div></div>
<div class=card><div class=l>Gas resistance</div><div class=v id=gas>&ndash;</div></div>
<div class=card><div class=l>Battery</div><div class=v id=bat>&ndash;</div></div>
<div class=card><div class=l>Wi-Fi signal</div><div class=v id=sig>&ndash;</div></div>
</div>
<section class=card><h2>Node</h2><table id=info></table></section>
<section class=card><h2>Actions</h2><form method=post action=/action class=row>
<input type=hidden name=token value="@TOKEN@">
<button class=p name=do value=reading>Take a reading now</button>
<button name=do value=test>Test connection</button>
<button name=do value=clear_queue onclick="return confirm('Delete the readings waiting to be sent?')">Clear queued readings</button>
<button name=do value=restart onclick="return confirm('Restart the node?')">Restart</button>
</form><p class=n>While a reading is sent the page may stop updating for a few seconds.</p></section>
<section class=card><h2>Log</h2><pre id=log></pre></section>
<script>
const $=i=>document.getElementById(i);
const f=(v,d,u)=>v==null?'–':v.toFixed(d)+u;
function dur(s){if(s==null)return'–';if(s<90)return s+' s';if(s<5400)return Math.round(s/60)+' min';if(s<172800)return(s/3600).toFixed(1)+' h';return(s/86400).toFixed(1)+' days'}
function row(k,v){const tr=document.createElement('tr');for(const x of[k,v]){const td=document.createElement('td');td.textContent=x;tr.append(td)}return tr}
function show(s){const r=s.reading||{};$('name').textContent=s.hostname;document.title=s.hostname;
$('temp').textContent=f(r.temp_c,1,' °C');$('hum').textContent=f(r.humidity,0,' %');
$('pres').textContent=f(r.pressure_hpa,1,' hPa');$('gas').textContent=r.gas_ohms==null?'–':(r.gas_ohms/1000).toFixed(0)+' kΩ';
$('bat').textContent=s.power=='usb'?'USB':r.battery_v==null?'–':r.battery_v.toFixed(2)+' V'+(r.battery_pct==null?'':' · '+r.battery_pct+'%');
$('sig').textContent=s.rssi==null?'–':s.rssi+' dBm';
$('info').replaceChildren(row('Firmware',!s.firmware||s.firmware=='0.0.0'?'unknown (no version.txt)':s.firmware),
row('Sensor',s.sensor||'not found'),
row('Last reading',s.reading_age_s==null?'none yet':dur(s.reading_age_s)+' ago'),
row('Next reading',s.next_reading_s==null?'–':'in '+dur(s.next_reading_s)),
row('Last send',s.last_send||'none yet'),row('Waiting to send',s.queued+' readings'),
row('Power',s.power=='usb'?'USB (stays awake)':'battery'),row('Low-battery mode',s.low_battery?'on':'off'),
row('Address',s.mode=='setup'?s.ip+' (setup network: Wi-Fi not reachable)':s.ip),
row('Station',s.mqtt),row('Topic',s.topic||'–'),
row('Certificate (ca.py)',s.ca==null?'–':s.ca?'installed':'missing: upload pico-setup.json'),row('Interval',dur(s.interval)),row('Up for',dur(s.uptime_s)),
row('Free memory',s.mem_free==null?'–':Math.round(s.mem_free/1024)+' KB'),row('Last problem',s.error||'none'));
$('log').textContent=(s.log||[]).slice().reverse().join('\\n');$('dot').className='dot '+(s.error?'bad':'ok')}
async function tick(){try{const r=await fetch('/api/status',{cache:'no-store'});if(!r.ok)throw 0;show(await r.json())}
catch(e){$('dot').className='dot bad'}}
tick();setInterval(tick,5000);
</script>"""


def page(title, body):
    return HEAD.replace("@TITLE@", esc(title)) + body + "</main></body></html>"


def settings_html(config, token, form=None, errors=None, notice=None, notice_kind="good"):
    submitted = form is not None
    form, errors = form or {}, errors or {}
    out = ['<header><h1>Settings</h1><a href="/">Status</a></header>']
    if notice:
        out.append('<div class="msg %s">%s</div>' % (notice_kind, esc(notice)))
    out.append('<form method=post action=/settings><input type=hidden name=token value="%s">' % esc(token))
    for section, section_fields in SECTIONS:
        out.append('<fieldset><legend>%s</legend>' % esc(section))
        for key, kind, label, default, note in section_fields:
            value = form.get(key, None)
            current = getattr(config, key, default)
            err = errors.get(key)
            if kind == "bool":
                checked = value not in ("", "0") if value is not None else bool(current) and not submitted
                out.append('<label><input type=checkbox name="%s" value=1%s> %s</label>' %
                           (key, " checked" if checked else "", esc(label)))
            elif kind == "choice":
                selected = value
                if selected is None:
                    selected = next((str(i) for i, (v, _) in enumerate(CHOICES[key]) if v == current), "0")
                out.append('<label for="%s">%s</label><select id="%s" name="%s">' %
                           (key, esc(label), key, key))
                for i, (choice, title) in enumerate(CHOICES[key]):
                    out.append('<option value="%d"%s>%s</option>' %
                               (i, " selected" if str(i) == selected else "", esc(title)))
                out.append("</select>")
            else:
                if kind == "secret":
                    value = ""
                elif value is None:
                    if kind == "auto":
                        value = "" if not hasattr(config, key) else "off" if current is None else str(current)
                    else:
                        value = "" if current is None else str(current)
                input_type = "password" if kind == "secret" else "text"
                out.append('<label for="%s">%s</label><input id="%s" name="%s" type="%s" value="%s">' %
                           (key, esc(label), key, key, input_type, esc(value)))
            if note:
                out.append('<p class=n>%s</p>' % esc(note))
            if err:
                out.append('<p class=err>%s</p>' % esc(err))
        out.append("</fieldset>")
    out.append('<section class=row><button class=p>Save settings</button></section></form>')
    out.append('<p class=n>Restart the node after saving for changes to take effect.</p>')
    return page("Settings", "".join(out))


def upload_html(token, notice=None, notice_kind="good"):
    out = ['<header><h1>Upload</h1><a href="/">Status</a></header>']
    if notice:
        out.append('<div class="msg %s">%s</div>' % (notice_kind, notice))
    out.append('<form method=post action=/upload><input type=hidden name=token value="%s">' % esc(token))
    out.append('<fieldset><legend>Setup file or firmware</legend>')
    out.append('<label for=file>Choose a file</label>')
    out.append('<input id=file type=file accept=".py,.json" required>')
    out.append('<input type=hidden id=fname name=filename>')
    out.append('<input type=hidden id=fdata name=content>')
    out.append('<p class=n><b>pico-setup.json</b> from the station\'s Settings, Pico tab, fills in the '
               'station settings and the certificate in one go. Also: ca.py, main.py, webui.py, ota.py, '
               'bme688.py, bme280.py, mqtt_lite.py. The previous file is kept as .bak.</p>')
    out.append('</fieldset><section class=row><button class=p id=ubtn disabled>Upload &amp; Save</button></section></form>')
    out.append('<form method=post action=/action><section><input type=hidden name=token value="%s">'
               '<button name=do value=restart>Restart the node</button></section></form>' % esc(token))
    out.append('''<script>
    document.getElementById('file').onchange = async (e) => {
      const f = e.target.files[0]; if (!f) return;
      document.getElementById('fname').value = f.name;
      document.getElementById('fdata').value = await f.text();
      document.getElementById('ubtn').disabled = false;
    };
    </script>''')
    return page("Upload", "".join(out))



# ---- HTTP ------------------------------------------------------------------------------

def same(a, b):
    """Compare without stopping at the first difference."""
    if len(a) != len(b):
        return False
    r = 0
    for x, y in zip(a, b):
        r |= x ^ y
    return r == 0


def send_all(conn, data):
    mv = memoryview(data)
    while mv:
        n = conn.send(mv)
        mv = mv[n:]


CSP = ("default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
       "connect-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'")
REASONS = {200: "OK", 204: "No Content", 303: "See Other", 400: "Bad Request", 401: "Unauthorized",
           403: "Forbidden", 404: "Not Found", 405: "Method Not Allowed", 413: "Payload Too Large"}


def respond(conn, code, body=b"", ctype="text/html; charset=utf-8", extra=""):
    if isinstance(body, str):
        body = body.encode()
    head = ("HTTP/1.0 %d %s\r\nContent-Type: %s\r\nContent-Length: %d\r\nCache-Control: no-store\r\n"
            "X-Content-Type-Options: nosniff\r\nX-Frame-Options: DENY\r\nReferrer-Policy: no-referrer\r\n"
            "Content-Security-Policy: %s\r\nConnection: close\r\n%s\r\n"
            % (code, REASONS.get(code, ""), ctype, len(body), CSP, extra))
    send_all(conn, head.encode())
    if body:
        send_all(conn, body)


class BadRequest(Exception):
    def __init__(self, code=400):
        self.code = code


def read_request(conn):
    buf = b""
    while b"\r\n\r\n" not in buf:
        chunk = conn.recv(512)
        if not chunk:
            raise BadRequest()
        buf += chunk
        if len(buf) > MAX_HEADER:
            raise BadRequest(413)
    head, body = buf.split(b"\r\n\r\n", 1)
    try:
        lines = head.decode().split("\r\n")
        method, target = lines[0].split(" ")[:2]
    except (UnicodeError, ValueError):
        raise BadRequest()
    headers = {}
    for ln in lines[1:]:
        i = ln.find(":")
        if i > 0:
            headers[ln[:i].strip().lower()] = ln[i + 1:].strip()
    try:
        n = int(headers.get("content-length", "0") or "0")
    except ValueError:
        raise BadRequest()
    if n < 0 or n > MAX_BODY:
        raise BadRequest(413)
    while len(body) < n:
        chunk = conn.recv(512)
        if not chunk:
            break
        body += chunk
    return method, target.split("?")[0], headers, body[:n]


class Server:
    """status: a function returning a dict for /api/status. actions: name -> function
    for the buttons that are handled here (clear_queue). serve() returns "reading" or
    "reboot" when a button asks for that, or None when the deadline passes."""

    FAIL_DELAY_MS = 1000    # after a wrong password, to slow down guessing

    def __init__(self, config, password, status, actions=None, path="config.py",
                 host="0.0.0.0", port=80):
        self.config, self.status, self.actions, self.path = config, status, actions or {}, path
        self.host, self.port = host, port
        self.expected = (USER + ":" + password).encode()
        self.token = binascii.hexlify(os.urandom(16)).decode()
        self.sock = None
        self.deadline = None

    def listen(self):
        addr = socket.getaddrinfo(self.host, self.port)[0][-1]
        s = socket.socket()
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind(addr)
        s.listen(2)
        s.settimeout(1)
        try:
            self.port = s.getsockname()[1]
        except Exception:
            pass
        self.sock = s
        return self.port

    def serve(self, deadline):
        self.deadline = deadline
        if self.sock is None:
            self.listen()
        try:
            while ticks_diff(deadline, ticks_ms()) > 0:
                try:
                    conn, _ = self.sock.accept()
                except OSError:
                    continue
                result = None
                try:
                    conn.settimeout(5)
                    result = self.handle(conn)
                except Exception as e:  # a broken request must never stop the node
                    print("web:", repr(e))
                finally:
                    conn.close()
                gc.collect()
                if result:
                    return result
        finally:
            self.sock.close()
            self.sock = None
        return None

    def authorized(self, headers):
        h = headers.get("authorization", "")
        if not h.startswith("Basic "):
            return False
        try:
            got = binascii.a2b_base64(h[6:].strip())
        except (ValueError, binascii.Error):
            return False
        return same(got, self.expected)

    def handle(self, conn):
        try:
            method, path, headers, body = read_request(conn)
        except BadRequest as e:
            respond(conn, e.code, "")
            return None
        if path == "/favicon.ico":
            respond(conn, 204)
            return None
        if not self.authorized(headers):
            if "authorization" in headers:
                time.sleep_ms(self.FAIL_DELAY_MS) if hasattr(time, "sleep_ms") else time.sleep(self.FAIL_DELAY_MS / 1000)
            respond(conn, 401, "Password needed", "text/plain",
                    'WWW-Authenticate: Basic realm="Lite node", charset="UTF-8"\r\n')
            return None
        if method == "GET":
            return self.get(conn, path)
        if method != "POST":
            respond(conn, 405, "")
            return None
        try:
            form = parse_form(body)
        except UnicodeError:
            respond(conn, 400, "")
            return None
        if not same(form.get("token", "").encode(), self.token.encode()):
            respond(conn, 403, page("Expired", "<p>This page has expired (the node restarted). "
                                               "<a href=\"/\">Reload it</a> and try again.</p>"))
            return None
        if path == "/settings":
            return self.save(conn, form)
        if path == "/upload":
            allowed = ("main.py", "webui.py", "ota.py", "bme688.py", "bme280.py", "mqtt_lite.py")
            fname = form.get("filename", "").strip()
            content = form.get("content", "")
            if fname.endswith(".json") or fname == "ca.py":
                return self.upload_setup(conn, fname, content)
            if fname not in allowed or not content:
                respond(conn, 400, upload_html(self.token, "Invalid file name or empty file.", "warn"))
                return None
            try:
                with open(fname + ".new", "w") as f:
                    f.write(content)
                import ota
                ota.safe_replace(fname + ".new", fname)
            except (OSError, ImportError, AttributeError) as e:
                respond(conn, 500, upload_html(self.token, "Write failed: %s" % esc(e), "warn"))
                return None
            respond(conn, 200, upload_html(
                self.token, "Saved %s (backup in %s.bak). Click Restart to apply." % (esc(fname), esc(fname))))
            return None
        if path == "/action":
            return self.action(conn, form.get("do", ""))
        respond(conn, 404, "")
        return None

    def get(self, conn, path):
        if path == "/":
            respond(conn, 200, page("Lite node", STATUS_PAGE.replace("@TOKEN@", self.token)))
        elif path == "/api/status":
            s = self.status()
            s["next_reading_s"] = max(0, ticks_diff(self.deadline, ticks_ms()) // 1000) if self.deadline is not None else None
            respond(conn, 200, json.dumps(s), "application/json")
        elif path == "/settings":
            respond(conn, 200, settings_html(self.config, self.token))
        elif path == "/upload":
            respond(conn, 200, upload_html(self.token))
        else:
            respond(conn, 404, "")
        return None

    def upload_setup(self, conn, fname, content):
        """pico-setup.json (station settings + certificate) or ca.py on its own."""
        try:
            if fname == "ca.py":
                changes, ca_text = {}, ca_py(ca_from_py(content))
            else:
                changes, ca_text = setup_changes(content)
                # Without its own WEB_PASSWORD this page's login is the MQTT password,
                # which the setup file replaces: keep the login the same as now.
                if len(getattr(self.config, "WEB_PASSWORD", "") or "") < 8:
                    changes["WEB_PASSWORD"] = self.expected.decode().split(":", 1)[1]
        except ValueError as e:
            respond(conn, 400, upload_html(self.token, "Nothing saved: %s." % esc(e), "warn"))
            return None
        try:
            write_text("ca.py", ca_text)
            if changes:
                write_config(self.path, changes)
        except OSError as e:
            respond(conn, 500, upload_html(self.token, "Write failed: %s" % esc(e), "warn"))
            return None
        for k, v in changes.items():
            setattr(self.config, k, v)
        what = "the certificate (ca.py)"
        if changes:
            what = "the station settings (%s:%s, topic %s) and the certificate" % (
                esc(changes["MQTT_HOST"]), esc(changes["MQTT_PORT"]), esc(changes["MQTT_TOPIC"]))
        respond(conn, 200, upload_html(
            self.token, "Saved %s. Click Restart to apply. You can delete the setup file now." % what))
        return None

    def save(self, conn, form):
        changes, errors = form_changes(self.config, form)
        if errors:
            respond(conn, 400, settings_html(self.config, self.token, form, errors,
                                             "Nothing saved: fix the settings marked below.", "warn"))
            return None
        if changes:
            try:
                write_config(self.path, changes)
            except OSError as e:
                respond(conn, 500, settings_html(self.config, self.token, form, None,
                                                 "Couldn't write config.py: %s" % esc(e), "warn"))
                return None
            # Show the new values straight away; they're used after the restart.
            for k, v in changes.items():
                if v is AUTO:
                    try:
                        delattr(self.config, k)
                    except AttributeError:
                        pass
                else:
                    setattr(self.config, k, v)
            notice = "Saved %d setting%s. Restart the node to use them." % (len(changes), "" if len(changes) == 1 else "s")
        else:
            notice = "Nothing changed."
        respond(conn, 200, settings_html(self.config, self.token, None, None, notice))
        return None

    def action(self, conn, what):
        if what == "reading":
            respond(conn, 303, "", extra="Location: /\r\n")
            return "reading"
        if what == "restart":
            respond(conn, 200, page("Restarting", "<p>Restarting. This page will be back in about "
                                                  "half a minute: <a href=\"/\">reload it</a>.</p>"))
            return "reboot"
        fn = self.actions.get(what)
        if fn is None:
            respond(conn, 400, "")
            return None
        result = fn()
        if what == "test" and result:
            ok, msg = result
            respond(conn, 200, page("Connection test",
                                    '<header><h1>Connection test</h1><a href="/">Status</a></header>'
                                    '<div class="msg %s">%s</div><p><a href="/">Back to the status page</a></p>'
                                    % ("good" if ok else "warn", esc(msg))))
            return None
        respond(conn, 303, "", extra="Location: /\r\n")
        return None
