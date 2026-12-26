"""Local-first MVCF-X² coordinator; AETHER VMFleet remains lifecycle authority."""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

ID_RE = re.compile(r"^[a-z][a-z0-9-]{0,30}$")
ROLES = {"desktop", "server", "sandbox", "data", "ai", "custom"}
ACTIONS = {"start", "stop", "snapshot"}
MAX_BODY = 65536


class MVCFError(Exception):
    """An expected, safe-to-report MVCF operation failure."""


class AetherClient:
    """Narrow adapter to existing authenticated AETHER endpoints."""

    def __init__(self, base_url: str, token: str, timeout: float = 8.0):
        self.base = base_url.rstrip("/")
        self.token = token
        self.timeout = timeout

    def request(self, path: str, body: dict | None = None):
        if not path.startswith("/api/") or ".." in path:
            raise MVCFError("invalid AETHER API path")
        request = Request(
            self.base + path,
            data=None if body is None else json.dumps(body).encode(),
            headers={
                "Authorization": "Bearer " + self.token,
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
            method="GET" if body is None else "POST",
        )
        try:
            with urlopen(request, timeout=self.timeout) as response:
                return json.loads(response.read(2 * 1024 * 1024))
        except HTTPError as error:
            detail = error.read(4096).decode("utf-8", "replace")
            raise MVCFError(f"AETHER rejected request ({error.code}): {detail}") from None
        except (URLError, TimeoutError, OSError, ValueError) as error:
            raise MVCFError(f"AETHER API unavailable: {error}") from None


class Store:
    """Separate, owner-only metadata store. AETHER's database is never opened."""

    def __init__(self, directory: Path):
        directory = Path(directory)
        if directory.is_symlink():
            raise MVCFError("MVCF state directory must not be a symlink")
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(directory, 0o700)
        self.path = directory / "mvcf.sqlite3"
        self.key_path = directory / "identity.key"
        if self.path.is_symlink() or self.key_path.is_symlink():
            raise MVCFError("MVCF state files must not be symlinks")
        if not self.key_path.exists():
            fd = os.open(self.key_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as stream:
                stream.write(secrets.token_bytes(32))
        os.chmod(self.key_path, 0o600)
        self.key = self.key_path.read_bytes()
        if len(self.key) != 32:
            raise MVCFError("invalid MVCF identity key")
        with self.db() as db:
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS vcos(
                    id TEXT PRIMARY KEY, role TEXT NOT NULL, os_profile TEXT NOT NULL,
                    cpus INTEGER NOT NULL, memory_mib INTEGER NOT NULL, disk_gib INTEGER NOT NULL,
                    epoch INTEGER NOT NULL DEFAULT 1, state TEXT NOT NULL DEFAULT 'registered',
                    backend TEXT NOT NULL DEFAULT 'unobserved', cci_digest TEXT NOT NULL,
                    provision_job_id TEXT, created_at REAL NOT NULL, updated_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS lanes(
                    id TEXT PRIMARY KEY, vco_id TEXT NOT NULL REFERENCES vcos(id),
                    label TEXT NOT NULL, token_hash TEXT NOT NULL, expires_at REAL NOT NULL,
                    quota_bytes INTEGER NOT NULL, revoked INTEGER NOT NULL DEFAULT 0,
                    created_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS capsules(
                    id TEXT PRIMARY KEY, vco_id TEXT NOT NULL REFERENCES vcos(id),
                    kind TEXT NOT NULL, epoch INTEGER NOT NULL, manifest_digest TEXT NOT NULL,
                    backend_ref TEXT, created_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS audit_events(
                    id INTEGER PRIMARY KEY AUTOINCREMENT, event TEXT NOT NULL, subject TEXT NOT NULL,
                    payload_json TEXT NOT NULL, previous_signature TEXT NOT NULL,
                    signature TEXT NOT NULL, created_at REAL NOT NULL
                );
                """
            )
            columns = {row["name"] for row in db.execute("PRAGMA table_info(vcos)")}
            if "provision_job_id" not in columns:
                db.execute("ALTER TABLE vcos ADD COLUMN provision_job_id TEXT")
        if self.path.exists():
            os.chmod(self.path, 0o600)

    @contextmanager
    def db(self):
        db = sqlite3.connect(self.path, timeout=5)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA busy_timeout=5000")
        try:
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def sign(self, payload: dict) -> str:
        encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        return hmac.new(self.key, encoded, hashlib.sha256).hexdigest()

    def rows(self, table: str):
        if table not in {"vcos", "lanes", "capsules", "audit_events"}:
            raise MVCFError("invalid collection")
        ordering = "id DESC" if table == "audit_events" else "created_at DESC"
        with self.db() as db:
            return [dict(row) for row in db.execute(f"SELECT * FROM {table} ORDER BY {ordering}")]

    def record_audit(self, db, event: str, subject: str, payload: dict):
        previous = db.execute(
            "SELECT signature FROM audit_events ORDER BY id DESC LIMIT 1"
        ).fetchone()
        previous_signature = previous["signature"] if previous else ""
        created_at = time.time()
        payload_json = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        signed = {
            "event": event,
            "subject": subject,
            "payload": json.loads(payload_json),
            "previous_signature": previous_signature,
            "created_at": created_at,
        }
        signature = self.sign(signed)
        db.execute(
            """INSERT INTO audit_events(
                event,subject,payload_json,previous_signature,signature,created_at
            ) VALUES(?,?,?,?,?,?)""",
            (event, subject, payload_json, previous_signature, signature, created_at),
        )


class Coordinator:
    """MVCF contract manager; AETHER owns all actual VM execution."""

    def __init__(self, store: Store, aether: AetherClient):
        self.store = store
        self.aether = aether

    def overview(self):
        observed = {}
        paths = {
            "fleet": "/api/vms",
            "host": "/api/host",
            "resources": "/api/resources",
            "fabric": "/api/realm-fabric",
            "hypervisors": "/api/hypervisors",
            "nodes": "/api/nodes",
            "timelines": "/api/timelines",
        }
        for key, path in paths.items():
            try:
                observed[key] = {"available": True, "data": self.aether.request(path)}
            except MVCFError as error:
                observed[key] = {"available": False, "reason": str(error)[:240]}
        fleet = observed.get("fleet", {}).get("data", {})
        instances = {item.get("id"): item for item in fleet.get("instances", [])}
        vcos = []
        for item in self.store.rows("vcos"):
            vm = instances.get(item["id"], {})
            provision = {}
            local_state = item["state"]
            if item.get("provision_job_id") and local_state == "provisioning":
                try:
                    provision = self.aether.request("/api/jobs/" + item["provision_job_id"])
                    job_status = provision.get("status", "")
                    if job_status == "completed":
                        local_state = "ready"
                    elif job_status in {"failed", "cancelled"}:
                        local_state = "provision_failed"
                    if local_state != item["state"]:
                        with self.store.db() as db:
                            db.execute(
                                "UPDATE vcos SET state=?,updated_at=? WHERE id=?",
                                (local_state, time.time(), item["id"]),
                            )
                except MVCFError as error:
                    provision = {"status": "unavailable", "error": str(error)[:200]}
            vcos.append(
                {
                    **item,
                    "state": local_state,
                    "runtime_status": vm.get("status", "not_found"),
                    "runtime_memory_mib": vm.get("memory_mib", 0),
                    "runtime_cpus": vm.get("cpus", 0),
                    "provision_status": provision.get(
                        "status",
                        local_state if local_state in {"planning", "provisioning", "provision_failed"} else "",
                    ),
                    "provision_error": provision.get("error", ""),
                }
            )
        return {
            "schema": "mvcf-x2.overview.v1",
            "coordinator": "ready",
            "authority": "AETHER VMFleet owns VM lifecycle",
            "vcos": vcos,
            "lanes": self.store.rows("lanes"),
            "capsules": self.store.rows("capsules"),
            "audit_events": self.store.rows("audit_events")[:100],
            "observations": observed,
            "implementation": {
                "vco_registry": "implemented",
                "aether_vm_adapter": "implemented",
                "local_hmac_identity": "implemented_not_remote_attestation",
                "presence_lane_registry": "implemented_metadata_only",
                "stc_manifest": "implemented_metadata_only",
                "remote_incarnation": "not_implemented",
                "quic_webrtc_transport": "not_implemented",
                "hardware_zero_copy_dcb": "not_implemented",
                "smmu_interrupt_remapping": "host_capability_dependent_not_owned_here",
                "full_ram_checkpoint": "not_claimed_use_aether_backend_evidence",
            },
        }

    def create_vco(self, data: dict):
        vm_id = data.get("id")
        role = data.get("role", "desktop")
        profile = data.get("os_profile", "ubuntu-24.04-arm64")
        cpus = data.get("cpus", 2 if role == "desktop" else 1)
        memory = data.get("memory_mib", 2048)
        disk = data.get("disk_gib", 32)
        if not isinstance(vm_id, str) or not ID_RE.fullmatch(vm_id) or vm_id == "default":
            raise MVCFError("VCO id must be a new lower-case identifier")
        if role not in ROLES:
            raise MVCFError("unsupported VCO role")
        if profile != "ubuntu-24.04-arm64":
            raise MVCFError("this provisioning release supports the Ubuntu 24.04 ARM64 catalogue profile only")
        if not isinstance(cpus, int) or isinstance(cpus, bool) or not 1 <= cpus <= 8:
            raise MVCFError("cpus must be 1..8")
        minimum_memory = 2048 if role == "desktop" else 512
        minimum_disk = 32 if role == "desktop" else 16
        if not isinstance(memory, int) or isinstance(memory, bool) or not minimum_memory <= memory <= 8192:
            raise MVCFError(f"memory_mib must be {minimum_memory}..8192 for this VCO role")
        if not isinstance(disk, int) or isinstance(disk, bool) or not minimum_disk <= disk <= 512:
            raise MVCFError(f"disk_gib must be {minimum_disk}..512 for this VCO role")
        contract = {
            "id": vm_id,
            "role": role,
            "os_profile": profile,
            "cpus": cpus,
            "memory_mib": memory,
            "disk_gib": disk,
            "epoch": 1,
            "fabric": "flat-sibling",
            "swap_policy": "zero-swap-target",
            "backend_policy": "capability-detected",
        }
        host = self.aether.request("/api/host")
        if host.get("machine") not in {"aarch64", "arm64"}:
            raise MVCFError("Ubuntu 24.04 ARM64 VCOs require an AArch64 AETHER host")
        machine = {
            "name": vm_id,
            "os": "ubuntu-24",
            "memory_mib": memory,
            "cpus": cpus,
            "disk_gib": disk,
            "features": (
                {"gpu": "virtio"}
                if role == "desktop"
                else {"network": "isolated"} if role == "sandbox" else {}
            ),
        }
        if role == "sandbox":
            machine["policy"] = "sandbox"
        if role == "desktop":
            machine["packages"] = ["ubuntu-desktop-minimal"]
            machine["run"] = [
                "systemctl set-default graphical.target",
                "systemctl enable gdm3",
                "printf '%s\\n' '[daemon]' 'AutomaticLoginEnable=True' 'AutomaticLogin=ubuntu' > /etc/gdm3/custom.conf",
                "systemctl restart gdm3",
            ]
        digest = self.store.sign(contract)
        now = time.time()
        with self.store.db() as db:
            if db.execute("SELECT 1 FROM vcos WHERE id=?", (vm_id,)).fetchone():
                raise MVCFError("VCO already exists")
            db.execute(
                """INSERT INTO vcos(
                    id,role,os_profile,cpus,memory_mib,disk_gib,epoch,state,backend,
                    cci_digest,provision_job_id,created_at,updated_at
                ) VALUES(?,?,?,?,?,?,1,'planning','pending',?,NULL,?,?)""",
                (vm_id, role, profile, cpus, memory, disk, digest, now, now),
            )
            self.store.record_audit(db, "vco_registered", vm_id, contract)
        try:
            plan = self.aether.request("/api/machines/plan", {"machine": machine})
            if plan.get("blocked"):
                raise MVCFError("AETHER machine plan blocked provisioning: " + "; ".join(plan["blocked"]))
            job = self.aether.request(
                "/api/jobs",
                {"kind": "machine_up", "payload": {"machine": plan["spec"]}},
            )
            job_id = job.get("id")
            if not isinstance(job_id, str) or not re.fullmatch(r"[0-9a-f]{32}", job_id):
                raise MVCFError("AETHER did not return a valid machine provisioning job id")
            digest = self.store.sign({**contract, "machine_digest": plan.get("digest", "")})
            now = time.time()
            with self.store.db() as db:
                db.execute(
                    """UPDATE vcos SET state='provisioning',backend='aether-machine-up',
                    cci_digest=?,provision_job_id=?,updated_at=? WHERE id=?""",
                    (digest, job_id, now, vm_id),
                )
                self.store.record_audit(
                    db,
                    "vco_provisioning_requested",
                    vm_id,
                    {"job_id": job_id, "machine_digest": plan.get("digest", ""), "role": role},
                )
        except Exception as error:
            with self.store.db() as db:
                db.execute(
                    "UPDATE vcos SET state='provision_failed',updated_at=? WHERE id=?",
                    (time.time(), vm_id),
                )
                self.store.record_audit(
                    db,
                    "vco_provisioning_failed",
                    vm_id,
                    {"error": str(error)[:400]},
                )
            raise
        return {
            "vco": contract,
            "cci_digest": digest,
            "runtime": "provisioning",
            "provision_job_id": job_id,
            "machine_digest": plan.get("digest"),
            "desktop": role == "desktop",
            "note": "Ubuntu cloud image and graphical packages are provisioned by AETHER's existing machine_up job.",
        }

    def action(self, vm_id: str, action: str):
        if not ID_RE.fullmatch(vm_id) or action not in ACTIONS:
            raise MVCFError("invalid VCO action")
        with self.store.db() as db:
            row = db.execute("SELECT * FROM vcos WHERE id=?", (vm_id,)).fetchone()
            if row is None:
                raise MVCFError("VCO does not exist")
            if row["state"] in {"planning", "provisioning"}:
                raise MVCFError("VCO provisioning is still in progress")
            if row["state"] == "provision_failed":
                raise MVCFError("VCO provisioning failed; inspect its AETHER job before retrying")
            if action == "start":
                result = self.aether.request(
                    f"/api/vms/{vm_id}/start",
                    {"memory_mib": row["memory_mib"], "cpus": row["cpus"], "accelerator": "auto"},
                )
            elif action == "stop":
                result = self.aether.request(f"/api/vms/{vm_id}/stop", {})
            else:
                result = self.aether.request(f"/api/vms/{vm_id}/snapshot", {})
                manifest = {"vco_id": vm_id, "epoch": row["epoch"], "result": result}
                digest = self.store.sign(manifest)
                capsule_id = secrets.token_hex(12)
                db.execute(
                    """INSERT INTO capsules(
                        id,vco_id,kind,epoch,manifest_digest,backend_ref,created_at
                    ) VALUES(?,?,?,?,?,?,?)""",
                    (
                        capsule_id,
                        vm_id,
                        "aether-backend-snapshot-reference",
                        row["epoch"],
                        digest,
                        str(result.get("name", ""))[:256],
                        time.time(),
                    ),
                )
            new_state = "running" if action == "start" else "stopped" if action == "stop" else row["state"]
            db.execute(
                "UPDATE vcos SET state=?,updated_at=? WHERE id=?",
                (new_state, time.time(), vm_id),
            )
            self.store.record_audit(db, "vco_" + action, vm_id, {"result": result})
        return {"action": action, "vco_id": vm_id, "result": result}

    def create_lane(self, data: dict):
        vm_id = data.get("vco_id")
        label = str(data.get("label", "Remote session"))[:80]
        ttl = data.get("ttl_s", 3600)
        quota = data.get("quota_bytes", 104857600)
        if not isinstance(vm_id, str) or not ID_RE.fullmatch(vm_id):
            raise MVCFError("valid vco_id required")
        if not isinstance(ttl, int) or isinstance(ttl, bool) or not 60 <= ttl <= 86400:
            raise MVCFError("ttl_s must be 60..86400")
        if not isinstance(quota, int) or isinstance(quota, bool) or not 1024 <= quota <= 1073741824:
            raise MVCFError("quota_bytes must be 1024..1073741824")
        lane_id = secrets.token_urlsafe(12)
        token = secrets.token_urlsafe(32)
        now = time.time()
        with self.store.db() as db:
            if not db.execute("SELECT 1 FROM vcos WHERE id=?", (vm_id,)).fetchone():
                raise MVCFError("VCO does not exist")
            db.execute(
                """INSERT INTO lanes(id,vco_id,label,token_hash,expires_at,quota_bytes,created_at)
                VALUES(?,?,?,?,?,?,?)""",
                (lane_id, vm_id, label, hashlib.sha256(token.encode()).hexdigest(), now + ttl, quota, now),
            )
            self.store.record_audit(
                db,
                "presence_lane_created",
                lane_id,
                {"vco_id": vm_id, "expires_at": now + ttl, "quota_bytes": quota},
            )
        return {
            "lane_id": lane_id,
            "token": token,
            "expires_in_s": ttl,
            "transport": "metadata_only_no_remote_tunnel_yet",
        }

    def revoke_lane(self, lane_id: str):
        with self.store.db() as db:
            cursor = db.execute("UPDATE lanes SET revoked=1 WHERE id=?", (lane_id,))
            if not cursor.rowcount:
                raise MVCFError("presence lane does not exist")
            self.store.record_audit(db, "presence_lane_revoked", lane_id, {})
        return {"revoked": True, "lane_id": lane_id}


def _validate_local_aether_url(value: str) -> str:
    parsed = urlsplit(value)
    if (
        parsed.scheme not in {"http", "https"}
        or parsed.hostname not in {"127.0.0.1", "localhost", "::1"}
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
        or parsed.path not in {"", "/"}
    ):
        raise MVCFError("AETHER_API_URL must target a loopback AETHER endpoint")
    return value.rstrip("/")


def build_server():
    state = Path(os.environ.get("MVCF_X2_STATE_DIR", "~/.local/share/aether/mvcf-x2")).expanduser()
    bind = os.environ.get("MVCF_X2_HOST", "127.0.0.1")
    port = int(os.environ.get("MVCF_X2_PORT", "8790"))
    origin = os.environ.get("MVCF_X2_ALLOWED_ORIGIN", "http://127.0.0.1:8790").rstrip("/")
    base = _validate_local_aether_url(os.environ.get("AETHER_API_URL", "http://127.0.0.1:8787"))
    ui_dir = Path(__file__).resolve().parents[2] / "ui" / "mvcf-x2"
    if not ui_dir.is_dir():
        raise MVCFError("MVCF UI assets are missing; run the coordinator from the AETHER repository checkout")
    aether_token = os.environ.get("AETHER_OPERATOR_TOKEN", "")
    if bind not in {"127.0.0.1", "::1", "localhost"}:
        raise MVCFError("non-loopback bind disabled in this release")
    if len(aether_token) < 16:
        raise MVCFError("configure existing AETHER_OPERATOR_TOKEN; MVCF does not weaken AETHER authentication")
    store = Store(state)
    token_path = state / "operator.token"
    if token_path.is_symlink():
        raise MVCFError("MVCF operator token must not be a symlink")
    if not token_path.exists():
        fd = os.open(token_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(secrets.token_urlsafe(36) + "\n")
    os.chmod(token_path, 0o600)
    mvcf_token = token_path.read_text(encoding="utf-8").strip()
    if len(mvcf_token) < 32 or hmac.compare_digest(mvcf_token, aether_token):
        raise MVCFError("invalid MVCF token or token reuse")
    coordinator = Coordinator(store, AetherClient(base, aether_token))

    class Handler(BaseHTTPRequestHandler):
        def reply(self, status: int, value: dict):
            raw = json.dumps(value, separators=(",", ":")).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            if self.headers.get("Origin", "") == origin:
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header("Vary", "Origin")
            self.end_headers()
            self.wfile.write(raw)

        def authorized(self):
            scheme, _, supplied = self.headers.get("Authorization", "").partition(" ")
            return scheme.lower() == "bearer" and hmac.compare_digest(supplied.encode(), mvcf_token.encode())

        def do_OPTIONS(self):
            if self.headers.get("Origin") != origin:
                return self.reply(403, {"error": "origin rejected"})
            self.send_response(204)
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Access-Control-Allow-Headers", "Authorization, Content-Type")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Max-Age", "300")
            self.end_headers()

        def send_asset(self, name: str, content_type: str):
            try:
                raw = (ui_dir / name).read_bytes()
            except OSError:
                return self.reply(404, {"error": "MVCF UI asset not found"})
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                "connect-src 'self'; img-src 'self' data: blob:; base-uri 'none'; "
                "form-action 'self'; frame-ancestors 'none'",
            )
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            asset_path = urlsplit(self.path).path
            if asset_path in {"/ui/mvcf-x2/", "/ui/mvcf-x2/index.html"}:
                return self.send_asset("index.html", "text/html; charset=utf-8")
            if asset_path == "/ui/mvcf-x2/app.js":
                return self.send_asset("app.js", "text/javascript; charset=utf-8")
            if self.path == "/health":
                return self.reply(200, {"ok": True, "service": "mvcf-x2"})
            if not self.authorized():
                return self.reply(401, {"error": "MVCF operator token required"})
            if self.path == "/api/v1/overview":
                try:
                    return self.reply(200, coordinator.overview())
                except MVCFError as error:
                    return self.reply(503, {"error": str(error)})
            if self.path == "/api/v1/lanes":
                return self.reply(200, {"lanes": store.rows("lanes")})
            if self.path == "/api/v1/capsules":
                return self.reply(200, {"capsules": store.rows("capsules")})
            return self.reply(404, {"error": "not found"})

        def do_POST(self):
            if self.headers.get("Origin") != origin:
                return self.reply(403, {"error": "origin rejected"})
            if not self.authorized():
                return self.reply(401, {"error": "MVCF operator token required"})
            length = self.headers.get("Content-Length", "")
            if not length.isdigit() or int(length) > MAX_BODY:
                return self.reply(413, {"error": "invalid or oversized body"})
            try:
                body = json.loads(self.rfile.read(int(length)) or b"{}")
                if not isinstance(body, dict):
                    raise MVCFError("JSON object required")
                if self.path == "/api/v1/vcos":
                    return self.reply(201, coordinator.create_vco(body))
                match = re.fullmatch(r"/api/v1/vcos/([a-z][a-z0-9-]{0,30})/(start|stop|snapshot)", self.path)
                if match:
                    return self.reply(200, coordinator.action(*match.groups()))
                if self.path == "/api/v1/lanes":
                    return self.reply(201, coordinator.create_lane(body))
                match = re.fullmatch(r"/api/v1/lanes/([A-Za-z0-9_-]{1,64})/revoke", self.path)
                if match:
                    return self.reply(200, coordinator.revoke_lane(match.group(1)))
                return self.reply(404, {"error": "not found"})
            except (MVCFError, ValueError, KeyError) as error:
                return self.reply(400, {"error": str(error)[:400]})
            except Exception as error:
                return self.reply(503, {"error": "operation failed safely: " + str(error)[:240]})

        def log_message(self, fmt, *args):
            print("mvcf-x2: " + (fmt % args), flush=True)

    server = ThreadingHTTPServer((bind, port), Handler)
    server.daemon_threads = True
    print(f"MVCF-X² coordinator listening on http://{bind}:{port}")
    print(f"MVCF token: {token_path} (owner-readable only)")
    print("AETHER remains VM lifecycle authority; public listener disabled.")
    return server


def main():
    server = build_server()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
