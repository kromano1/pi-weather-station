"""MQTT client setup shared by the publisher and the display."""
from __future__ import annotations

import socket
import ssl

import paho.mqtt.client as mqtt

from .config import MqttConfig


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
    return client
