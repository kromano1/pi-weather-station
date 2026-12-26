"""Send http:// visitors to the HTTPS page.

systemd holds port 80 (weather-redirect.socket) and starts this when a browser
connects; after a few quiet minutes it stops again, so it uses no memory while nobody
needs it. It serves nothing itself and has no access to the readings or settings.
"""
from __future__ import annotations

import os
import re
import socket
import socketserver
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler
from urllib.parse import quote

IDLE = 300.0          # seconds without a visitor before stopping
_HOST = re.compile(r"(\[[0-9A-Fa-f:.]{2,45}\]|[A-Za-z0-9._-]{1,253})(:[0-9]{1,5})?")


def target(host: str | None, path: str, port: int, fallback: str) -> str:
    """The HTTPS address for a request: the same name and path, on the HTTPS port.
    `fallback` (this Pi's address) stands in for a missing or odd Host header."""
    m = _HOST.fullmatch(host or "")
    name = m.group(1) if m else fallback
    if not path.startswith("/"):          # "GET http://elsewhere/ HTTP/1.1", or "*"
        path = "/"
    # Anything that doesn't belong in an address is escaped, so it can't end the header.
    path = quote(path, safe="/?&=%:@!$'()*+,;~-._[]", encoding="latin-1")
    return f"https://{name}{'' if port == 443 else f':{port}'}{path}"


class Handler(BaseHTTPRequestHandler):
    timeout = 10              # for a client that connects and says nothing
    server_version = "weather"
    sys_version = ""

    def do_GET(self):
        self.server.last = time.monotonic()
        url = target(self.headers.get("Host"), self.path, self.server.https_port,
                     self.connection.getsockname()[0])
        # Not a permanent redirect: browsers remember those, and the port can be changed.
        self.send_response(302)
        self.send_header("Location", url)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", "0")
        self.end_headers()

    do_HEAD = do_GET

    def log_message(self, *args):
        pass                  # the web page keeps the access log


class Server(socketserver.ThreadingMixIn, socketserver.TCPServer):
    """Serves on a socket that is already open and listening."""
    daemon_threads = True

    def __init__(self, sock: socket.socket, https_port: int, idle: float = IDLE):
        socketserver.BaseServer.__init__(self, sock.getsockname(), Handler)
        self.socket, self.https_port, self.idle = sock, https_port, idle
        self.last = time.monotonic()

    def service_actions(self):            # called about twice a second
        if self.idle and time.monotonic() - self.last > self.idle:
            self.idle = 0
            threading.Thread(target=self.shutdown, daemon=True).start()

    def handle_error(self, request, client_address):
        pass                  # a client that hung up; nothing to act on


def https_port(value: str | None) -> int:
    return int(value) if value and value.isdecimal() and 0 < int(value) < 65536 else 443


def main() -> int:
    if os.environ.get("LISTEN_PID") != str(os.getpid()) or os.environ.get("LISTEN_FDS") != "1":
        print("weather-redirect is started by systemd (weather-redirect.socket)", file=sys.stderr)
        return 2
    with Server(socket.socket(fileno=3), https_port(os.environ.get("WEB_PORT"))) as server:
        server.serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
