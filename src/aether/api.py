"""HTTP transport for the AETHER control plane.

This module owns request validation, authentication, static files, error mapping
and process start-up. Route behaviour lives in ``routes`` and ``stochastica_routes``.
"""

import hmac
import ipaddress
import json
import mimetypes
import os
import re
import signal
import sqlite3
import ssl
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, urlsplit

from . import routes, stochastica_routes
from .aether_native import AetherNativeRuntime
from .ai import AIError, OllamaClient
from .cloud_hypervisor import CloudHypervisorError, CloudHypervisorManager
from .config import API_HOST, API_PORT, DATA_DIR, DB_PATH, MAX_BODY_BYTES, STOCHASTICA_DIR, UI_FILE
from .federation import Federation
from .firecracker import FirecrackerError, FirecrackerManager
from .guardian import Guardian
from .guest_arch import guest_arch
from .hypervisors import HypervisorInventory
from .images import Images
from .inference import InferenceEngine
from .jobs import JobConflict, JobNotFound, JobQueueFull, JobStore
from .kubevirt import KubeVirtClient, KubeVirtError
from .ledger import Ledger, LedgerError
from .libvirt_probe import LibvirtProbe
from .machine import Machines
from .modelgate import ModelGate
from .nats_bus import BusError, JetStreamBus
from .security import is_loopback, require_bind
from .stochastica_cognition import StochasticaCognition
from .stochastica_runtime import StochasticaRuntime
from .supervision import reconcile_vms_at_startup, start_keepalive_watchdog, systemd_notify
from .teleport import Teleport
from .timelines import Timelines
from .untrusted import read_json
from .vm import VMError, VMManager
from .vmfleet import VMFleet, VMNotFoundError
from .warden import PolicyError, Warden
from .workers import WAITING_KINDS, JobRunner
from .workspace import Workspace

DASHBOARD_POLICY = "default-src 'self'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'"
STUDIO_POLICY = DASHBOARD_POLICY + "; img-src data: blob:; media-src data: blob:; frame-ancestors 'none'"
STOCHASTICA_POLICY = (
    "default-src 'self'; script-src 'self' 'unsafe-inline' blob:; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: blob:; media-src 'self' blob:; connect-src 'self'; worker-src 'self' blob:; "
    "frame-ancestors 'self'"
)

PAGES = {"/": (UI_FILE, DASHBOARD_POLICY), "/studio": (UI_FILE.with_name("studio.html"), STUDIO_POLICY)}

# Most specific first. (exception, fixed status or None to use error.status, audit event)
ERROR_MAP = (
    (JobQueueFull, 429, "request_rejected"),
    (JobNotFound, 404, "request_rejected"),
    (JobConflict, 409, "request_rejected"),
    (VMNotFoundError, 404, "request_rejected"),
    (PolicyError, 403, "request_rejected"),
    (LedgerError, 503, "ledger_problem"),
    (VMError, 400, "request_rejected"),
    (ValueError, 400, "request_rejected"),
    (CloudHypervisorError, 409, "cloud_hypervisor_request_rejected"),
    (FirecrackerError, 409, "firecracker_request_rejected"),
    (KubeVirtError, None, "kubevirt_request_rejected"),
    (BusError, None, "bus_request_rejected"),
    (AIError, None, "ai_request_rejected"),
)


def classify_error(error):
    """Return ``(status, audit event)`` for an expected error, or ``None`` for a defect."""
    for kind, status, event in ERROR_MAP:
        if isinstance(error, kind):
            return status or getattr(error, "status", None) or 503, event
    return None


def is_loopback_client(address):
    try:
        return ipaddress.ip_address(address[0].split("%", 1)[0]).is_loopback
    except (IndexError, TypeError, ValueError):
        return False


class Handler(BaseHTTPRequestHandler):
    timeout = 30  # a stalled client must not hold a server thread indefinitely

    store = None
    vm = None
    vmfleet = None
    timelines = None
    guardian = None
    ai = None
    bus = None
    runtime = None
    cognition = None
    runner = None
    kubevirt = None
    libvirt = None
    cloud_hypervisor = None
    hypervisors = None
    firecracker = None
    engine = None
    native = None
    actor = routes.OPERATOR

    def log_message(self, fmt, *args):
        print("aether-api:", fmt % args)

    # --- responses ---------------------------------------------------------

    def send_body(self, status, content_type, body, headers=()):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        for name, value in headers:
            self.send_header(name, value)
        try:
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True  # the client left; there is nobody to answer

    def send_json(self, status, obj):
        self.send_body(status, "application/json; charset=utf-8", json.dumps(obj, default=str).encode())

    def _send_stochastica_file(self, path):
        root = STOCHASTICA_DIR.resolve()
        target = (root / (path.removeprefix("/stochastica").lstrip("/") or "index.html")).resolve()
        if not target.is_relative_to(root):
            return self.send_json(404, {"error": "not found"})
        if target.is_dir():
            target = target / "index.html"
        if not target.is_file():
            return self.send_json(404, {"error": "not found"})
        return self.send_body(
            200,
            mimetypes.guess_type(str(target))[0] or "application/octet-stream",
            target.read_bytes(),
            (
                ("Content-Security-Policy", STOCHASTICA_POLICY),
                ("Permissions-Policy", "microphone=(self), camera=(self), accelerometer=(self), gyroscope=(self)"),
            ),
        )

    # --- request validation ------------------------------------------------

    def _allowed_host(self):
        try:
            hostname = urlsplit("//" + self.headers.get("Host", "")).hostname
        except ValueError:
            return False
        configured = os.environ.get("AETHER_ALLOWED_HOSTS", "localhost,127.0.0.1,[::1]")
        allowed = {item.strip().strip("[]").lower() for item in configured.split(",") if item.strip()}
        return bool(hostname and hostname.lower() in allowed)

    def _same_origin(self):
        origin = self.headers.get("Origin")
        if not origin:
            return True
        try:
            source = urlsplit(origin)
            target = urlsplit("//" + self.headers.get("Host", ""))
            return (
                source.scheme in {"http", "https"} and source.hostname == target.hostname and source.port == target.port
            )
        except ValueError:
            return False

    def _stochastica_local_only(self):
        return is_loopback(API_HOST) or os.environ.get("AETHER_LOOPBACK_PUBLISHED_CONTAINER") == "1"

    def _reject_remote_cognition(self):
        self.send_json(403, {"error": "STOCHASTICA cognition is available only through the loopback control plane"})

    def _is_agent(self):
        """An agent token may submit jobs and read its own. It never counts as the operator."""
        expected = os.environ.get("AETHER_AGENT_TOKEN", "")
        if len(expected) < 16 or expected == os.environ.get("AETHER_OPERATOR_TOKEN", ""):
            return False
        scheme, _, supplied = self.headers.get("Authorization", "").partition(" ")
        return scheme.lower() == "bearer" and hmac.compare_digest(supplied.encode(), expected.encode())

    def _authorized_operator(self):
        path = urlparse(self.path).path
        expected = os.environ.get("AETHER_OPERATOR_TOKEN", "")
        if not expected:
            self.store.audit(
                "anonymous",
                "operator_actions_disabled",
                self.command,
                {"path": path, "method": self.command, "reason": "AETHER_OPERATOR_TOKEN is not configured"},
            )
            self.send_json(503, {"error": "operator actions are disabled; configure AETHER_OPERATOR_TOKEN"})
            return False
        scheme, _, supplied = self.headers.get("Authorization", "").partition(" ")
        if scheme.lower() != "bearer" or not hmac.compare_digest(supplied.encode(), expected.encode()):
            self.store.audit("anonymous", "operator_auth_failed", self.command, {"path": path})
            self.send_json(401, {"error": "valid operator bearer token required"})
            return False
        return True

    def _read_json(self):
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            raise ValueError("invalid Content-Length") from None
        if not 1 <= length <= MAX_BODY_BYTES:
            raise ValueError(f"request size must be 1..{MAX_BODY_BYTES} bytes")
        data = read_json(self.rfile.read(length))
        if not isinstance(data, dict):
            raise ValueError("JSON request body must be an object")
        return data

    # --- dispatch ----------------------------------------------------------

    def do_GET(self):
        try:
            self._get(urlparse(self.path).path)
        except Exception as error:
            known = classify_error(error)
            if known:
                detail = str(error)
                self.send_json(known[0], {"available": False, "error": detail, "reason": detail})
            else:
                # Reads can be anonymous on loopback: log the defect, return no internals.
                traceback.print_exc()
                self.send_json(500, {"error": "internal error; see the control-plane log"})

    def _get(self, path):
        if not self._allowed_host():
            return self.send_json(400, {"error": "host header is not allowlisted"})
        if path == "/stochastica/cognition/status":
            if not self._stochastica_local_only():
                return self._reject_remote_cognition()
            return self.send_json(*stochastica_routes.cognition_status(self))
        if path == "/stochastica/runtime-status":
            if not self._stochastica_local_only() and os.environ.get("AETHER_STOCHASTICA_STATUS_PUBLIC") != "1":
                return self.send_json(
                    403,
                    {
                        "error": "remote runtime telemetry is disabled; use loopback or explicitly enable "
                        "AETHER_STOCHASTICA_STATUS_PUBLIC behind a private TLS boundary"
                    },
                )
            return self.send_json(200, self.runtime.status())

        remote_bind = not is_loopback(API_HOST)
        health_probe = path == "/api/health" and is_loopback_client(self.client_address)
        protected = path.startswith("/api/") or path == "/metrics"
        if remote_bind and protected and not health_probe and not self._authorized_operator():
            return None

        if path == "/stochastica" or path.startswith("/stochastica/"):
            return self._send_stochastica_file(path)
        if path in PAGES:
            page, policy = PAGES[path]
            return self.send_body(
                200, "text/html; charset=utf-8", page.read_bytes(), (("Content-Security-Policy", policy),)
            )
        if path == "/metrics":
            return self.send_body(
                200, "text/plain; version=0.0.4; charset=utf-8", routes.metrics_text(self.store).encode()
            )
        if path in routes.GET_ROUTES:
            return self.send_json(*routes.GET_ROUTES[path](self))
        job_id = routes.match_job(path)
        if job_id:
            # Payloads and results can hold file contents, so one job's detail always needs a token.
            agent = self._is_agent()
            if not agent and not remote_bind and not self._authorized_operator():
                return None
            return self.send_json(*routes.read_job(self, job_id, "agent" if agent else routes.OPERATOR))
        history = re.fullmatch(rf"/api/vms/{routes.VM_ID}/history", path)
        if history:  # still answers for a guest that was erased
            return self.send_json(*routes.guest_history(self, history[1]))
        fleet_read = routes.match_fleet_read(path)
        if fleet_read:
            vm_id, view = fleet_read
            # The guest-agent channel reaches inside the guest, so it always needs the operator token.
            if view == "agent" and not remote_bind and not self._authorized_operator():
                return None
            return self.send_json(200, routes.FLEET_READS[view](self.vmfleet.get(vm_id)))
        return self.send_json(404, {"error": "not found"})

    def _note(self, actor, event, path, details):
        """Record a refusal. The caller still gets the reason when even that cannot be recorded."""
        try:
            self.store.audit(actor, event, path, details)
        except (LedgerError, sqlite3.Error) as error:
            print(f"aether-api: could not record {event}: {error}", flush=True)

    def do_POST(self):
        path = urlparse(self.path).path
        if not self._allowed_host():
            return self.send_json(400, {"error": "host header is not allowlisted"})
        if path == "/stochastica/energy-sample":
            return self._post_stochastica(stochastica_routes.ingest_energy_sample)
        if not self._same_origin():
            return self.send_json(403, {"error": "cross-origin operation rejected"})
        if path == "/stochastica/features":
            if not self.headers.get("Origin"):
                return self.send_json(
                    403, {"error": "browser feature ingestion requires a same-origin browser request"}
                )
            return self._post_stochastica(stochastica_routes.ingest_features)
        if path in stochastica_routes.LOCAL_ONLY_ROUTES:
            if not self._stochastica_local_only():
                return self._reject_remote_cognition()
            return self._post_stochastica(stochastica_routes.LOCAL_ONLY_ROUTES[path])

        route = routes.POST_ROUTES.get(path)
        vm_action = None if route else routes.match_vm_action(path)
        if route is None and vm_action is None:
            return self.send_json(404, {"error": "not found"})
        actor = "agent" if path in routes.AGENT_ROUTES and self._is_agent() else routes.OPERATOR
        if actor != "agent" and not self._authorized_operator():
            return None
        self.actor = actor
        try:
            data = self._read_json()
            response = route(self, data) if route else routes.run_vm_action(self, path, *vm_action, data)
        except Exception as error:
            known = classify_error(error)
            if known:
                status, event = known
                self._note(actor, event, path, {"reason": str(error)})
                return self.send_json(status, {"error": str(error)})
            traceback.print_exc()
            detail = f"{type(error).__name__}: {error}"
            self._note(actor, "request_failed", path, {"error": detail})
            return self.send_json(500, {"error": detail})
        return self.send_json(*response)

    def _post_stochastica(self, route):
        try:
            response = route(self, self._read_json())
        except ValueError as error:
            return self.send_json(400, {"error": str(error)})
        except Exception as error:
            traceback.print_exc()
            return self.send_json(int(getattr(error, "status", 503)), {"error": str(error)})
        return self.send_json(*response)


def main():
    token = os.environ.get("AETHER_OPERATOR_TOKEN", "")
    require_bind(API_HOST, token)
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    Handler.store = JobStore(DB_PATH, ledger=Ledger(DATA_DIR / "ledger.sqlite3"))
    Handler.vm = VMManager()
    Handler.vmfleet = VMFleet(Handler.vm, max_instances=int(os.environ.get("AETHER_VM_MAX_INSTANCES", "8")))
    reconcile_vms_at_startup(Handler.vmfleet)
    Handler.timelines = Timelines(Handler.vmfleet)
    Handler.timelines.recover()
    Handler.warden = Warden(Handler.vmfleet, Handler.store.ledger, Handler.timelines.source_of)
    Handler.vmfleet.warden = Handler.warden
    Handler.machines = Machines(Handler.vmfleet, Images(DATA_DIR / "images"), Handler.warden, guest_arch().name)
    Handler.ai = OllamaClient()
    Handler.engine = InferenceEngine(DATA_DIR / "ai")
    Handler.firecracker = FirecrackerManager(DATA_DIR / "firecracker")
    Handler.bus = JetStreamBus()
    Handler.kubevirt = KubeVirtClient()
    Handler.libvirt = LibvirtProbe()
    Handler.cloud_hypervisor = CloudHypervisorManager(DATA_DIR / "cloud-hypervisor")
    try:
        cloud_reconcile = Handler.cloud_hypervisor.reconcile()
        if cloud_reconcile.get("action") == "retained_fail_closed":
            print(
                f"WARNING: Cloud Hypervisor startup reconciliation retained ambiguous state: {cloud_reconcile}",
                flush=True,
            )
    except Exception as error:
        print(f"WARNING: Cloud Hypervisor startup reconciliation failed: {error}", flush=True)
    Handler.hypervisors = HypervisorInventory(
        Handler.vmfleet, Handler.libvirt, Handler.kubevirt, Handler.cloud_hypervisor
    )
    Handler.native = (
        AetherNativeRuntime(audit=lambda event, fields: Handler.store.audit("aether_native", event, "native", fields))
        if os.environ.get("AETHER_NATIVE_ENABLED") == "1"
        else None
    )
    calibration_ids = {
        value.strip() for value in os.environ.get("AETHER_HARVESTER_CALIBRATION_IDS", "").split(",") if value.strip()
    }
    Handler.runtime = StochasticaRuntime(
        period_s=float(os.environ.get("STOCHASTICA_RUNTIME_PERIOD_S", "0.1")), calibration_ids=calibration_ids
    )
    Handler.runtime.start()
    Handler.cognition = StochasticaCognition(DATA_DIR / "stochastica-cognition.json")
    runner = JobRunner(
        Handler.store,
        workers=int(os.environ.get("AETHER_WORKERS", "1")),
        timelines=Handler.timelines,
        workspace=Workspace(DATA_DIR / "workspace"),
        warden=Handler.warden,
    )
    Handler.runner = runner
    runner.start()
    listen = os.environ.get("AETHER_NODE_LISTEN", "")
    Handler.federation = Federation(
        DATA_DIR / "node",
        Handler.store,
        os.environ.get("AETHER_NODE_NAME"),
        [kind.strip() for kind in os.environ.get("AETHER_NODE_ACCEPT", "").split(",") if kind.strip()],
    )
    Handler.federation.teleport = Teleport(Handler.timelines)
    Handler.guardian = Guardian(Handler.timelines, Handler.store.audit)
    Handler.guardian.start()
    gate = ModelGate(
        Handler.vmfleet,
        Handler.engine,
        Handler.store.ledger,
        lambda vm_id: Handler.warden.limit(vm_id, "max_ai_tokens_per_day"),
    )
    Handler.warden.watchers.append(gate.refresh)
    Handler.warden.start()
    sender = JobRunner(
        Handler.store,
        workers=2,
        kinds=WAITING_KINDS,
        federation=Handler.federation,
        warden=Handler.warden,
        machines=Handler.machines,
    )
    sender.start()
    if listen:
        host, _, port = listen.rpartition(":")
        Handler.federation.start(host.strip("[]"), int(port))
        print(f"AETHER accepts paired machines at {listen}", flush=True)
    if os.environ.get("AETHER_ENABLED") == "1" and os.environ.get("AETHER_ECHO_SHADOW") == "1":
        from .mini.echo import EchoHTTPServer, EchoJournal

        journal_path = os.environ.get("AETHER_ECHO_JOURNAL", str(DATA_DIR / "aether-echo-shadow.jsonl"))
        echo_journal = EchoJournal(journal_path)
        server = EchoHTTPServer((API_HOST, API_PORT), Handler, journal=echo_journal)
        if Handler.native is not None:
            Handler.native.attach_echo_journal(echo_journal)
    else:
        server = ThreadingHTTPServer((API_HOST, API_PORT), Handler)
    systemd_notify("READY=1\nSTATUS=AETHER control plane and worker loops started")
    watchdog_stop, watchdog_thread = start_keepalive_watchdog(Handler.store, Handler.runtime, runner)
    container_loopback = os.environ.get("AETHER_LOOPBACK_PUBLISHED_CONTAINER") == "1"
    if not is_loopback(API_HOST) and not container_loopback:
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.minimum_version = ssl.TLSVersion.TLSv1_2
        tls.load_cert_chain(os.environ["AETHER_TLS_CERT"], os.environ["AETHER_TLS_KEY"])
        server.socket = tls.wrap_socket(server.socket, server_side=True)
    scheme = "http" if is_loopback(API_HOST) or container_loopback else "https"
    print(f"AETHER control plane at {scheme}://{API_HOST}:{API_PORT}", flush=True)

    def _graceful_terminate(_signum, _frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, _graceful_terminate)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        systemd_notify("STOPPING=1\nSTATUS=AETHER control plane stopping")
        if watchdog_stop is not None:
            watchdog_stop.set()
        if watchdog_thread is not None:
            watchdog_thread.join(timeout=2.0)
        server.server_close()
        Handler.guardian.stop()
        Handler.warden.stop()
        gate.stop()
        Handler.federation.stop()
        sender.stop(timeout=5)
        runner.stop(timeout=20)  # lets a running job hand itself back
        Handler.runtime.stop()
        Handler.engine.stop()


if __name__ == "__main__":
    main()
