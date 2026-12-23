"""Shared test helpers."""

import json
import re
import threading
from http.server import ThreadingHTTPServer
from urllib.error import HTTPError
from urllib.request import Request, urlopen

TOKEN = "test-operator-secret"


def flat_source(path):
    """Return source text with wrapping collapsed, so checks do not depend on line breaks."""
    return re.sub(r"\s+", " ", path.read_text(encoding="utf-8"))


class LiveServer:
    """Run the real request handler on an ephemeral loopback port."""

    def __init__(self, handler):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.thread = threading.Thread(target=self.server.serve_forever, args=(0.01,), daemon=True)
        self.thread.start()
        self.origin = f"http://127.0.0.1:{self.server.server_port}"

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=3)

    def request(self, method, path, body=None, token=None, **headers):
        """Return ``(status, headers, body bytes)`` without raising on HTTP errors."""
        data = json.dumps(body if body is not None else {}).encode() if method == "POST" else None
        if token:
            headers["Authorization"] = "Bearer " + token
        try:
            with urlopen(
                Request(self.origin + path, data=data, headers=headers, method=method), timeout=15
            ) as response:
                return response.status, response.headers, response.read()
        except HTTPError as error:
            with error:
                return error.code, error.headers, error.read()

    def json(self, method, path, body=None, token=None, **headers):
        status, _, payload = self.request(method, path, body, token, **headers)
        return status, json.loads(payload)
