"""A browser's side of the console: requests with a session cookie, and live connections."""

import base64
import contextlib
import json
import os
import re
import socket
import ssl
import struct
import subprocess
import sys
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPSHandler, Request, build_opener

ROOT = Path(__file__).resolve().parents[1]


def free_port():
    with socket.create_server(("127.0.0.1", 0)) as free:
        return free.getsockname()[1]


class Browser:
    def __init__(self, base):
        self.base, self.cookie = base, ""
        self.tls = ssl._create_unverified_context()  # its certificate is its own
        self.open = build_opener(HTTPSHandler(context=self.tls)).open

    def ask(self, path, data=None, headers=None):
        """The status and the answer."""
        sent = {"Content-Type": "application/json", "Origin": self.base, "Cookie": self.cookie, **(headers or {})}
        body = None if data is None else json.dumps(data).encode()
        try:
            with self.open(Request(self.base + path, body, sent), timeout=120) as answer:
                if found := re.match(r"([^;]+);", answer.headers.get("Set-Cookie", "")):
                    self.cookie = found[1]
                return answer.status, json.loads(answer.read())
        except HTTPError as error:
            return error.code, json.loads(error.read())

    def live(self, path, origin=None):
        return Live(self, path, origin)


class Live:
    def __init__(self, browser, path, origin=None):
        place = urlsplit(browser.base)
        self.link = socket.create_connection((place.hostname, place.port), timeout=120)
        if place.scheme == "https":
            self.link = browser.tls.wrap_socket(self.link, server_hostname=place.hostname)
        key = base64.b64encode(os.urandom(16)).decode()
        lines = [f"GET {path} HTTP/1.1", f"Host: {place.netloc}", "Upgrade: websocket", "Connection: Upgrade"]
        lines += [f"Sec-WebSocket-Key: {key}", "Sec-WebSocket-Version: 13", f"Cookie: {browser.cookie}"]
        self.link.sendall("\r\n".join([*lines, f"Origin: {origin or browser.base}", "", ""]).encode())
        self.stream = self.link.makefile("rb")
        self.status = int(self.stream.readline().split()[1])
        while self.stream.readline().strip():
            pass
        self.text, self.people = "", []

    def send(self, data):
        kind, data = (1, data.encode()) if isinstance(data, str) else (2, data)
        mask = os.urandom(4)
        size = bytes((0x80 | len(data),)) if len(data) < 126 else b"\xfe" + struct.pack("!H", len(data))
        self.link.sendall(bytes((0x80 | kind,)) + size + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))

    def receive(self):
        first, size = self.stream.read(2)
        size = {126: ("!H", 2), 127: ("!Q", 8)}.get(size, size)
        if isinstance(size, tuple):
            size = struct.unpack(size[0], self.stream.read(size[1]))[0]
        return first & 15, self.stream.read(size)

    def company(self, names):
        """Read on until exactly these people are here."""
        while {person["name"] for person in self.people} != names:
            kind, data = self.receive()
            assert kind != 8, f"closed: {data!r} while waiting for {names}"
            if kind == 1:
                self.people = json.loads(data)["people"]
            elif kind == 2:
                self.text += data.decode(errors="replace")

    def wait(self, wanted, seconds=90):
        end = time.monotonic() + seconds
        while wanted not in self.text:
            assert time.monotonic() < end, f"never saw {wanted!r} in {self.text[-2000:]!r}"
            kind, data = self.receive()
            assert kind != 8, f"closed: {data!r} after {self.text[-2000:]!r}"
            if kind == 1:
                self.people = json.loads(data)["people"]
            elif kind == 2:
                self.text += data.decode(errors="replace")
        before, _, self.text = self.text.partition(wanted)
        return before


class Aether:
    """A whole control plane, started as a user starts it."""

    def __init__(self, folder, **settings):
        self.folder, self.port, self.share = folder, free_port(), free_port()
        self.base, self.shared_base = f"http://127.0.0.1:{self.port}", f"https://127.0.0.1:{self.share}"
        clean = {key: value for key, value in os.environ.items() if not key.startswith("AETHER_") or "REQUIRE" in key}
        settings = {"AETHER_DATA_DIR": str(folder), "AETHER_API_PORT": str(self.port), **settings}
        self.log = (folder / "log").open("ab")
        self.process = subprocess.Popen(
            [sys.executable, "-m", "aether.api"],
            env={**clean, "PYTHONPATH": str(ROOT / "src"), "PYTHONUNBUFFERED": "1", **settings},
            stdout=self.log,
            stderr=self.log,
        )
        self.wait_ready()

    def wait_ready(self):
        browser = Browser(self.base)
        for _ in range(300):
            assert self.process.poll() is None, (self.folder / "log").read_text()[-3000:]
            try:
                if browser.ask("/api/health")[0] in (200, 503):
                    return
            except OSError:
                pass
            time.sleep(0.1)
        raise AssertionError((self.folder / "log").read_text()[-3000:])

    def stop(self):
        self.process.terminate()
        try:
            self.process.wait(30)
        finally:
            self.process.kill()
            self.log.close()
            for state in self.folder.glob("labs/*/state.json"):  # a test that failed leaves its kernel running
                with contextlib.suppress(OSError):
                    os.kill(json.loads(state.read_text())["pid"], 15)
