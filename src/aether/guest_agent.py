"""Restricted QEMU Guest Agent client over a per-VM Unix socket.

Only explicitly allowlisted read-only QGA commands are exposed. No arbitrary
guest command execution, file transfer, freeze/thaw, or shutdown is permitted.
"""

import json
import socket
from pathlib import Path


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
        if not 0.1 <= self.timeout <= 10:
            raise GuestAgentError("Guest-agent timeout must be between 0.1 and 10 seconds")

    def request(self, command):
        if not isinstance(command, str) or command not in READ_ONLY_COMMANDS:
            raise GuestAgentError("Guest-agent command is not in the read-only allowlist")
        request = json.dumps({"execute": command}, separators=(",", ":")).encode("utf-8") + b"\n"
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as channel:
                channel.settimeout(self.timeout)
                channel.connect(str(self.socket_path))
                channel.sendall(request)
                with channel.makefile("rb") as stream:
                    raw = stream.readline(MAX_RESPONSE_BYTES + 1)
            if not raw:
                raise GuestAgentError("Guest-agent socket closed without a response")
            if len(raw) > MAX_RESPONSE_BYTES:
                raise GuestAgentError("Guest-agent response exceeded the 1 MiB limit")
            response = json.loads(raw.decode("utf-8"))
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
            return {"available": True, "command": command, "result": response["return"]}
        except (OSError, UnicodeError, json.JSONDecodeError) as error:
            raise GuestAgentError(f"Guest-agent is unavailable: {error}") from None
