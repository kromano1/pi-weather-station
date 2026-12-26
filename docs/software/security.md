# Security

<sub>[Docs](../README.md) › Software › Security</sub>

Designed for a home or lab network. Details are in [SECURITY.md](../../SECURITY.md). In summary:

- **HTTPS only** (TLS 1.2+); port 80 does nothing but send browsers on to the HTTPS page. It uses a private CA or your own certificate. The key is root-only and passed to the service through systemd credentials.
- **Login required** for every page and API call. Passwords are hashed with scrypt; failed logins lock an address out for 15 minutes after 5 attempts.
- **Sessions:** `__Host-` cookie with `Secure`, `HttpOnly` and `SameSite=Strict`, 12-hour expiry, new session at login, and all sessions are signed out when the password changes.
- **CSRF tokens** on every form; strict **Content-Security-Policy** (no inline scripts, no third-party resources; Chart.js is bundled).
- **Least privilege:** each service runs as an unprivileged `weather` user with no capabilities, a read-only filesystem, and systemd sandboxing. The sensor service can only reach `/dev/i2c-1`.
- **MQTT:** the built-in broker requires a login, uses TLS on the LAN (port 8883), allows plain connections only from localhost, and restricts each account to its topic with ACLs. Display messages are validated and range-checked before use.
- **Secrets stay out of config files and process lists:** the MQTT password is passed through systemd credentials, and passwords are piped on stdin.
- **Exports:** API keys and passwords are root-only files passed to the uploader through systemd credentials, never shown in the web page. Uploads run in their own sandboxed service, never follow redirects, and send keys only over HTTPS. The NAS job refuses to write unless the share is really mounted.
- Optional **ufw firewall:** SSH stays open; the dashboard and MQTT are limited to the networks you choose.
