"""MQTT client setup shared by the publisher and the display."""
from __future__ import annotations

import functools
import logging
import socket
import ssl

import paho.mqtt.client as mqtt

from .config import MqttConfig


log = logging.getLogger("weather-mqtt")


def safe(fn):
    """A callback that logs its errors. Left to escape, an error in a callback ends
    paho's network thread: the program looks alive but never hears from the broker again."""
    @functools.wraps(fn)
    def wrapped(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except Exception:
            log.exception("error handling an MQTT event")
            return None
    return wrapped


def make_client(cfg: MqttConfig, role: str) -> mqtt.Client:
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                         client_id=f"weather-{role}-{socket.gethostname()}")
    if cfg.username:
        client.username_pw_set(cfg.username, cfg.password or None)
    if cfg.tls:
        # Verifies the broker certificate and hostname. Use MQTT_CA_FILE for a
        # private CA; otherwise the system trust store is used.
        ctx = ssl.create_default_context(cafile=cfg.ca_file or None)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        client.tls_set_context(ctx)
    client.reconnect_delay_set(min_delay=2, max_delay=120)
    client.suppress_exceptions = True      # callbacks not wrapped in safe()
    return client
