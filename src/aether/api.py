import hmac
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, urlsplit

from .architecture import registry
from .coverage import coverage
from .host import snapshot
from .jobs import JobStore
from .resources import snapshot as resource_snapshot
from .workers import JobRunner

ROOT = Path(__file__).resolve().parents[2]
ACTIONS = {
    "os_build": "os/build-os.sh",
    "vm_preflight": "scripts/run-vm.sh",
    "platform_verify": "scripts/verify-platform.sh",
    "gaming_preflight": "scripts/gaming-mode.sh",
    "meta_observe": "scripts/meta-agent.sh",
}


class Handler(BaseHTTPRequestHandler):
    store = None

    def send_json(self, status, obj):
        body = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _allowed_host(self):
        raw_host = self.headers.get("Host", "")
        parsed = urlsplit("//" + raw_host)
        configured = os.environ.get(
            "AETHER_ALLOWED_HOSTS", "localhost,127.0.0.1,[::1]"
        )
        allowed = {item.strip().strip("[]").lower() for item in configured.split(",") if item.strip()}
        return bool(parsed.hostname and parsed.hostname.lower() in allowed)

    def _same_origin(self):
        origin = self.headers.get("Origin")
        if not origin:
            return True  # Non-browser local clients do not send Origin.
        parsed_origin = urlsplit(origin)
        request_host = urlsplit("//" + self.headers.get("Host", ""))
        try:
            return (
                parsed_origin.scheme in {"http", "https"}
                and parsed_origin.hostname == request_host.hostname
                and parsed_origin.port == request_host.port
            )
        except ValueError:
            return False

    def do_GET(self):
        if not self._allowed_host():
            return self.send_json(400, {"error": "host header is not allowlisted"})
        path = urlparse(self.path).path
        if path == "/":
            body = (ROOT / "ui/index.html").read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; style-src 'unsafe-inline'; "
                "script-src 'unsafe-inline'; connect-src 'self'",
            )
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path == "/api/health":
            return self.send_json(
                200, {"ok": True, "service": "aether-control", "version": "0.3.0"}
            )
        if path == "/metrics":
            state = snapshot()
            capabilities = state["capabilities"]
            lines = [
                "# HELP aether_cpu_threads Logical CPU threads visible to the process.",
                "# TYPE aether_cpu_threads gauge",
                f"aether_cpu_threads {state.get('cpu_count') or 0}",
                "# HELP aether_kvm_available Whether KVM is accessible.",
                "# TYPE aether_kvm_available gauge",
                f"aether_kvm_available {1 if capabilities.get('kvm') else 0}",
                "# HELP aether_vfio_available Whether VFIO is present.",
                "# TYPE aether_vfio_available gauge",
                f"aether_vfio_available {1 if capabilities.get('vfio') else 0}",
            ]
            body = ("\n".join(lines) + "\n").encode()
            self.send_response(200)
            self.send_header(
                "Content-Type", "text/plain; version=0.0.4; charset=utf-8"
            )
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path == "/api/host":
            return self.send_json(200, snapshot())
        if path == "/api/capabilities":
            return self.send_json(200, snapshot()["capabilities"])
        if path == "/api/resources":
            return self.send_json(200, resource_snapshot())
        if path == "/api/architecture":
            return self.send_json(200, registry())
        if path == "/api/coverage":
            return self.send_json(200, coverage())
        if path == "/api/jobs":
            return self.send_json(200, {"jobs": self.store.list()})
        if path == "/api/audit":
            return self.send_json(200, {"events": self.store.list_audit()})
        return self.send_json(404, {"error": "not found"})

    def _authorized_operator(self):
        expected = os.environ.get("AETHER_OPERATOR_TOKEN", "")
        if not expected:
            self.store.audit("anonymous", "operator_actions_disabled", "POST", {
                "path": urlparse(self.path).path,
                "reason": "AETHER_OPERATOR_TOKEN is not configured",
            })
            self.send_json(503, {
                "error": "operator actions are disabled; configure AETHER_OPERATOR_TOKEN"
            })
            return False
        authorization = self.headers.get("Authorization", "")
        scheme, separator, supplied = authorization.partition(" ")
        if (scheme.lower() != "bearer" or not separator
                or not hmac.compare_digest(supplied, expected)):
            self.store.audit("anonymous", "operator_auth_failed", "POST", {
                "path": urlparse(self.path).path,
            })
            self.send_json(401, {"error": "valid operator bearer token required"})
            return False
        return True

    def do_POST(self):
        if not self._allowed_host():
            return self.send_json(400, {"error": "host header is not allowlisted"})
        if not self._same_origin():
            return self.send_json(403, {"error": "cross-origin operation rejected"})
        path = urlparse(self.path).path
        if path not in {"/api/jobs", "/api/actions"}:
            return self.send_json(404, {"error": "not found"})
        if not self._authorized_operator():
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length < 1 or length > 1024:
                return self.send_json(
                    413, {"error": "request size must be 1..1024 bytes"}
                )
            data = json.loads(self.rfile.read(length))
            if path == "/api/jobs":
                result = self.store.submit(str(data.get("kind", "")))
                self.store.audit("authenticated_operator", "job_requested", result["kind"], {
                    "job_id": result["id"],
                })
            else:
                action = str(data.get("action", ""))
                if action not in ACTIONS:
                    return self.send_json(400, {"error": "action is not allowlisted"})
                kind = {
                    "os_build": "os_build_request",
                    "platform_verify": "host_snapshot",
                    "vm_preflight": "vm_preflight",
                    "gaming_preflight": "gaming_preflight",
                    "meta_observe": "meta_observe",
                }[action]
                result = self.store.submit(kind)
                self.store.audit("authenticated_operator", "action_requested", action, {
                    "job_id": result["id"],
                    "execution": (
                        "awaiting_operator" if result["status"] == "awaiting_operator"
                        else "read_only_worker"
                    ),
                })
                result.update({
                    "requested_action": action,
                    "implementation": ACTIONS[action],
                    "execution": (
                        "awaiting-explicit-host-operator"
                        if result["status"] == "awaiting_operator"
                        else "read-only-worker"
                    ),
                })
            return self.send_json(202, result)
        except (ValueError, json.JSONDecodeError) as error:
            return self.send_json(400, {"error": str(error)})

    def log_message(self, fmt, *args):
        print("aether-api:", fmt % args)


def main():
    Handler.store = JobStore(os.environ.get("AETHER_DB", "var/jobs.sqlite3"))
    runner = JobRunner(Handler.store, workers=int(os.environ.get("AETHER_WORKERS", "1")))
    runner.start()
    host = os.environ.get("AETHER_HOST", "127.0.0.1")
    port = int(os.environ.get("AETHER_PORT", "8787"))
    print(f"AETHER control plane at http://{host}:{port}")
    try:
        ThreadingHTTPServer((host, port), Handler).serve_forever()
    finally:
        runner.stop()


if __name__ == "__main__":
    main()
