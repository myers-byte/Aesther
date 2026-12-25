"""The WebSocket protocol (RFC 6455) on the standard library's HTTP server."""

import base64
import hashlib
import select
import socket
import ssl
import struct
import threading
import time

MAGIC = b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
TEXT, BINARY, CLOSE, PING, PONG = 1, 2, 8, 9, 10
MAX_MESSAGE = 1 << 20
WAIT = 30.0


class SocketClosed(Exception):
    pass


def accept_key(key):
    return base64.b64encode(hashlib.sha1(key.encode() + MAGIC, usedforsecurity=False).digest()).decode()


def wants(headers):
    return headers.get("Upgrade", "").lower() == "websocket" and "Sec-WebSocket-Key" in headers


class WebSocket:
    """The server's end. ``receive`` belongs to one thread; any thread may ``send``.

    The connection never waits by itself: one thread may be reading while another writes, and TLS allows only one of
    them inside it at a time. So each takes the lock for a moment, and does its waiting outside.
    """

    def __init__(self, handler):
        key = handler.headers.get("Sec-WebSocket-Key", "")
        if handler.headers.get("Sec-WebSocket-Version") != "13" or len(key) > 64:
            raise ValueError("this WebSocket version is not supported")
        self.link, self.closed = handler.connection, False
        self._lock, self._whole, self._read = threading.Lock(), threading.Lock(), bytearray()
        handler.close_connection = True
        reply = "HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
        self.link.settimeout(WAIT)
        self.link.sendall(f"{reply}Sec-WebSocket-Accept: {accept_key(key)}\r\n\r\n".encode())
        self.link.setblocking(False)

    def _when(self, act, usual):
        """Do it as soon as the connection is ready for it."""
        end = time.monotonic() + WAIT
        while True:
            try:
                with self._lock:
                    return act()
            except ssl.SSLWantReadError:
                event = select.POLLIN
            except ssl.SSLWantWriteError:
                event = select.POLLOUT
            except BlockingIOError:
                event = usual
            except (OSError, ValueError) as error:
                raise SocketClosed from error
            left = end - time.monotonic()
            if left <= 0:
                raise TimeoutError
            poll = select.poll()
            try:
                poll.register(self.link, event)
                poll.poll(left * 1000)
            except (OSError, ValueError) as error:  # closed meanwhile
                raise SocketClosed from error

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
        with self._whole:  # frames never mix
            left = memoryview(head + data)
            try:
                while left:
                    left = left[self._when(lambda rest=left: self.link.send(rest), select.POLLOUT) :]
            except (SocketClosed, TimeoutError) as error:
                self.closed = True
                raise SocketClosed from error

    def _exactly(self, count):
        while len(self._read) < count:
            data = self._when(lambda: self.link.recv(65536), select.POLLIN)
            if not data:
                raise SocketClosed
            self._read += data
        data = bytes(self._read[:count])
        del self._read[:count]
        return data

    def _frame(self):
        first, second = self._exactly(2)  # only a pause between frames may last
        try:
            return self._rest(first, second)
        except TimeoutError as error:
            raise SocketClosed from error

    def _rest(self, first, second):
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
