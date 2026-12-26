# Security

## Reporting a problem

Please open a private security advisory on this repository (Security → Advisories → Report a vulnerability) rather than a public issue.

## Threat model

The station is meant for a home or lab network. The design assumes:

- Other devices on the LAN may be untrusted, so all network traffic is authenticated and encrypted (HTTPS, MQTT over TLS).
- The dashboard should not be exposed directly to the internet. For remote access, use a VPN, or put it behind a reverse proxy with its own authentication and set it to listen on 127.0.0.1 only (the installer offers this).
- Anyone with root on the Pi, or physical access to its SD card, can read everything. Protect the Pi accordingly.

## Measures

| Area | Measure |
|---|---|
| Transport | HTTPS only, TLS 1.2+; port 80 only answers with a redirect to HTTPS, from a separate program with its own throwaway user, no network of its own and no access to readings or settings; MQTT TLS on 8883; plain MQTT bound to 127.0.0.1 only |
| Certificates | Local EC P-256 CA (10 years) and server certificate (825 days, renewed automatically in its last 60 days, or with `weatherctl renew-cert`); private keys mode 0600, root-owned |
| Authentication | Single admin account; scrypt hashes (Werkzeug); constant-time comparisons; no username enumeration via timing |
| Brute force | 5 failures per address in 15 minutes trigger a 15-minute lockout |
| Sessions | Signed `__Host-` cookie, Secure, HttpOnly, SameSite=Strict, 12 h lifetime; new session at login; password change invalidates all sessions |
| CSRF | Per-session token on all POST forms; logout is POST-only |
| Browser hardening | CSP `default-src 'none'` with only local scripts and styles, `frame-ancestors 'none'`, `X-Content-Type-Options`, `Referrer-Policy: no-referrer`, COOP/CORP, `Cache-Control: no-store` on pages and API |
| Input | Request size limit 16 KB; parameterised SQL; range names whitelisted; templates auto-escaped; MQTT payloads parsed with size, type and range checks |
| Processes | Dedicated `weather` system user, no login shell; no Linux capabilities; `NoNewPrivileges`; `ProtectSystem=strict`; private /tmp; device access limited to `/dev/i2c-1` for the sensor service; syscall filtering for the web service |
| Secrets | MQTT password and TLS key delivered via systemd `LoadCredential=` (not in the environment or config file); passwords never passed on command lines |
| Files | Code in /opt/weather is root-owned and not writable by the service; config is root:weather 0640; state is weather-only 0750; auth file and secret key 0600 |
| Exports | Keys in `/etc/weather/exports.secrets`, metrics token and SMB credentials are root-only 0600 files passed via `LoadCredential=`; the uploader runs as `weather` in a sandbox separate from the sensor service; redirects are never followed and services that take a key accept only `https://` URLs; errors are logged without URLs; webhooks are signed (HMAC-SHA256 over timestamp and body) |
| NAS | Mounted on demand by systemd (`nosuid,nodev,noexec`); SMB uses SMB 3.1.1 with encryption by default; the export refuses to write unless the share is mounted, so it never fills the SD card |
| Forecast | The NWS fetcher runs as `weather` in its own sandbox, follows only `https://api.weather.gov` links, caps replies at 4 MB and type-checks and truncates every field before saving; alert text is shown with `textContent`, never as HTML; the indoor display range-checks the MQTT forecast message |
| Dashboard settings | Every value is whitelisted on save and on load; titles are plain text and auto-escaped; the settings file is 0600 |
| Dependencies | Exact versions pinned in `requirements/`; Chart.js bundled locally (no CDN) |

## Known limitations

- The web page asks GitHub once a day whether there's a newer release (`UPDATE_CHECK=0` in `weather.conf` turns that off). It sends nothing about the station, and installs nothing by itself.
- No HSTS header: with a private CA, HSTS can lock you out if the certificate changes. Add it at a reverse proxy if you use a public certificate.
- The login lockout is per process and resets when the web service restarts. Behind a reverse proxy, every client appears as the proxy's address, so one person's failed logins lock everyone out. Rate-limit at the proxy instead.
- The local CA's private key stays on the Pi (root-only) so certificates can be renewed (a weekly timer does it before they run out). Delete `/etc/weather/tls/ca.key` if you would rather manage certificates yourself.
- The Lite node fetches firmware and settings from the station over plain HTTP (port 8080). It checks each file against the manifest, but the manifest comes the same way, so someone already on your network who can pose as the station could send it other firmware.
- Python dependencies are pinned by version, not by hash.
- Weather Underground, PWSweather and WOW take the station key as a URL parameter (their API design). It is only ever sent over HTTPS and never logged.
- NFS has no user authentication of its own: restrict the export to the station's IP address on the NAS.
- The Prometheus token is a shared secret in the scraper's config; anyone with it can read current readings (nothing else).
