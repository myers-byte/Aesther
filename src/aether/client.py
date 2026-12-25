"""A small client for the AETHER API, using only the standard library.

from aether.client import Client
aether = Client()                       # http://127.0.0.1:8787, token from AETHER_OPERATOR_TOKEN
aether.guest("web", "checkpoint", name="before")
aether.run_job("machine_up", {"machine": {"name": "web", "os": "debian"}})
"""

import json
import os
import re
import ssl
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

SETTINGS = Path("/etc/aether/aether.env")


class ApiError(RuntimeError):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def _saved_token():
    try:
        found = re.search(r"^AETHER_OPERATOR_TOKEN=(\S+)", SETTINGS.read_text(), re.M)
    except OSError:
        return ""
    return found[1] if found else ""


class Client:
    """``ca_file`` names the certificate to trust for an https address that signs its own."""

    def __init__(self, url="http://127.0.0.1:8787", token=None, timeout=120, ca_file=None):
        self.url, self.timeout = url.rstrip("/"), timeout
        self._tls = ssl.create_default_context(cafile=ca_file) if url.startswith("https:") else None
        self.token = token or os.environ.get("AETHER_OPERATOR_TOKEN") or _saved_token()

    def request(self, method, path, body=None):
        headers = {"Authorization": f"Bearer {self.token}"} if self.token else {}
        data = None
        if method == "POST":
            data, headers["Content-Type"] = json.dumps(body or {}).encode(), "application/json"
        try:
            with urlopen(
                Request(self.url + path, data, headers, method=method), timeout=self.timeout, context=self._tls
            ) as answer:
                return json.load(answer)
        except HTTPError as error:
            text = error.read()
            try:
                message = json.loads(text)["error"]
            except (ValueError, KeyError, TypeError):
                message = f"HTTP {error.code}"
            raise ApiError(error.code, message) from None

    def get(self, path):
        return self.request("GET", path)

    def post(self, path, /, **body):
        return self.request("POST", path, body)

    def guests(self):
        return self.get("/api/vms")["instances"]

    def guest(self, name, action, /, **options):
        return self.post(f"/api/vms/{name}/{action}", **options)

    def run_job(self, kind, payload=None, timeout=3600, poll=0.5, **options):
        """Submit a job, wait for it and return its result."""
        job = self.post("/api/jobs", kind=kind, payload=payload or {}, **options)["id"]
        limit = time.monotonic() + timeout
        while time.monotonic() < limit:
            state = self.get(f"/api/jobs/{job}")
            if state["status"] == "completed":
                return state["result"]
            if state["status"] in ("failed", "cancelled"):
                raise ApiError(409, state.get("error") or f"the job was {state['status']}")
            time.sleep(poll)
        raise TimeoutError(f"job {job} is still {state['status']}")
