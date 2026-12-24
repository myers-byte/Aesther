"""Lets a guest use this computer's local AI model, without giving it the network.

The guest sees http://10.0.2.100/v1/chat/completions. QEMU hands each connection to ``relay`` below, which reaches
only this guest's own socket. The gate counts tokens per guest and refuses text that holds secrets, in either
direction. It records how much was used and why something was refused, never what was said.
"""

import json
import re
import socket
import socketserver
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler
from pathlib import Path

ADDRESS = "10.0.2.100"
MAX_BODY = 256 * 1024
USUAL_TOKENS = 200_000
SECRETS = {
    "private key": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "cloud access key": re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    "service token": re.compile(
        r"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_\w{60,}|xox[abprs]-[\w-]{20,}|sk_live_\w{20,})"
    ),
    "signed login token": re.compile(r"\beyJ[\w-]{10,}\.eyJ[\w-]{10,}\.[\w-]{20,}"),
}
CARD = re.compile(r"(?<![\d.])(?:\d[ -]?){12,18}\d(?![\d.])")


def _is_card(digits):
    total = 0
    for place, digit in enumerate(reversed(digits)):
        value = int(digit) * (1 + place % 2)
        total += value - 9 if value > 9 else value
    return total % 10 == 0 and len(set(digits)) > 1


def secrets_in(text):
    """Names of the kinds of secret found. A net for accidents, not a wall: encoded secrets get through."""
    found = [name for name, pattern in SECRETS.items() if pattern.search(text)]
    if any(_is_card(re.sub(r"\D", "", item)) for item in CARD.findall(text)):
        found.append("payment card number")
    return found


def forward(socket_path):
    """The QEMU option that connects the guest's address to its gate."""
    return f",guestfwd=tcp:{ADDRESS}:80-cmd:{sys.executable} -I -S {Path(__file__).resolve()} {socket_path}"


class _Server(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True

    def get_request(self):
        connection, _ = super().get_request()
        return connection, ("guest", 0)


class ModelGate:
    def __init__(self, fleet, engine, ledger, limit_of=lambda vm_id: None, clock=time.time, secrets=None, usage=None):
        self.fleet, self.engine, self.ledger, self.limit_of, self.clock = fleet, engine, ledger, limit_of, clock
        self.secrets, self.usage, self._ai = secrets, usage, set()
        self._servers, self._used, self._lock = {}, {}, threading.Lock()

    def allows_ai(self, vm_id):
        return vm_id in self._ai

    def used_today(self, vm_id):
        day, tokens = self._used.get(vm_id, (None, 0))
        return tokens if day == int(self.clock() // 86400) else 0

    def _count(self, vm_id, tokens):
        with self._lock:
            self._used[vm_id] = (int(self.clock() // 86400), self.used_today(vm_id) + tokens)

    def _refuse(self, vm_id, reason, status=403):
        self.ledger.append("model_gate", "ai_refused", f"guest:{vm_id}", {"reason": reason})
        return status, {"error": {"message": reason, "type": "refused"}}

    def answer(self, vm_id, data):
        limit = self.limit_of(vm_id) or USUAL_TOKENS
        if self.used_today(vm_id) >= limit:
            return self._refuse(vm_id, f"this guest has used its {limit} tokens for today", 429)
        messages = data.get("messages")
        found = secrets_in(json.dumps(messages, ensure_ascii=False).replace("\\n", "\n"))
        if found:
            return self._refuse(vm_id, "the question holds a " + ", a ".join(found))
        result = self.engine.chat(messages, min(data.get("max_tokens") or 512, 4096))
        asked = sum(len(item["content"]) for item in messages) // 4  # about four letters a token
        self._count(vm_id, asked + (result["tokens"] or 0))
        found = secrets_in(result["text"])
        if found:
            return self._refuse(vm_id, "the answer held a " + ", a ".join(found))
        self.ledger.append("model_gate", "ai_answered", f"guest:{vm_id}", {"tokens": asked + (result["tokens"] or 0)})
        choice = {"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": result["text"]}}
        usage = {"prompt_tokens": asked, "completion_tokens": result["tokens"]}
        return 200, {"object": "chat.completion", "model": "local", "choices": [choice], "usage": usage}

    def look(self, vm_id, path):
        """What a guest may read: its own secrets, and what it has used."""
        if path.startswith("/v1/secrets/") and self.secrets:
            return 200, {"value": self.secrets.give(vm_id, path.removeprefix("/v1/secrets/"))}
        if path == "/v1/usage" and self.usage:
            return 200, self.usage(vm_id)
        return 404, {"error": {"message": "nothing is here"}}

    def _listen(self, vm_id, path):
        from .untrusted import read_json  # here, because QEMU runs this file by itself as the relay

        gate = self

        class Handler(BaseHTTPRequestHandler):
            timeout = 300

            def log_message(self, *_):
                pass

            def do_GET(self):
                try:
                    self._answer(*gate.look(vm_id, self.path))
                except ValueError as error:
                    self._answer(403, {"error": {"message": str(error)}})

            def do_POST(self):
                status, answer = 404, {"error": {"message": "only /v1/chat/completions exists here"}}
                if self.path == "/v1/chat/completions" and gate.allows_ai(vm_id):
                    try:
                        length = int(self.headers.get("Content-Length") or 0)
                        if not 0 < length <= MAX_BODY:
                            raise ValueError(f"the request must be 1 to {MAX_BODY} bytes")
                        data = read_json(self.rfile.read(length))
                        if not isinstance(data, dict):
                            raise ValueError("the request must be an object")
                        status, answer = gate.answer(vm_id, data)
                    except (ValueError, KeyError, TypeError, RuntimeError) as error:
                        status, answer = int(getattr(error, "status", 400)), {"error": {"message": str(error)}}
                self._answer(status, answer)

            def _answer(self, status, answer):
                body = json.dumps(answer).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        path.unlink(missing_ok=True)
        server = _Server(str(path), Handler)
        path.chmod(0o600)
        threading.Thread(target=server.serve_forever, args=(0.2,), daemon=True, name=f"ai-{vm_id}").start()
        return server

    def refresh(self, running):
        """Open a gate for each running guest that has one, and close the others."""
        chosen = {vm_id: state.get("features", {}) for vm_id, state in running.items()}
        wanted = {vm_id for vm_id, features in chosen.items() if features.get("ai") or features.get("secrets")}
        self._ai = {vm_id for vm_id in wanted if chosen[vm_id].get("ai")}
        for vm_id in set(self._servers) - wanted:
            server = self._servers.pop(vm_id)
            server.shutdown()
            server.server_close()
        for vm_id in wanted - set(self._servers):
            self._servers[vm_id] = self._listen(vm_id, self.fleet.get(vm_id).agent_dir / "model.sock")

    def stop(self):
        self.refresh({})


def relay(path):
    """Join standard input and output, which QEMU connects to the guest, to one socket."""
    with socket.socket(socket.AF_UNIX) as link:
        link.connect(path)

        def up():
            while data := sys.stdin.buffer.raw.read(65536):
                link.sendall(data)
            link.shutdown(socket.SHUT_WR)

        threading.Thread(target=up, daemon=True).start()
        while data := link.recv(65536):
            sys.stdout.buffer.raw.write(data)


if __name__ == "__main__":
    relay(sys.argv[1])
