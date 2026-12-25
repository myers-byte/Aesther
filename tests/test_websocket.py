"""One connection, read and written by different threads, quiet for a long time, with and without TLS."""

import os
import socket
import ssl
import struct
import threading
import types

import pytest

from aether import websocket
from aether.security import self_signed
from aether.websocket import SocketClosed, WebSocket


def pair(tmp_path, tls):
    ours, theirs = socket.socketpair()
    if tls:
        certificate, key = tmp_path / "tls.crt", tmp_path / "tls.key"
        self_signed(certificate, key, "localhost")
        server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        server.minimum_version = ssl.TLSVersion.TLSv1_3
        server.load_cert_chain(certificate, key)
        client = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        client.minimum_version = ssl.TLSVersion.TLSv1_3
        client.check_hostname, client.verify_mode = False, ssl.CERT_NONE
        found = {}
        side = threading.Thread(target=lambda: found.update(it=client.wrap_socket(theirs)))
        side.start()
        ours = server.wrap_socket(ours, server_side=True)
        side.join()
        theirs = found["it"]
    headers = {"Sec-WebSocket-Version": "13", "Sec-WebSocket-Key": "a" * 24}
    ours = WebSocket(types.SimpleNamespace(headers=headers, connection=ours))
    stream = theirs.makefile("rb")
    while stream.readline().strip():
        pass
    return ours, theirs, stream


def frame(data, kind=2):
    mask = os.urandom(4)
    size = bytes((0x80 | len(data),)) if len(data) < 126 else b"\xfe" + struct.pack("!H", len(data))
    return bytes((0x80 | kind,)) + size + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data))


def read(stream):
    first, size = stream.read(2)
    if size == 126:
        size = struct.unpack("!H", stream.read(2))[0]
    elif size == 127:
        size = struct.unpack("!Q", stream.read(8))[0]
    return first & 15, stream.read(size)


@pytest.mark.parametrize("tls", [False, True])
def test_a_quiet_connection_stays_open(tmp_path, monkeypatch, tls):
    monkeypatch.setattr(websocket, "WAIT", 0.2)
    ours, theirs, stream = pair(tmp_path, tls)
    said = []
    reader = threading.Thread(target=lambda: said.append(ours.receive()))
    reader.start()
    for _ in range(6):  # each is a wait that ran out; the browser answers the ping
        assert read(stream) == (9, b"")
        theirs.sendall(frame(b"", 10))
    theirs.sendall(frame(b"still here"))
    reader.join(5)
    assert said == [b"still here"]


@pytest.mark.parametrize("tls", [False, True])
def test_reading_and_writing_at_once(tmp_path, tls):
    ours, theirs, stream = pair(tmp_path, tls)
    count, big = 400, os.urandom(40000)

    def write():
        for number in range(count):
            ours.send(struct.pack("!I", number) + big[: number * 97])

    def their_words():
        for number in range(count):
            theirs.sendall(frame(struct.pack("!I", number) + big[: number * 13]))

    got = []
    reader = threading.Thread(target=lambda: got.extend(ours.receive() for _ in range(count)), daemon=True)
    reader.start()
    threading.Thread(target=write, daemon=True).start()
    if tls:  # the browser's end here must not be used by two threads at once either
        for number in range(count):
            theirs.sendall(frame(struct.pack("!I", number) + big[: number * 13]))
            assert read(stream) == (2, struct.pack("!I", number) + big[: number * 97])
    else:
        threading.Thread(target=their_words, daemon=True).start()
        for number in range(count):
            assert read(stream) == (2, struct.pack("!I", number) + big[: number * 97])
    reader.join(20)
    assert got == [struct.pack("!I", number) + big[: number * 13] for number in range(count)]


def test_half_a_message_ends_the_connection(tmp_path, monkeypatch):
    monkeypatch.setattr(websocket, "WAIT", 0.2)
    ours, theirs, _ = pair(tmp_path, False)
    theirs.sendall(frame(b"a whole sentence")[:9])
    with pytest.raises(SocketClosed):
        ours.receive()
