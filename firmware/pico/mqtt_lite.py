# Tiny MQTT 3.1.1 publisher for MicroPython (also runs under CPython for tests).
# Connect (optionally over TLS), publish QoS 1 messages, disconnect. Nothing else:
# the Lite node only ever sends.
import socket
import struct

try:
    import ssl
except ImportError:  # pragma: no cover
    ssl = None


class MQTTError(OSError):
    pass


def _varlen(n):
    out = bytearray()
    while True:
        b = n % 128
        n //= 128
        out.append(b | 0x80 if n else b)
        if not n:
            return bytes(out)


def _str(s):
    b = s.encode() if isinstance(s, str) else s
    return struct.pack("!H", len(b)) + b


def pem_to_der(pem):
    """CA certificate from PEM text to DER bytes (what mbedTLS on the Pico wants)."""
    import binascii
    lines = [ln.strip() for ln in pem.strip().splitlines()]
    body = "".join(ln for ln in lines if ln and not ln.startswith("-----"))
    return binascii.a2b_base64(body)


class Client:
    def __init__(self, client_id, host, port=8883, user=None, password=None,
                 ca_der=None, server_name=None, timeout=10):
        self.client_id = client_id
        self.host = host
        self.port = port
        self.user = user
        self.password = password
        self.ca_der = ca_der
        self.server_name = server_name or host
        self.timeout = timeout
        self.sock = None
        self.pid = 0

    def _recv(self, n):
        buf = b""
        while len(buf) < n:
            chunk = self.sock.read(n - len(buf)) if hasattr(self.sock, "read") else self.sock.recv(n - len(buf))
            if not chunk:
                raise MQTTError("connection closed by broker")
            buf += chunk
        return buf

    def _send(self, data):
        if hasattr(self.sock, "write"):
            view = memoryview(data)
            while view:
                n = self.sock.write(view)
                view = view[n:]
        else:
            self.sock.sendall(data)

    def connect(self):
        addr = socket.getaddrinfo(self.host, self.port, 0, socket.SOCK_STREAM)[0][-1]
        s = socket.socket()
        s.settimeout(self.timeout)
        s.connect(addr)
        if self.ca_der is not None:
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            ctx.verify_mode = ssl.CERT_REQUIRED
            if hasattr(ctx, "check_hostname"):
                ctx.check_hostname = True
            ctx.load_verify_locations(cadata=self.ca_der)
            s = ctx.wrap_socket(s, server_hostname=self.server_name)
        self.sock = s
        flags = 0x02  # clean session
        payload = _str(self.client_id)
        if self.user:
            flags |= 0x80
            payload += _str(self.user)
            if self.password:
                flags |= 0x40
                payload += _str(self.password)
        var = _str("MQTT") + bytes([4, flags]) + struct.pack("!H", 30)
        body = var + payload
        self._send(b"\x10" + _varlen(len(body)) + body)
        resp = self._recv(4)
        if resp[0] != 0x20 or resp[1] != 0x02:
            raise MQTTError("bad CONNACK")
        if resp[3] != 0:
            raise MQTTError("broker refused the login (code %d)" % resp[3])

    def publish(self, topic, msg, retain=False):
        """QoS 1 publish; returns once the broker has acknowledged it."""
        self.pid = self.pid % 65535 + 1
        if isinstance(msg, str):
            msg = msg.encode()
        body = _str(topic) + struct.pack("!H", self.pid) + msg
        self._send(bytes([0x32 | (1 if retain else 0)]) + _varlen(len(body)) + body)
        while True:
            hdr = self._recv(2)
            if hdr[0] == 0x40 and hdr[1] == 0x02:
                if struct.unpack("!H", self._recv(2))[0] == self.pid:
                    return
            else:  # skip anything else (shouldn't happen for a publish-only client)
                self._recv(hdr[1])

    def disconnect(self):
        try:
            self._send(b"\xe0\x00")
        finally:
            try:
                self.sock.close()
            except Exception:
                pass
            self.sock = None
