"""The WebSocket protocol (RFC 6455) on the standard library's HTTP server."""

import base64
import hashlib
import socket
import struct
import threading

MAGIC = b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
TEXT, BINARY, CLOSE, PING, PONG = 1, 2, 8, 9, 10
MAX_MESSAGE = 1 << 20


class SocketClosed(Exception):
    pass


def accept_key(key):
    return base64.b64encode(hashlib.sha1(key.encode() + MAGIC, usedforsecurity=False).digest()).decode()


def wants(headers):
    return headers.get("Upgrade", "").lower() == "websocket" and "Sec-WebSocket-Key" in headers


class WebSocket:
    """The server's end. ``receive`` belongs to one thread; any thread may ``send``."""

    def __init__(self, handler):
        key = handler.headers.get("Sec-WebSocket-Key", "")
        if handler.headers.get("Sec-WebSocket-Version") != "13" or len(key) > 64:
            raise ValueError("this WebSocket version is not supported")
        self.link, self.stream, self._lock, self.closed = handler.connection, handler.rfile, threading.Lock(), False
        handler.close_connection = True
        reply = "HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
        self.link.settimeout(30)
        self.link.sendall(f"{reply}Sec-WebSocket-Accept: {accept_key(key)}\r\n\r\n".encode())

    def send(self, data, kind=None):
        kind = kind or (TEXT if isinstance(data, str) else BINARY)
        data = data.encode() if isinstance(data, str) else bytes(data)
        size = len(data)
        head = bytes((0x80 | kind,))
        if size < 126:
            head += bytes((size,))
        elif size < 65536:
            head += b"\x7e" + struct.pack("!H", size)
        else:
            head += b"\x7f" + struct.pack("!Q", size)
        try:
            with self._lock:
                self.link.sendall(head + data)
        except (OSError, ValueError) as error:
            self.closed = True
            raise SocketClosed from error

    def _exactly(self, count):
        try:
            data = self.stream.read(count)
        except TimeoutError:
            raise
        except (OSError, ValueError) as error:
            raise SocketClosed from error
        if data is None or len(data) < count:
            raise SocketClosed
        return data

    def _frame(self):
        first, second = self._exactly(2)
        size = second & 127
        if first & 0x70 or not second & 0x80:
            raise SocketClosed  # browsers always mask, and no extension was agreed
        if size == 126:
            size = struct.unpack("!H", self._exactly(2))[0]
        elif size == 127:
            size = struct.unpack("!Q", self._exactly(8))[0]
        if size > MAX_MESSAGE:
            raise SocketClosed
        mask, data = self._exactly(4), self._exactly(size)
        repeated = int.from_bytes((mask * (size // 4 + 1))[:size], "big")
        return first & 0x80, first & 15, (int.from_bytes(data, "big") ^ repeated).to_bytes(size, "big")

    def receive(self):
        """The next message as ``str`` or ``bytes``. Answers pings itself and pings a quiet browser."""
        parts, kind, waiting = [], None, 0
        while True:
            try:
                final, code, data = self._frame()
            except TimeoutError:
                waiting += 1
                if waiting > 3:
                    raise SocketClosed from None
                self.send(b"", PING)
                continue
            waiting = 0
            if code == CLOSE:
                self.close()
                raise SocketClosed
            if code == PING:
                self.send(data, PONG)
            elif code in (TEXT, BINARY, 0):
                if (code == 0) == (kind is None):
                    raise SocketClosed
                kind = code or kind
                parts.append(data)
                if sum(map(len, parts)) > MAX_MESSAGE:
                    raise SocketClosed
                if final:
                    whole = b"".join(parts)
                    try:
                        return whole.decode() if kind == TEXT else whole
                    except UnicodeDecodeError:
                        raise SocketClosed from None

    def close(self, code=1000, reason=""):
        if not self.closed:
            try:
                self.send(struct.pack("!H", code) + reason.encode()[:100], CLOSE)
            except SocketClosed:
                pass
            self.closed = True
            try:
                self.link.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
