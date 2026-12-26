"""Authenticated MVCF remote control socket.

TLS 1.3 and mutual client certificates are mandatory. A one-time presence-lane
secret scopes every operation to one VCO. This is a control protocol, not a
remote shell or a desktop pixel stream; graphical I/O remains AETHER-owned.
"""
from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import os
import socket
import socketserver
import ssl
import threading
import time
from pathlib import Path

from .service import MVCFError

MAX_FRAME = 8192
MAX_REPLY = 32768
METHODS = frozenset({"capabilities", "status", "start", "stop", "snapshot"})


class LaneError(MVCFError):
    """A lane is absent, expired, revoked, exhausted or outside its VCO scope."""


class SocketGateway:
    def __init__(self, coordinator, store, host, port, certificate, private_key, client_ca):
        self.coordinator, self.store = coordinator, store
        self.host, self.port = host, port
        self._connections = threading.BoundedSemaphore(32)
        for item in (certificate, private_key, client_ca):
            path = Path(item)
            if path.is_symlink() or not path.is_file():
                raise MVCFError("socket TLS certificate, key and client CA must be regular non-symlink files")
        if Path(private_key).stat().st_mode & 0o077:
            raise MVCFError("socket TLS private key must be owner-only (chmod 600)")
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_3
        context.maximum_version = ssl.TLSVersion.TLSv1_3
        context.verify_mode = ssl.CERT_REQUIRED
        context.load_cert_chain(certificate, private_key)
        context.load_verify_locations(cafile=client_ca)
        self.context = context
        with self.store.db() as db:
            columns = {row["name"] for row in db.execute("PRAGMA table_info(lanes)")}
            if "bytes_used" not in columns:
                db.execute("ALTER TABLE lanes ADD COLUMN bytes_used INTEGER NOT NULL DEFAULT 0")

        gateway = self

        class Handler(socketserver.StreamRequestHandler):
            def handle(self):
                self.request.settimeout(10)
                peer = self.request.getpeercert()
                if not peer:
                    return
                raw = self.rfile.readline(MAX_FRAME + 1)
                if not raw or len(raw) > MAX_FRAME or not raw.endswith(b"\n"):
                    return self.write({"ok": False, "error": "one bounded JSON line required"})
                try:
                    request = json.loads(raw)
                    if not isinstance(request, dict) or set(request) - {"token", "method", "args"}:
                        raise LaneError("invalid request shape")
                    result = gateway.dispatch(request, len(raw))
                    payload = json.dumps({"ok": True, "result": result}, separators=(",", ":")).encode()
                    if len(payload) > MAX_REPLY:
                        raise LaneError("response exceeds protocol limit")
                    gateway.charge_response(request.get("token", ""), len(payload))
                    self.wfile.write(payload + b"\n")
                except (ValueError, TypeError, LaneError, MVCFError) as error:
                    self.write({"ok": False, "error": str(error)[:240]})
                except (OSError, ssl.SSLError):
                    return

            def write(self, value):
                payload = json.dumps(value, separators=(",", ":")).encode()[:MAX_REPLY]
                try:
                    self.wfile.write(payload + b"\n")
                except OSError:
                    pass

        class Server(socketserver.ThreadingMixIn, socketserver.TCPServer):
            allow_reuse_address = True
            daemon_threads = True
            request_queue_size = 64

            def get_request(server_self):
                connection, address = super().get_request()
                try:
                    return gateway.context.wrap_socket(connection, server_side=True), address
                except Exception:
                    connection.close()
                    raise

            def process_request(server_self, request, client_address):
                if not gateway._connections.acquire(blocking=False):
                    return server_self.shutdown_request(request)
                try:
                    super().process_request(request, client_address)
                except Exception:
                    gateway._connections.release()
                    raise

            def process_request_thread(server_self, request, client_address):
                try:
                    super().process_request_thread(request, client_address)
                finally:
                    gateway._connections.release()

        try:
            ip = ipaddress.ip_address(host)
        except ValueError:
            ip = None
        if host not in {"localhost"} and ip is None:
            raise MVCFError("socket bind must be an explicit IP address or localhost")
        if host in {"0.0.0.0", "::"} or (ip is not None and ip.is_unspecified):
            # Public binding is an explicit opt-in and still requires mTLS.
            if os.environ.get("MVCF_X2_ALLOW_PUBLIC_SOCKET") != "1":
                raise MVCFError("wildcard socket bind requires MVCF_X2_ALLOW_PUBLIC_SOCKET=1")
        self.server = Server((host, port), Handler)

    def _lane(self, token: str):
        if not isinstance(token, str) or not 32 <= len(token) <= 256:
            raise LaneError("valid presence-lane token required")
        digest = hashlib.sha256(token.encode()).hexdigest()
        with self.store.db() as db:
            row = db.execute(
                """SELECT l.*,v.state AS vco_state,v.epoch AS vco_epoch
                FROM lanes l JOIN vcos v ON v.id=l.vco_id WHERE l.token_hash=?""",
                (digest,),
            ).fetchone()
            if row is None or not hmac.compare_digest(row["token_hash"], digest):
                raise LaneError("presence lane rejected")
            if row["revoked"] or row["expires_at"] <= time.time():
                raise LaneError("presence lane expired or revoked")
            if row["bytes_used"] >= row["quota_bytes"]:
                raise LaneError("presence lane byte quota exhausted")
            return dict(row)

    def _charge(self, lane_id: str, amount: int):
        with self.store.db() as db:
            cursor = db.execute(
                """UPDATE lanes SET bytes_used=bytes_used+?
                WHERE id=? AND revoked=0 AND expires_at>? AND bytes_used+?<=quota_bytes""",
                (amount, lane_id, time.time(), amount),
            )
            if not cursor.rowcount:
                raise LaneError("presence lane expired, revoked or out of quota")

    def charge_response(self, token: str, amount: int):
        lane = self._lane(token)
        self._charge(lane["id"], amount)

    def dispatch(self, request: dict, request_bytes: int = 0):
        token, method, args = request.get("token"), request.get("method"), request.get("args", {})
        if method not in METHODS or not isinstance(args, dict):
            raise LaneError("unsupported method or invalid arguments")
        lane = self._lane(token)
        self._charge(lane["id"], request_bytes)
        vco_id = lane["vco_id"]
        if method == "capabilities":
            result = {"vco_id": vco_id, "methods": sorted(METHODS - {"capabilities"}), "transport": "tls1.3-mtls"}
        elif method == "status":
            fleet = self.coordinator.aether.request("/api/vms")
            vm = next((item for item in fleet.get("instances", []) if item.get("id") == vco_id), None)
            result = {
                "vco_id": vco_id,
                "vco_state": lane["vco_state"],
                "epoch": lane["vco_epoch"],
                "runtime": vm or {"status": "not_found"},
            }
        else:
            if args:
                raise LaneError("this operation takes no arguments")
            result = self.coordinator.action(vco_id, method)
        with self.store.db() as db:
            self.store.record_audit(
                db,
                "socket_lane_" + method,
                lane["id"],
                {"vco_id": vco_id, "bytes_in": request_bytes},
            )
        return result

    def serve_forever(self):
        self.server.serve_forever(poll_interval=0.5)

    def shutdown(self):
        self.server.shutdown()
        self.server.server_close()


def build_socket_gateway(coordinator, store):
    host = os.environ.get("MVCF_X2_SOCKET_HOST", "")
    port = int(os.environ.get("MVCF_X2_SOCKET_PORT", "8791"))
    if not host:
        raise MVCFError("set MVCF_X2_SOCKET_HOST to explicitly enable the remote socket listener")
    required = ("MVCF_X2_SOCKET_CERT", "MVCF_X2_SOCKET_KEY", "MVCF_X2_SOCKET_CLIENT_CA")
    missing = [name for name in required if not os.environ.get(name)]
    if missing:
        raise MVCFError("missing mutual-TLS settings: " + ", ".join(missing))
    return SocketGateway(
        coordinator, store, host, port,
        os.environ[required[0]], os.environ[required[1]], os.environ[required[2]],
    )
