"""Join AETHER machines so work can run on any of them.

Every machine keeps its own certificate, and an operator pairs two machines by giving
each the other's certificate. Both ends of every connection prove who they are (mutual
TLS 1.3, pinned certificates), so there is no shared password and no central server.

Work sent to another machine stays a local job. If that machine goes away, the job
moves to a different one, so a job can run twice; each machine runs one request once.
Nothing here can open a shell or read files on another machine: a machine accepts only
harmless probes, plus commands inside disposable guest copies if its operator says so.
"""

import hashlib
import http.client
import json
import os
import re
import shutil
import ssl
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import __version__
from .jobs import JobNotFound
from .untrusted import read_json
from .vm import VMError

NAME = re.compile(r"[a-z][a-z0-9-]{0,30}")
ALWAYS = frozenset({"host_snapshot", "capacity_estimate", "vm_preflight", "gaming_preflight"})
OPTIONAL = frozenset({"branch_command", "receive_checkpoint"})
MAX_BYTES = 256 * 1024
MAX_PIECE = (4 << 20) + (64 << 10)  # one piece of a checkpoint, already compressed
MAX_PEERS = 64
CHECK_SECONDS = 5.0
OFFLINE_AFTER = 3  # failed checks in a row


class NodeError(RuntimeError):
    pass


def _fingerprint(pem):
    return hashlib.sha256(ssl.PEM_cert_to_DER_cert(pem)).hexdigest()


def _address(text):
    host, _, port = str(text).rpartition(":")
    host = host.strip("[]")
    if not re.fullmatch(r"[A-Za-z0-9.:-]{1,253}", host) or not port.isdigit() or not 1 <= int(port) <= 65535:
        raise ValueError("the address must look like machine.example:8790")
    return host, int(port)


class Federation:
    def __init__(self, root, store=None, name=None, accept=()):
        self.root, self.store = Path(root), store
        self.name = name or re.sub(r"[^a-z0-9-]", "-", os.uname().nodename.lower()).strip("-")[:31] or "node"
        unknown = sorted(set(accept) - OPTIONAL - ALWAYS)
        if unknown:
            raise ValueError(f"other machines may not be allowed to run: {', '.join(unknown)}")
        self.accept = ALWAYS | set(accept)
        self.key, self.certificate = self.root / "node.key", self.root / "node.crt"
        self.peers_file = self.root / "peers.json"
        self._lock = threading.Lock()
        self._seen, self._stop = {}, threading.Event()
        self.teleport = None  # set where this machine keeps its checkpoints
        self._server = self._context = None
        self._threads = []

    # --- identity and pairing ----------------------------------------------

    def identity(self):
        """This machine's certificate, created on first use."""
        if not self.certificate.exists():
            if not shutil.which("openssl"):
                raise NodeError("openssl is not installed")
            self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
            command = ["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes"]
            command += ["-days", "3650", "-subj", f"/CN={self.name}", "-keyout", str(self.key)]
            made = self.certificate.with_suffix(".new")
            old = os.umask(0o077)
            try:
                subprocess.run([*command, "-out", str(made)], check=True, capture_output=True, timeout=60)
            except subprocess.SubprocessError as error:
                raise NodeError(f"could not create this machine's certificate: {error}") from error
            finally:
                os.umask(old)
            made.replace(self.certificate)
        return self.certificate.read_text()

    def peers(self):
        try:
            return json.loads(self.peers_file.read_text())
        except FileNotFoundError:
            return {}

    def _save(self, peers):
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        new = self.peers_file.with_suffix(".new")
        new.write_text(json.dumps(peers, indent=2) + "\n")
        new.chmod(0o600)
        new.replace(self.peers_file)

    def add(self, name, address, certificate):
        """Trust one machine. Its operator must also add this machine."""
        if not NAME.fullmatch(str(name)):
            raise ValueError("a machine name uses lowercase letters, digits and hyphens, and starts with a letter")
        _address(address)
        try:
            pem = ssl.DER_cert_to_PEM_cert(ssl.PEM_cert_to_DER_cert(str(certificate).strip()))
            ssl.create_default_context(cadata=pem)
        except (ValueError, ssl.SSLError):
            raise ValueError("that is not one PEM certificate") from None
        if _fingerprint(pem) == _fingerprint(self.identity()):
            raise ValueError("that is this machine's own certificate")
        with self._lock:
            peers = self.peers()
            if name not in peers and len(peers) >= MAX_PEERS:
                raise ValueError(f"at most {MAX_PEERS} machines can be paired")
            if any(other != name and item["fingerprint"] == _fingerprint(pem) for other, item in peers.items()):
                raise ValueError("that certificate is already paired under another name")
            peers[name] = {"address": address, "certificate": pem, "fingerprint": _fingerprint(pem)}
            self._save(peers)
        return {"name": name, "address": address, "fingerprint": peers[name]["fingerprint"]}

    def remove(self, name):
        with self._lock:
            peers = self.peers()
            if name not in peers:
                raise ValueError("no such machine")
            del peers[name]
            self._save(peers)
        self._seen.pop(name, None)
        return {"removed": name}

    # --- talking to other machines -----------------------------------------

    def _tls(self, purpose, trusted):
        context = ssl.SSLContext(purpose)
        context.minimum_version = ssl.TLSVersion.TLSv1_3
        context.check_hostname = False  # identity is the pinned certificate, not a DNS name
        context.verify_mode = ssl.CERT_REQUIRED
        context.load_cert_chain(self.certificate, self.key)
        for peer in trusted:
            context.load_verify_locations(cadata=peer["certificate"])
        return context

    def call(self, name, method, path, body=None, timeout=10, raw=None):
        peer = self.peers().get(name)
        if peer is None:
            raise NodeError("no such machine")
        self.identity()
        host, port = _address(peer["address"])
        link = http.client.HTTPSConnection(
            host, port, timeout=timeout, context=self._tls(ssl.PROTOCOL_TLS_CLIENT, [peer])
        )
        try:
            data = raw if raw is not None else None if body is None else json.dumps(body).encode()
            link.request(method, path, data, {"Content-Type": "application/json"} if data else {})
            response = link.getresponse()
            content = response.read(MAX_BYTES + 1)
            if len(content) > MAX_BYTES:
                raise NodeError(f"{name} sent too much data")
            answer = read_json(content)
        except (OSError, http.client.HTTPException, ValueError) as error:
            raise NodeError(f"{name} did not answer: {error}") from error
        finally:
            link.close()
        if response.status >= 500 or not isinstance(answer, dict):
            raise NodeError(f"{name} had an error")
        if response.status >= 400:
            raise ValueError(f"{name} refused: {answer.get('error', response.status)}")
        return answer

    def state(self):
        """What this machine tells its peers about itself."""
        counts = self.store.stats()["counts"] if self.store else {}
        return {
            "name": self.name,
            "version": __version__,
            "arch": os.uname().machine,
            "cpus": len(os.sched_getaffinity(0)),
            "load": round(os.getloadavg()[0], 2),
            "kvm": os.access("/dev/kvm", os.R_OK | os.W_OK),
            "waiting": counts.get("queued", 0) + counts.get("running", 0),
            "accepts": sorted(self.accept),
        }

    def check(self, name):
        begun = time.monotonic()
        previous = self._seen.get(name, {"failures": 0, "state": None})
        try:
            state = self.call(name, "GET", "/node/state", timeout=4)
            self._seen[name] = {
                "failures": 0,
                "state": state,
                "round_trip_ms": round((time.monotonic() - begun) * 1000, 1),
                "error": None,
            }
        except (NodeError, ValueError) as error:
            self._seen[name] = {**previous, "failures": previous["failures"] + 1, "error": str(error)}
        return self._seen[name]

    def overview(self):
        machines = []
        for name, peer in sorted(self.peers().items()):
            seen = self._seen.get(name, {})
            online = bool(seen.get("state")) and seen.get("failures", 0) < OFFLINE_AFTER
            facts = {key: seen.get(key) for key in ("state", "round_trip_ms", "error")}
            machines.append({"name": name, "address": peer["address"], "online": online, **facts})
        return {"this": self.state(), "listening": self._server is not None, "machines": machines}

    def choose(self, kind, avoid=()):
        """The least busy machine that is online and accepts this kind of job."""
        ready = [
            (
                item["state"].get("waiting", 0) / max(1, item["state"].get("cpus", 1)),
                item["state"].get("load", 0),
                item["name"],
            )
            for item in self.overview()["machines"]
            if item["online"] and kind in item["state"].get("accepts", ()) and item["name"] not in avoid
        ]
        return min(ready)[2] if ready else None

    def run(self, context, kind, payload, only=None):
        """Run a job on another machine and return its result. Called by a local worker."""
        avoid = set()
        while True:
            context.check()
            for name in self.peers():
                self.check(name)
            node = only or self.choose(kind, avoid)
            if node is None:
                raise NodeError("no other machine is online and accepts this job")
            context.save_progress({"machine": node, "gave_up_on": sorted(avoid)})
            # The same key on a second attempt finds the first request instead of repeating it.
            request = {"kind": kind, "payload": payload, "key": context.job["id"]}
            failures, job = 0, None
            while failures < OFFLINE_AFTER:
                try:
                    if job is None:
                        job = self.call(node, "POST", "/node/jobs", request)["id"]
                    state = self.call(node, "GET", f"/node/jobs/{job}")
                    failures = 0
                    if state["status"] in ("completed", "failed", "cancelled"):
                        return {"machine": node, **state}
                except NodeError:
                    failures += 1
                try:
                    context.check()
                except Exception:
                    if job:
                        try:
                            self.call(node, "POST", "/node/cancel", {"id": job})
                        except (NodeError, ValueError):
                            pass  # that machine's own time limits apply
                    raise
                time.sleep(1 if failures else 0.2)
            if only:
                raise NodeError(f"{only} stopped answering")
            avoid.add(node)

    # --- serving other machines ----------------------------------------------

    def _peer_of(self, connection):
        der = connection.getpeercert(binary_form=True)
        found = _fingerprint(ssl.DER_cert_to_PEM_cert(der)) if der else None
        return next((name for name, item in self.peers().items() if item["fingerprint"] == found), None)

    def handle(self, peer, method, path, body):
        """Answer one request from a paired machine."""
        if (method, path) == ("GET", "/node/state"):
            return 200, self.state()
        if (method, path) == ("POST", "/node/jobs"):
            kind, key = body.get("kind"), body.get("key")
            if kind not in self.accept:
                return 403, {"error": "this machine does not accept that job"}
            if not isinstance(key, str) or not re.fullmatch(r"[0-9a-f]{32}", key):
                return 400, {"error": "the request needs a key"}
            job = self.store.submit(kind, body.get("payload"), actor=f"node:{peer}", idempotency_key=f"{peer}:{key}")
            if not job.get("duplicate"):
                self.store.audit(f"node:{peer}", "job_requested", kind, {"job_id": job["id"]})
            return 202, {"id": job["id"]}
        if path.startswith("/node/teleport"):
            if "receive_checkpoint" not in self.accept or self.teleport is None:
                return 403, {"error": "this machine does not accept checkpoints"}
            return self._receive(peer, method, path, body)
        job_id = body.get("id", "") if path == "/node/cancel" else path.removeprefix("/node/jobs/")
        if re.fullmatch(r"[0-9a-f]{32}", str(job_id)):
            job = self.store.get(job_id)
            if job.get("actor") == f"node:{peer}":  # a machine sees only its own requests
                if (method, path) == ("POST", "/node/cancel"):
                    return 200, self.store.cancel(job_id, actor=f"node:{peer}")
                if method == "GET":
                    return 200, {name: job.get(name) for name in ("status", "result", "error")}
        return 404, {"error": "not found"}

    def _receive(self, peer, method, path, body):
        try:
            if (method, path) == ("POST", "/node/teleport"):
                return 200, self.teleport.begin(peer, body)
            if (method, path) == ("POST", "/node/teleport/finish"):
                landed = self.teleport.finish(peer, body.get("id"))
                self.store.audit(f"node:{peer}", "checkpoint_received", landed["name"], {})
                return 200, landed
            piece = re.fullmatch(r"/node/teleport/([0-9a-f]{32})/([a-z0-9.]{1,20})/(\d{1,6})", path)
            if method == "PUT" and piece:
                return 200, self.teleport.receive(peer, piece[1], piece[2], int(piece[3]), body)
        except (VMError, KeyError, TypeError) as error:
            return 400, {"error": str(error)}
        return 404, {"error": "not found"}

    def _server_context(self):
        """A fresh trust list whenever pairings change; an unpaired machine fails the TLS handshake."""
        changed = self.peers_file.stat().st_mtime_ns if self.peers_file.exists() else 0
        if self._context is None or self._context[0] != changed:
            self._context = changed, self._tls(ssl.PROTOCOL_TLS_SERVER, self.peers().values())
        return self._context[1]

    def start(self, host, port):
        """Listen for paired machines and keep checking on them."""
        self.identity()
        federation = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"
            timeout = 15

            def setup(self):
                self.request.settimeout(self.timeout)
                self.request = federation._server_context().wrap_socket(self.request, server_side=True)
                super().setup()

            def finish(self):
                super().finish()
                self.request.close()

            def _answer(self, method):
                peer = federation._peer_of(self.request)
                try:
                    size = int(self.headers.get("Content-Length") or 0)
                    if peer is None:
                        status, answer = 403, {"error": "this machine is not paired"}
                    elif not 0 <= size <= (MAX_PIECE if method == "PUT" else MAX_BYTES):
                        status, answer = 413, {"error": "the request is too large"}
                    else:
                        body = self.rfile.read(size)
                        body = body if method == "PUT" else read_json(body) if size else {}
                        if not isinstance(body, dict) and method != "PUT":
                            raise ValueError("the request must be an object")
                        status, answer = federation.handle(peer, method, self.path, body)
                except JobNotFound:
                    status, answer = 404, {"error": "not found"}
                except ValueError as error:
                    status, answer = 400, {"error": str(error)}
                except Exception as error:
                    print(f"aether-node: {type(error).__name__}: {error}", flush=True)
                    status, answer = 500, {"error": "internal error"}
                data = json.dumps(answer, default=str).encode()
                self.close_connection = True
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                self._answer("GET")

            def do_PUT(self):
                self._answer("PUT")

            def do_POST(self):
                self._answer("POST")

            def log_message(self, *_):
                pass

        class Server(ThreadingHTTPServer):
            daemon_threads = True

            def handle_error(self, request, client_address):
                pass  # strangers failing the handshake are not worth a stack trace each

        self._server = Server((host, port), Handler)
        self._threads = [
            threading.Thread(target=self._server.serve_forever, name="node-server", daemon=True),
            threading.Thread(target=self._watch, name="node-watch", daemon=True),
        ]
        for thread in self._threads:
            thread.start()
        return self._server.server_address[1]

    def _watch(self):
        while not self._stop.is_set():
            for name in self.peers():
                self.check(name)
            self._stop.wait(CHECK_SECONDS)

    def stop(self):
        self._stop.set()
        if self._server:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
