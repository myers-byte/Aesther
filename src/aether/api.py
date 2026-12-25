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
import sys
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, urlsplit

from . import __version__, console_routes, routes, stochastica_routes
from .access import Access, AccessError, Person, current
from .aether_native import AetherNativeRuntime
from .ai import AIError, OllamaClient
from .alerts import Alerts
from .autosize import Autosize
from .cloud_hypervisor import CloudHypervisorError, CloudHypervisorManager
from .config import API_HOST, API_PORT, DATA_DIR, DB_PATH, MAX_BODY_BYTES, SHARE, STOCHASTICA_DIR, UI_FILE
from .consoles import Consoles
from .federation import Federation
from .firecracker import FirecrackerError, FirecrackerManager
from .guardian import Guardian
from .guest_agent import GuestAgentError
from .guest_arch import guest_arch
from .hypervisors import HypervisorInventory
from .images import Images
from .inference import InferenceEngine
from .integrity import Integrity
from .jobs import JobConflict, JobNotFound, JobQueueFull, JobStore
from .knowledge import Knowledge
from .kubevirt import KubeVirtClient, KubeVirtError
from .labs import Labs
from .ledger import Ledger, LedgerError
from .libvirt_probe import LibvirtProbe
from .machine import Machines
from .modelgate import ModelGate
from .nats_bus import BusError, JetStreamBus
from .networks import Networks
from .plugins import Plugins
from .pulse import Pulse
from .secretstore import SecretStore
from .security import is_loopback, require_bind, self_signed
from .stack import Stacks
from .stochastica_cognition import StochasticaCognition
from .stochastica_runtime import StochasticaRuntime
from .supervision import reconcile_vms_at_startup, start_keepalive_watchdog, systemd_notify
from .teleport import Teleport
from .timelines import Timelines
from .tracing import Tracer, parent_of
from .untrusted import read_json
from .vm import VMError, VMManager
from .vmfleet import VMFleet, VMNotFoundError
from .warden import PolicyError, Warden
from .websocket import wants
from .workers import WAITING_KINDS, JobRunner
from .workspace import Workspace

CONSOLE_POLICY = (
    "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; font-src 'self'; connect-src 'self'; "
    "img-src 'self' data: blob:; manifest-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
)
STOCHASTICA_POLICY = (
    "default-src 'self'; script-src 'self' 'unsafe-inline' blob:; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: blob:; media-src 'self' blob:; connect-src 'self'; worker-src 'self' blob:; "
    "frame-ancestors 'self'"
)

# Most specific first. (exception, fixed status or None to use error.status, audit event)
ERROR_MAP = (
    (JobQueueFull, 429, "request_rejected"),
    (JobNotFound, 404, "request_rejected"),
    (JobConflict, 409, "request_rejected"),
    (VMNotFoundError, 404, "request_rejected"),
    (PolicyError, 403, "request_rejected"),
    (LedgerError, 503, "ledger_problem"),
    (AccessError, None, "request_rejected"),
    (GuestAgentError, 503, "guest_agent_unavailable"),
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


OWNER, AGENT = Person("operator", "admin"), Person("agent", "agent")


class Server(ThreadingHTTPServer):
    """One thread for each connection, up to a limit in all and for each address."""

    daemon_threads = True
    MOST, MOST_EACH = 256, 64

    def __init__(self, *args, **options):
        self._count, self._guard = {}, threading.Lock()
        super().__init__(*args, **options)

    def process_request(self, request, address):
        with self._guard:
            mine = self._count.get(address[0], 0)
            if mine >= self.MOST_EACH or sum(self._count.values()) >= self.MOST:
                return self.shutdown_request(request)
            self._count[address[0]] = mine + 1
        return super().process_request(request, address)

    def process_request_thread(self, request, address):
        try:
            super().process_request_thread(request, address)
        finally:
            with self._guard:
                self._count[address[0]] -= 1
                if not self._count[address[0]]:
                    del self._count[address[0]]

    def handle_error(self, request, address):
        if not isinstance(sys.exc_info()[1], OSError):  # a client that left, or was not speaking TLS
            super().handle_error(request, address)


class Handler(BaseHTTPRequestHandler):
    timeout = 30  # a stalled client must not hold a server thread indefinitely
    shared = False  # whether this address is open to other devices
    secure = False  # whether browsers reach it over HTTPS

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
    access = alerts = tracer = consoles = labs = networks = stacks = None
    secrets = knowledge = plugins = pulse = integrity = None
    data_dir = DATA_DIR
    actor = routes.OPERATOR
    status = 0

    def log_message(self, fmt, *args):
        print("aether-api:", fmt % args)

    # --- responses ---------------------------------------------------------

    def send_response(self, code, message=None):
        self.status = code
        super().send_response(code, message)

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

    def send_json(self, status, obj, headers=()):
        self.send_body(status, "application/json; charset=utf-8", json.dumps(obj, default=str).encode(), headers)

    def _send_file(self, root, name, headers):
        root = root.resolve()
        target = (root / (name.lstrip("/") or "index.html")).resolve()
        if target.is_dir():
            target = target / "index.html"
        if not target.is_relative_to(root) or not target.is_file():
            return self.send_json(404, {"error": "not found"})
        # Said here, because some systems list .js and .woff2 wrongly or not at all.
        kinds = {".js": "text/javascript", ".webmanifest": "application/manifest+json", ".woff2": "font/woff2"}
        kind = kinds.get(target.suffix) or mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        kind += "; charset=utf-8" if kind.startswith("text/") else ""
        return self.send_body(200, kind, target.read_bytes(), headers)

    def _send_stochastica_file(self, path):
        sensors = "microphone=(self), camera=(self), accelerometer=(self), gyroscope=(self)"
        headers = (("Content-Security-Policy", STOCHASTICA_POLICY), ("Permissions-Policy", sensors))
        return self._send_file(STOCHASTICA_DIR, path.removeprefix("/stochastica"), headers)

    # --- request validation ------------------------------------------------

    def _allowed_host(self):
        try:
            hostname = urlsplit("//" + self.headers.get("Host", "")).hostname
        except ValueError:
            return False
        configured = "localhost,127.0.0.1,[::1]," + os.environ.get("AETHER_ALLOWED_HOSTS", "")
        allowed = {item.strip().strip("[]").lower() for item in configured.split(",") if item.strip()}
        allowed.add(urlsplit(os.environ.get("AETHER_SHARE_URL", "")).hostname)
        if self.shared and hostname:
            # Everything here needs a sign-in, so a borrowed name gains nothing. Numbers are what devices type.
            try:
                ipaddress.ip_address(hostname)
                return True
            except ValueError:
                allowed.add(os.uname().nodename.lower())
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
        return not self.shared and (
            is_loopback(API_HOST) or os.environ.get("AETHER_LOOPBACK_PUBLISHED_CONTAINER") == "1"
        )

    def _reject_remote_cognition(self):
        self.send_json(403, {"error": "STOCHASTICA cognition is available only through the loopback control plane"})

    def _is_agent(self):
        """An agent token may submit jobs and read its own. It never counts as the operator."""
        expected = os.environ.get("AETHER_AGENT_TOKEN", "")
        if len(expected) < 16 or expected == os.environ.get("AETHER_OPERATOR_TOKEN", ""):
            return False
        scheme, _, supplied = self.headers.get("Authorization", "").partition(" ")
        return scheme.lower() == "bearer" and hmac.compare_digest(supplied.encode(), expected.encode())

    @staticmethod
    def same(given, expected):
        return hmac.compare_digest(str(given).encode(), expected.encode())

    def session_token(self):
        found = re.search(
            rf"(?:^|;\s*){console_routes.COOKIE}=([\w-]{{20,100}})(?:;|$)", self.headers.get("Cookie", "")
        )
        return found[1] if found else ""

    def who(self):
        """The person, program or guest behind this request, or ``None``."""
        scheme, _, supplied = self.headers.get("Authorization", "").partition(" ")
        if scheme:
            expected = os.environ.get("AETHER_OPERATOR_TOKEN", "")
            if scheme.lower() != "bearer":
                return None
            if expected and self.same(supplied, expected):
                return OWNER
            if self._is_agent():
                return AGENT
            return self.access.key_person(supplied) if self.access and supplied.startswith("aek_") else None
        return self.access.person(self.session_token()) if self.access else None

    @property
    def private(self):
        """Whether even reading needs a sign-in. It does as soon as anyone else could reach this, or has an account."""
        return self.shared or not is_loopback(API_HOST) or bool(self.access and self.access.ready)

    def _needs(self, role):
        """Let the request through if its sender has this role; otherwise answer it and return ``False``."""
        person = self.who()
        if person and person.can(role):
            current.set(None if person is OWNER else person)
            return True
        path = urlparse(self.path).path
        if person:
            self.send_json(403, {"error": f"this needs the {role} role"})
        elif not os.environ.get("AETHER_OPERATOR_TOKEN") and not (self.access and self.access.ready):
            reason = {"path": path, "method": self.command, "reason": "nobody can sign in yet"}
            self.store.audit("anonymous", "operator_actions_disabled", self.command, reason)
            self.send_json(
                503,
                {"error": "operator actions are disabled; make the first account, or configure AETHER_OPERATOR_TOKEN"},
            )
        else:
            self.store.audit("anonymous", "operator_auth_failed", self.command, {"path": path})
            self.send_json(401, {"error": "sign in, or send a valid operator bearer token"})
        return False

    def _read_json(self):
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            raise ValueError("invalid Content-Length") from None
        most = console_routes.LARGE.get(urlparse(self.path).path, MAX_BODY_BYTES)
        if not 1 <= length <= most:
            raise ValueError(f"request size must be 1..{most} bytes")
        data = read_json(self.rfile.read(length))
        if not isinstance(data, dict):
            raise ValueError("JSON request body must be an object")
        return data

    # --- dispatch ----------------------------------------------------------

    def do_GET(self):
        current.set(None)
        path, started = urlparse(self.path).path, time.monotonic()
        try:
            if path.startswith("/live/"):
                return self._live(path)
            self._get(path)
        except Exception as error:
            known = classify_error(error)
            if known:
                detail = str(error)
                self.send_json(known[0], {"available": False, "error": detail, "reason": detail})
            else:
                # Reads can be anonymous on loopback: log the defect, return no internals.
                traceback.print_exc()
                self.send_json(500, {"error": "internal error; see the control-plane log"})
        if self.alerts and path.startswith("/api/"):
            self.alerts.answered(self.status, time.monotonic() - started)
        return None

    def _live(self, path):
        """Consoles and screens, over a WebSocket. A browser always says where its page came from."""
        if not self._allowed_host() or not self.headers.get("Origin") or not self._same_origin():
            return self.send_json(403, {"error": "open this from AETHER's own page"})
        if not wants(self.headers):
            return self.send_json(426, {"error": "this address is for live connections"}, (("Upgrade", "websocket"),))
        person = self.who()
        if person is None or person is AGENT:
            return self.send_json(401, {"error": "sign in first"})
        current.set(person)
        if console_routes.open_live(self, path, person) is None:
            return self.send_json(404, {"error": "not found"})
        return None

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

        if path == "/api/me":
            return self.send_json(*console_routes.me(self))
        private = self.private
        health_probe = path == "/api/health" and is_loopback_client(self.client_address)
        protected = path.startswith("/api/") or path == "/metrics"
        role = console_routes.READ_ROLE.get(path)
        if path in console_routes.GUEST_READS and (person := self.who()) and person.role == "guest":
            current.set(person)
        elif (role or (private and protected and not health_probe)) and not self._needs(role or "viewer"):
            return None

        if path == "/stochastica" or path.startswith("/stochastica/"):
            return self._send_stochastica_file(path)
        if path in console_routes.GET:
            return self.send_json(*console_routes.GET[path](self))
        if path == "/" or path.startswith("/ui/"):
            name = UI_FILE.name if path == "/" else path.removeprefix("/ui/")
            headers = (("Content-Security-Policy", CONSOLE_POLICY), ("Referrer-Policy", "no-referrer"))
            return self._send_file(UI_FILE.parent, name, headers)
        if path == "/studio":
            return self.send_body(302, "text/plain", b"", (("Location", "/#/studio"),))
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
            if not agent and not private and not self._needs("operator"):
                return None
            return self.send_json(*routes.read_job(self, job_id, "agent" if agent else routes.OPERATOR))
        history = re.fullmatch(rf"/api/vms/{routes.VM_ID}/history", path)
        if history:  # still answers for a guest that was erased
            return self.send_json(*routes.guest_history(self, history[1]))
        languages = re.fullmatch(rf"/api/vms/{routes.VM_ID}/languages", path)
        if languages:
            return (
                self.send_json(*console_routes.installed_languages(self, languages[1]))
                if self._needs("operator")
                else None
            )
        fleet_read = routes.match_fleet_read(path)
        if fleet_read:
            vm_id, view = fleet_read
            # The guest-agent channel reaches inside the guest, so it always needs the operator token.
            if view == "agent" and not self._needs("operator"):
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

        current.set(None)
        route = console_routes.POST.get(path) or routes.POST_ROUTES.get(path)
        vm_action = None if route else routes.match_vm_action(path)
        if route is None and vm_action is None:
            return self.send_json(404, {"error": "not found"})
        if path in console_routes.PUBLIC and not self.headers.get("Origin"):
            return self.send_json(403, {"error": "sign in from AETHER's own page; programs use a key"})
        person = self.who()
        guest = person is not None and person.role == "guest"
        agent = person is AGENT and path in routes.AGENT_ROUTES
        if not (guest or agent or path in console_routes.PUBLIC) and not self._needs(
            console_routes.CHANGE_ROLE.get(path, "operator")
        ):
            return None
        self.actor = actor = "agent" if agent else routes.OPERATOR
        try:
            data = self._read_json()
            if guest:
                current.set(person)
                if path not in console_routes.PUBLIC and not console_routes.guest_may(person, path, vm_action, data):
                    return self.send_json(403, {"error": "your link does not cover this"})
            response = self._traced(path, lambda: self._change(route, path, vm_action, data))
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

    def _change(self, route, path, vm_action, data):
        return route(self, data) if route else routes.run_vm_action(self, path, *vm_action, data)

    def _traced(self, path, work):
        if self.tracer is None or path.endswith(("/screen", "/input")):
            return work()
        with self.tracer.span(f"POST {path}", parent_of(self.headers.get("traceparent"))) as details:
            response = work()
            details["http.response.status_code"] = response[0]
            return response

    def _post_stochastica(self, route):
        try:
            response = route(self, self._read_json())
        except ValueError as error:
            return self.send_json(400, {"error": str(error)})
        except Exception as error:
            traceback.print_exc()
            return self.send_json(int(getattr(error, "status", 503)), {"error": str(error)})
        return self.send_json(*response)


def _share(listen):
    """Open the console to other devices over HTTPS. Everything on this address needs a sign-in or a guest link."""
    host, _, port = listen.rpartition(":")
    folder = DATA_DIR / "share"
    certificate, key = os.environ.get("AETHER_TLS_CERT"), os.environ.get("AETHER_TLS_KEY")
    if not (certificate and key):
        certificate, key = folder / "certificate.pem", folder / "key.pem"
        self_signed(certificate, key, os.uname().nodename)
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.minimum_version = ssl.TLSVersion.TLSv1_2
    tls.load_cert_chain(certificate, key)
    server = Server((host.strip("[]"), int(port)), type("SharedHandler", (Handler,), {"shared": True, "secure": True}))
    # The handshake happens in each connection's own thread, so a silent client cannot hold up the others.
    server.socket = tls.wrap_socket(server.socket, server_side=True, do_handshake_on_connect=False)
    threading.Thread(target=server.serve_forever, daemon=True, name="share").start()
    print(f"AETHER for guests and other devices at https://{listen}", flush=True)
    return server


def main():
    token = os.environ.get("AETHER_OPERATOR_TOKEN", "")
    require_bind(API_HOST, token)
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    Handler.store = JobStore(DB_PATH, ledger=Ledger(DATA_DIR / "ledger.sqlite3"))
    ledger = Handler.store.ledger
    Handler.access = Access(DATA_DIR / "access.sqlite3", Handler.store.audit)
    if not Handler.access.ready:
        Handler.access.setup_code()  # kept in a file only this user can read; `aether setup` shows it
    Handler.vm = VMManager()
    Handler.vmfleet = VMFleet(Handler.vm, max_instances=int(os.environ.get("AETHER_VM_MAX_INSTANCES", "32")))
    reconcile_vms_at_startup(Handler.vmfleet)
    Handler.timelines = Timelines(Handler.vmfleet)
    Handler.timelines.recover()
    Handler.warden = Warden(Handler.vmfleet, Handler.store.ledger, Handler.timelines.source_of)
    Handler.vmfleet.warden = Handler.warden
    Handler.machines = Machines(Handler.vmfleet, Images(DATA_DIR / "images"), Handler.warden, guest_arch().name)
    Handler.networks = Networks(DATA_DIR / "networks.json", Handler.vmfleet, ledger, Handler.timelines.source_of)
    Handler.stacks = Stacks(Handler.machines, Handler.networks)
    Handler.secrets = SecretStore(DATA_DIR / "secrets", ledger)
    Handler.secrets.recover()
    Handler.plugins = Plugins(DATA_DIR / "plugins")
    Handler.labs = Labs(DATA_DIR / "labs", Handler.store.audit)
    Handler.consoles = Consoles(Handler.vmfleet, Handler.store.audit)
    Handler.pulse = Pulse(Handler.vmfleet)
    Handler.tracer = Tracer(lambda: os.environ.get("AETHER_OTLP_ENDPOINT", ""), __version__)
    Handler.integrity = Integrity(DATA_DIR / "integrity.json", ledger)
    Handler.ai = OllamaClient()
    Handler.engine = InferenceEngine(DATA_DIR / "ai")
    Handler.knowledge = Knowledge([SHARE / "docs"], ledger, Handler.engine)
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
        period_s=float(os.environ.get("STOCHASTICA_RUNTIME_PERIOD_S", "0.1")),
        calibration_ids=calibration_ids,
    )
    Handler.runtime.start()
    Handler.cognition = StochasticaCognition(DATA_DIR / "stochastica-cognition.json")
    runner = JobRunner(
        Handler.store,
        workers=int(os.environ.get("AETHER_WORKERS", "1")),
        timelines=Handler.timelines,
        workspace=Workspace(DATA_DIR / "workspace"),
        warden=Handler.warden,
        plugins=Handler.plugins,
        tracer=Handler.tracer,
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
    Handler.alerts = Alerts(
        Handler.store, Handler.guardian, DATA_DIR, webhook=lambda: os.environ.get("AETHER_ALERT_WEBHOOK", "")
    )
    Handler.alerts.extra["files_changed"] = Handler.integrity.problems
    gate = ModelGate(
        Handler.vmfleet,
        Handler.engine,
        Handler.store.ledger,
        lambda vm_id: Handler.warden.limit(vm_id, "max_ai_tokens_per_day"),
        secrets=Handler.secrets,
        usage=Handler.warden.used,
    )
    Handler.warden.watchers += [
        gate.refresh,
        Handler.networks.refresh,
        Handler.consoles.refresh,
        Handler.pulse.refresh,
        Autosize(Handler.vmfleet).refresh,
        Handler.integrity.refresh,
        Handler.alerts.tick,
        console_routes.connections.check,
    ]
    Handler.pulse.start()
    Handler.tracer.start()
    Handler.warden.start()
    sender = JobRunner(
        Handler.store,
        workers=2,
        kinds=WAITING_KINDS,
        federation=Handler.federation,
        warden=Handler.warden,
        machines=Handler.machines,
        timelines=Handler.timelines,
        stacks=Handler.stacks,
        tracer=Handler.tracer,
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
        server = Server((API_HOST, API_PORT), Handler)
    systemd_notify("READY=1\nSTATUS=AETHER control plane and worker loops started")
    watchdog_stop, watchdog_thread = start_keepalive_watchdog(Handler.store, Handler.runtime, runner)
    container_loopback = os.environ.get("AETHER_LOOPBACK_PUBLISHED_CONTAINER") == "1"
    if not is_loopback(API_HOST) and not container_loopback:
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.minimum_version = ssl.TLSVersion.TLSv1_2
        tls.load_cert_chain(os.environ["AETHER_TLS_CERT"], os.environ["AETHER_TLS_KEY"])
        server.socket = tls.wrap_socket(server.socket, server_side=True, do_handshake_on_connect=False)
        Handler.secure = True
    scheme = "http" if is_loopback(API_HOST) or container_loopback else "https"
    print(f"AETHER control plane at {scheme}://{API_HOST}:{API_PORT}", flush=True)

    share, listen = None, os.environ.get("AETHER_SHARE_LISTEN", "")
    if listen:
        try:
            share = _share(listen)
        except (OSError, ValueError, RuntimeError) as error:
            print(f"WARNING: the address for guests, {listen}, could not be opened: {error}", flush=True)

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
        if share:
            share.shutdown()
            share.server_close()
        Handler.consoles.stop()
        Handler.networks.stop()
        Handler.pulse.stop()
        Handler.tracer.stop()
        Handler.guardian.stop()
        Handler.warden.stop()
        gate.stop()
        Handler.federation.stop()
        sender.stop(timeout=5)
        runner.stop(timeout=20)  # lets a running job hand itself back
        Handler.runtime.stop()
        Handler.engine.stop()
    if console_routes.RESTART.is_set():
        os.execv(sys.executable, [sys.executable, "-m", "aether.api"])


if __name__ == "__main__":
    main()
