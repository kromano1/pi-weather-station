"""Sending readings to other places: weather networks, home-lab tools and a NAS.

Configuration lives in /etc/weather/exports.conf (set with `weatherctl exports`).
API keys and passwords live in /etc/weather/exports.secrets (root-only) and
reach the service through systemd's LoadCredential=, never the environment.
"""
