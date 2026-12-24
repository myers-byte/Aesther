"""Restricted QEMU Guest Agent client over a per-VM Unix socket.

``request`` is what the API exposes: allowlisted read-only commands, with no guest
command execution, file transfer, freeze/thaw or shutdown. ``exchange`` is internal;
only ``timelines`` uses it, to run trial commands inside disposable branches.
"""

import json
import secrets
import socket
from pathlib import Path

from .untrusted import read_json


class GuestAgentError(RuntimeError):
    pass


READ_ONLY_COMMANDS = {
    "guest-ping",
    "guest-info",
    "guest-get-osinfo",
    "guest-network-get-interfaces",
}
MAX_RESPONSE_BYTES = 1024 * 1024


class GuestAgentClient:
    def __init__(self, socket_path, timeout=2.0):
        self.socket_path = Path(socket_path)
        self.timeout = float(timeout)
        if not 0.1 <= self.timeout <= 120:
            raise GuestAgentError("Guest-agent timeout must be between 0.1 and 120 seconds")

    def request(self, command):
        if not isinstance(command, str) or command not in READ_ONLY_COMMANDS:
            raise GuestAgentError("Guest-agent command is not in the read-only allowlist")
        return {"available": True, "command": command, "result": self.exchange(command)}

    def exchange(self, command, arguments=None):
        message = {"execute": command, **({"arguments": arguments} if arguments else {})}
        request = json.dumps(message, separators=(",", ":")).encode("utf-8") + b"\n"
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as channel:
                channel.settimeout(self.timeout)
                channel.connect(str(self.socket_path))
                with channel.makefile("rb") as stream:
                    self._synchronise(channel, stream)
                    channel.sendall(request)
                    raw = stream.readline(MAX_RESPONSE_BYTES + 1)
            if not raw:
                raise GuestAgentError("Guest-agent socket closed without a response")
            if len(raw) > MAX_RESPONSE_BYTES:
                raise GuestAgentError("Guest-agent response exceeded the 1 MiB limit")
            response = read_json(raw.decode("utf-8"))
            if not isinstance(response, dict):
                raise GuestAgentError("Guest-agent returned a malformed response")
            if "error" in response:
                error = response["error"]
                if not isinstance(error, dict):
                    raise GuestAgentError("Guest-agent returned a malformed error")
                raise GuestAgentError(
                    "Guest-agent {}: {}".format(error.get("class", "error"), error.get("desc", "unknown error"))
                )
            if "return" not in response:
                raise GuestAgentError("Guest-agent response has no return value")
            return response["return"]
        except (OSError, ValueError) as error:
            raise GuestAgentError(f"Guest-agent is unavailable: {error}") from None

    @staticmethod
    def _synchronise(channel, stream):
        """Skip late answers to earlier requests that timed out, so none is taken for the answer to this one."""
        number = secrets.randbelow(1 << 31)
        ask = json.dumps({"execute": "guest-sync-delimited", "arguments": {"id": number}}).encode()
        channel.sendall(b"\xff" + ask + b"\n")  # 0xFF makes the agent forget a half-sent request
        skipped = 0
        while skipped <= MAX_RESPONSE_BYTES:
            line = stream.readline(MAX_RESPONSE_BYTES + 1)
            if not line:
                raise GuestAgentError("Guest-agent socket closed without a response")
            skipped += len(line)
            _, marker, answer = line.rpartition(b"\xff")
            if marker and read_json(answer) == {"return": number}:
                return
        raise GuestAgentError("Guest-agent did not answer the synchronisation request")
