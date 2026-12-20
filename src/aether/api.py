import hmac
import json
import math
import mimetypes
import os
import ssl
import signal
import socket
import subprocess
import shutil
import threading
import time
import ipaddress
import re
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from urllib.parse import urlparse,urlsplit

from .ai import OllamaClient,AIError
from .architecture import registry
from .coverage import coverage
from .config import API_HOST,API_PORT,DB_PATH,DATA_DIR,UI_FILE,STOCHASTICA_DIR,MAX_BODY_BYTES
from .host import snapshot
from .jobs import JobStore,JobQueueFull
from .meta import MetaEngine
from .nats_bus import JetStreamBus,BusError
from .resources import snapshot as resource_snapshot
from .topology import snapshot as cpu_topology
from .cpu_features import snapshot as cpu_features
from .placement import plan_placement
from .security import is_loopback,require_bind
from .stochastica_runtime import StochasticaRuntime,verify_harvester_signature
from .stochastica_cognition import StochasticaCognition
from .vm import VMManager,VMError
from .vmfleet import VMFleet,VMFleetError
from .kubevirt import KubeVirtClient,KubeVirtError
from .libvirt_probe import LibvirtProbe
from .hypervisors import HypervisorInventory
from .realm_fabric import AdaptiveRealmFabric
from .cloud_hypervisor import CloudHypervisorManager,CloudHypervisorError
from .workers import JobRunner
from .aether_native import AetherNativeRuntime
from .aether_capsule import Genome


def _is_loopback_client(address):
    try:
        return ipaddress.ip_address(address[0].split("%", 1)[0]).is_loopback
    except (IndexError, TypeError, ValueError):
        return False


def _diagnostic_snapshot(store, runtime, runner, vm, kubevirt, bus=None, ai=None):
    """Aggregate live, read-only evidence across the control plane and compute stack."""
    health = _health_snapshot(store, runtime, runner)
    checks = []

    def add(name, status, detail, repair=None):
        checks.append({"name": name, "status": status, "detail": detail, "repair": repair})

    try:
        with store.db() as connection:
            integrity = connection.execute("PRAGMA quick_check(1)").fetchone()[0]
        database_ok = integrity == "ok"
        add("database", "healthy" if database_ok else "critical",
            "SQLite quick_check passed" if database_ok else "SQLite quick_check: " + str(integrity))
    except Exception as error:
        add("database", "critical", "SQLite integrity probe failed: " + str(error))

    worker_threads = runner.threads if runner is not None else []
    live_workers = [thread.name for thread in worker_threads if thread.is_alive()]
    worker_ok = runner is not None and len(live_workers) == runner.workers
    add("job_workers", "healthy" if worker_ok else "degraded",
        "{0}/{1} worker threads alive".format(len(live_workers), runner.workers if runner else 0),
        None if worker_ok else "restart_missing_job_workers")

    runtime_status = {}
    try:
        runtime_status = runtime.status() if runtime is not None else {}
        runtime_ok = bool(runtime_status.get("state") == "LIVE" and
                          runtime_status.get("ticks", 0) > 0 and
                          runtime_status.get("last_tick_age_s", float("inf")) <=
                          max(2.0, float(runtime.period_s) * 10.0))
        add("stochastica_runtime", "healthy" if runtime_ok else "degraded",
            "state={0}; ticks={1}; last_tick_age_s={2}".format(
                runtime_status.get("state", "unavailable"),
                runtime_status.get("ticks", 0),
                runtime_status.get("last_tick_age_s", "unknown")),
            None if runtime_ok or runtime is None else "restart_stochastica_runtime")
    except Exception as error:
        runtime_status = {"error": str(error)}
        add("stochastica_runtime", "unavailable", str(error))

    reservoir = runtime_status.get("reservoir") or {}
    security = runtime_status.get("security") or {}
    entropy_values = (reservoir.get("entropy_credit_bits"), security.get("sensor_entropy_credit_bits"))
    if all(value == 0 for value in entropy_values):
        entropy_state, entropy_detail = "healthy", "sensor-derived cryptographic entropy credit is fixed at zero"
    elif any(value not in (None, 0) for value in entropy_values):
        entropy_state, entropy_detail = "critical", "non-zero sensor-derived entropy credit detected"
    else:
        entropy_state, entropy_detail = "not_observed", "runtime did not expose both entropy-credit invariants"
    add("entropy_security_invariant", entropy_state, entropy_detail)

    sensors = runtime_status.get("host_sensors") or {}
    thermal = sensors.get("thermal_c")
    thermal_values = thermal if isinstance(thermal, list) else ([thermal] if isinstance(thermal, (int, float)) else [])
    thermal_values = [float(value) for value in thermal_values if isinstance(value, (int, float))]
    add("thermal_telemetry", "healthy" if thermal_values else "not_observed",
        "read-only thermal channels={0}; maximum_c={1}".format(
            len(thermal_values), round(max(thermal_values), 2) if thermal_values else "unknown"))

    harvester = runtime_status.get("energy_harvester") or {}
    harvester_state = harvester.get("status", "UNKNOWN")
    if harvester_state == "NOT_CONNECTED":
        harvester_health = "not_configured"
    elif harvester_state in ("AUTHENTICATED_UNVERIFIED", "CALIBRATION_ID_ALLOWLISTED"):
        harvester_health = "degraded"
    elif harvester_state == "STALE":
        harvester_health = "degraded"
    else:
        harvester_health = "not_observed"
    add("physical_harvester", harvester_health,
        "state={0}; calibration allowlisting is not independent instrument validation".format(harvester_state))

    try:
        host_status = snapshot()
        add("host_telemetry", "healthy" if host_status.get("cpu_count") else "degraded",
            "machine={0}; logical_cpus={1}".format(
                host_status.get("machine", "unknown"), host_status.get("cpu_count", 0)))
    except Exception as error:
        host_status = {"error": str(error)}
        add("host_telemetry", "unavailable", str(error))

    try:
        resources_status = resource_snapshot()
        add("cgroup_resources", "healthy" if resources_status.get("cgroup_version") == 2 else "degraded",
            "cgroup_version={0}; enforcement={1}".format(
                resources_status.get("cgroup_version", "unknown"),
                resources_status.get("enforcement", "unknown")))
    except Exception as error:
        resources_status = {"error": str(error)}
        add("cgroup_resources", "unavailable", str(error))

    try:
        storage_path = Path(DB_PATH).parent
        if not storage_path.exists():
            storage_path = Path.cwd()
        usage = shutil.disk_usage(storage_path)
        free_percent = (usage.free / usage.total * 100.0) if usage.total else 0.0
        storage_state = "healthy" if free_percent >= 5.0 and usage.free >= 512 * 1024 * 1024 else "degraded"
        add("storage_capacity", storage_state,
            "free_bytes={0}; free_percent={1:.1f}".format(usage.free, free_percent))
        storage_status = {"path": str(storage_path), "total_bytes": usage.total,
                          "used_bytes": usage.used, "free_bytes": usage.free,
                          "free_percent": round(free_percent, 2)}
    except OSError as error:
        storage_status = {"error": str(error)}
        add("storage_capacity", "unavailable", str(error))

    try:
        vm_status = vm.status()
        vm_preflight = vm.preflight()
        qemu_ok = bool(vm_preflight.get("qemu"))
        add("qemu_runtime", "healthy" if qemu_ok else "unavailable",
            "QEMU executable detected" if qemu_ok else "QEMU system emulator is not installed")
        kvm_ok = bool(vm_preflight.get("kvm_device"))
        add("kvm_acceleration", "healthy" if kvm_ok else "degraded",
            "KVM device accessible" if kvm_ok else "KVM unavailable; TCG fallback may be used")
    except Exception as error:
        vm_status, vm_preflight = {"error": str(error)}, {"error": str(error)}
        add("virtual_machine", "unavailable", str(error))

    vm_state = vm_status.get("status") if isinstance(vm_status, dict) else None
    vm_pid = vm_status.get("pid") if isinstance(vm_status, dict) else None
    vm_lifecycle_state = "healthy" if vm_state in ("running", "paused", "stopped") else "degraded"
    add("vm_lifecycle", vm_lifecycle_state,
        "state={0}; pid={1}; accelerator={2}; boot_mode={3}".format(
            vm_state or "unknown", vm_pid or "none",
            vm_status.get("accelerator", "none") if isinstance(vm_status, dict) else "unknown",
            vm_status.get("boot_mode", "none") if isinstance(vm_status, dict) else "unknown"))

    disk_path = Path(vm_status.get("disk", vm_preflight.get("disk", ""))) if isinstance(vm_status, dict) else Path()
    qemu_img = vm_preflight.get("qemu_img") if isinstance(vm_preflight, dict) else None
    if not disk_path.is_file():
        add("vm_disk_integrity", "not_configured", "configured guest disk does not exist")
    elif vm_state in ("running", "paused"):
        add("vm_disk_integrity", "not_observed",
            "deferred: qemu-img integrity checks are unsafe against an active guest disk")
    elif vm_state != "stopped":
        add("vm_disk_integrity", "unavailable",
            "guest lifecycle state is not verified stopped; disk check was not attempted")
    elif not qemu_img:
        add("vm_disk_integrity", "unavailable", "qemu-img is not installed; disk integrity was not checked")
    else:
        try:
            disk_check = subprocess.run([qemu_img, "check", str(disk_path)], check=False,
                                        capture_output=True, text=True, timeout=30)
            add("vm_disk_integrity", "healthy" if disk_check.returncode == 0 else "critical",
                "qemu-img check exit={0}; {1}".format(disk_check.returncode,
                    (disk_check.stdout or disk_check.stderr or "no detail").strip()[:240]))
        except (OSError, subprocess.SubprocessError) as error:
            add("vm_disk_integrity", "unavailable", "disk integrity check failed to execute: " + str(error))

    try:
        snapshot_inventory = vm.list_snapshots()
        snapshots = snapshot_inventory.get("snapshots", [])
        invalid_snapshots = [item for item in snapshots if not item.get("verified")]
        snapshot_state = "degraded" if invalid_snapshots else "healthy"
        add("vm_snapshot_integrity", snapshot_state,
            "verified={0}; invalid_or_unverified={1}".format(
                len(snapshots) - len(invalid_snapshots), len(invalid_snapshots)))
    except Exception as error:
        snapshot_inventory = {"snapshots": [], "error": str(error)}
        add("vm_snapshot_integrity", "unavailable", str(error))

    try:
        kubevirt_status = kubevirt.status() if kubevirt is not None else {"configured": False, "available": False}
        if not kubevirt_status.get("configured"):
            kubevirt_state, kubevirt_detail = "not_configured", "Kubernetes service-account access is not mounted"
        elif not kubevirt_status.get("available"):
            kubevirt_state, kubevirt_detail = "degraded", kubevirt_status.get("reason", "Kubernetes API unavailable")
        else:
            kubevirt_state, kubevirt_detail = "healthy", "KubeVirt API adapter is reachable"
        add("kubevirt_guest_plane", kubevirt_state, kubevirt_detail)
    except Exception as error:
        kubevirt_status = {"error": str(error)}
        add("kubevirt_guest_plane", "unavailable", str(error))

    try:
        bus_status = bus.status() if bus is not None else {"available": False, "configured": False}
        if not bus_status.get("available"):
            bus_state = "not_configured" if bus is None else "unavailable"
        else:
            streams = bus_status.get("streams") or {}
            bus_state = "healthy" if streams and all(item.get("exists") for item in streams.values()) else "degraded"
        add("jetstream_bus", bus_state,
            "available={0}; streams={1}".format(bus_status.get("available", False),
                                                len(bus_status.get("streams") or {})))
    except Exception as error:
        bus_status = {"available": False, "error": str(error)}
        add("jetstream_bus", "unavailable", str(error))

    try:
        ai_status = ai.status() if ai is not None else {"available": False, "configured": False}
        ai_state = "healthy" if ai_status.get("available") else ("not_configured" if ai is None else "degraded")
        add("local_ai_runtime", ai_state,
            "available={0}; model_available={1}".format(
                ai_status.get("available", False), ai_status.get("model_available", False)))
    except Exception as error:
        ai_status = {"available": False, "error": str(error)}
        add("local_ai_runtime", "unavailable", str(error))

    critical = sum(item["status"] == "critical" for item in checks)
    degraded = sum(item["status"] in ("degraded", "unavailable") for item in checks)
    return {
        "schema": "aether.system-diagnostics.v1",
        "health": health,
        "summary": {
            "domains": len(checks), "critical": critical, "degraded": degraded,
            "healthy": sum(item["status"] == "healthy" for item in checks),
            "not_configured": sum(item["status"] == "not_configured" for item in checks),
            "not_observed": sum(item["status"] == "not_observed" for item in checks),
        },
        "checks": checks,
        "host": host_status,
        "resources": resources_status,
        "storage": storage_status,
        "stochastica": runtime_status,
        "vm": {"status": vm_status, "preflight": vm_preflight, "snapshots": snapshot_inventory},
        "kubevirt": kubevirt_status,
        "jetstream": bus_status,
        "ai": ai_status,
        "repair_policy": "Only missing worker threads and a stopped STOCHASTICA supervisor are eligible for authenticated recovery; VM lifecycle, guest disks, snapshots, host, kernel, storage and entropy changes remain operator-controlled.",
    }

def _health_snapshot(store, runtime, runner):
    checks = {"database": False, "stochastica_runtime": False, "job_workers": False}
    try:
        with store.db() as connection:
            checks["database"] = connection.execute("SELECT 1").fetchone()[0] == 1
    except Exception:
        pass
    try:
        state = runtime.status() if runtime is not None else {}
        period_s = float(runtime.period_s) if runtime is not None else 0.1
        checks["stochastica_runtime"] = bool(
            state.get("state") == "LIVE"
            and state.get("ticks", 0) > 0
            and state.get("last_tick_age_s", float("inf")) <= max(2.0, period_s * 10.0)
        )
    except Exception:
        pass
    try:
        threads = runner.threads if runner is not None else []
        checks["job_workers"] = bool(
            runner is not None
            and len(threads) == runner.workers
            and all(thread.is_alive() for thread in threads)
        )
    except Exception:
        pass
    return {
        "ok": all(checks.values()),
        "service": "aether-control",
        "version": "0.5.0",
        "checks": checks,
    }


def _systemd_notify(message):
    address = os.environ.get("NOTIFY_SOCKET")
    if not address:
        return False
    if address.startswith("@"):
        address = "\0" + address[1:]
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as client:
            client.connect(address)
            client.sendall(message.encode("utf-8"))
        return True
    except OSError as error:
        print("aether-systemd-notify:", error, flush=True)
        return False


def _start_keepalive_watchdog(store, runtime, runner):
    try:
        watchdog_usec = int(os.environ.get("WATCHDOG_USEC", "0"))
    except ValueError:
        watchdog_usec = 0
    systemd_mode = watchdog_usec > 0 and bool(os.environ.get("NOTIFY_SOCKET"))
    container_mode = not systemd_mode and os.environ.get("AETHER_WATCHDOG_EXIT_ON_FAILURE") == "1"
    if not systemd_mode and not container_mode:
        return None, None
    if systemd_mode:
        interval = max(1.0, min(watchdog_usec / 3_000_000.0, 10.0))
        failure_limit = 1
    else:
        try:
            interval = max(0.1, float(os.environ.get("AETHER_WATCHDOG_INTERVAL_S", "5")))
            failure_limit = max(1, int(os.environ.get("AETHER_WATCHDOG_FAILURE_LIMIT", "6")))
        except ValueError:
            interval, failure_limit = 5.0, 6
    stop_event = threading.Event()

    def heartbeat():
        failures = 0
        while not stop_event.wait(interval):
            health = _health_snapshot(store, runtime, runner)
            if health["ok"]:
                failures = 0
                if systemd_mode:
                    _systemd_notify("WATCHDOG=1")
                continue
            failures += 1
            print("aether-watchdog: critical health failure {0}/{1}: {2}".format(
                failures, failure_limit, health["checks"]), flush=True)
            if container_mode and failures >= failure_limit:
                print("aether-watchdog: terminating unhealthy process for restart-policy recovery", flush=True)
                os._exit(1)
                return
            # In systemd mode, withholding WATCHDOG=1 lets systemd restart the
            # service after WatchdogSec. Container mode exits after a bounded
            # consecutive-failure window so restart: unless-stopped can recover.

    thread = threading.Thread(target=heartbeat, name="aether-keepalive-watchdog", daemon=True)
    thread.start()
    return stop_event, thread

ACTIONS={
    "os_build":"os/build-os.sh",
    "vm_preflight":"scripts/run-vm.sh",
    "platform_verify":"scripts/verify-platform.sh",
    "gaming_preflight":"scripts/gaming-mode.sh",
    "meta_observe":"scripts/meta-agent.sh",
}
ACTION_JOBS={
    "os_build":"os_build_request",
    "vm_preflight":"vm_preflight",
    "platform_verify":"host_snapshot",
    "gaming_preflight":"gaming_preflight",
    "meta_observe":"meta_observe",
}

class Handler(BaseHTTPRequestHandler):
    store=None
    vm=None
    vmfleet=None
    ai=None
    bus=None
    runtime=None
    cognition=None
    runner=None
    kubevirt=None
    libvirt=None
    cloud_hypervisor=None
    hypervisors=None
    native=None

    def log_message(self,fmt,*args):
        print("aether-api:",fmt%args)

    def send_json(self,status,obj):
        body=json.dumps(obj,default=str).encode()
        self.send_response(status)
        self.send_header("Content-Type","application/json; charset=utf-8")
        self.send_header("Content-Length",str(len(body)))
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Cache-Control","no-store")
        self.end_headers()
        self.wfile.write(body)

    def _allowed_host(self):
        raw=self.headers.get("Host","")
        try: parsed=urlsplit("//"+raw)
        except ValueError: return False
        configured=os.environ.get("AETHER_ALLOWED_HOSTS","localhost,127.0.0.1,[::1]")
        allowed={item.strip().strip("[]").lower() for item in configured.split(",") if item.strip()}
        return bool(parsed.hostname and parsed.hostname.lower() in allowed)

    def _same_origin(self):
        origin=self.headers.get("Origin")
        if not origin: return True
        try:
            parsed=urlsplit(origin)
            request_host=urlsplit("//"+self.headers.get("Host",""))
            return parsed.scheme in {"http","https"} and parsed.hostname==request_host.hostname and parsed.port==request_host.port
        except ValueError: return False

    def _stochastica_local_only(self):
        return is_loopback(API_HOST) or os.environ.get("AETHER_LOOPBACK_PUBLISHED_CONTAINER") == "1"

    def _authorized_operator(self):
        expected=os.environ.get("AETHER_OPERATOR_TOKEN","")
        if not expected:
            self.store.audit("anonymous","operator_actions_disabled","POST",{
                "path":urlparse(self.path).path,
                "method":self.command,
                "reason":"AETHER_OPERATOR_TOKEN is not configured"})
            self.send_json(503,{"error":"operator actions are disabled; configure AETHER_OPERATOR_TOKEN"})
            return False
        scheme,separator,supplied=self.headers.get("Authorization","").partition(" ")
        if scheme.lower()!="bearer" or not separator or not hmac.compare_digest(supplied,expected):
            self.store.audit("anonymous","operator_auth_failed",self.command,{"path":urlparse(self.path).path})
            self.send_json(401,{"error":"valid operator bearer token required"})
            return False
        return True

    def _read_json(self):
        try: length=int(self.headers.get("Content-Length","0"))
        except ValueError: raise ValueError("invalid Content-Length")
        if length<1 or length>MAX_BODY_BYTES: raise ValueError("request size must be 1..{0} bytes".format(MAX_BODY_BYTES))
        data=json.loads(self.rfile.read(length))
        if not isinstance(data,dict): raise ValueError("JSON request body must be an object")
        return data

    def do_GET(self):
        if not self._allowed_host(): return self.send_json(400,{"error":"host header is not allowlisted"})
        path=urlparse(self.path).path
        if path=="/stochastica/cognition/status":
            if not self._stochastica_local_only():
                return self.send_json(403,{"error":"STOCHASTICA cognition is available only through the loopback control plane"})
            runtime_state=self.runtime.status()
            reservoir=(runtime_state.get("reservoir") or {}).get("state",[])
            self.cognition.predict_interval_ms(reservoir)
            try:
                language=self.ai.status() if self.ai is not None else {"available":False,"model_configured":False}
            except Exception as error:
                language={"available":False,"model_configured":bool(getattr(self.ai,"model","")),"error":str(error)}
            samples=self.runtime.learning_samples()
            model_status=self.cognition.status()
            pending=sum(1 for item in samples if item["sample_id"]>model_status["last_sample_id"])
            return self.send_json(200,{"model":model_status,"language_runtime":language,"runtime":runtime_state,"available_training_samples":len(samples),"new_training_samples":pending})
        if path=="/stochastica/runtime-status":
            loopback_published=os.environ.get("AETHER_LOOPBACK_PUBLISHED_CONTAINER")=="1"
            explicitly_public=os.environ.get("AETHER_STOCHASTICA_STATUS_PUBLIC")=="1"
            if not is_loopback(API_HOST) and not loopback_published and not explicitly_public:
                return self.send_json(403,{"error":"remote runtime telemetry is disabled; use loopback or explicitly enable AETHER_STOCHASTICA_STATUS_PUBLIC behind a private TLS boundary"})
            return self.send_json(200,self.runtime.status())
        local_health_probe = path == "/api/health" and _is_loopback_client(self.client_address)
        if not is_loopback(API_HOST) and ((path.startswith("/api/") and not local_health_probe) or path=="/metrics"):
            if not self._authorized_operator(): return

        if path=="/stochastica" or path.startswith("/stochastica/"):
            root=STOCHASTICA_DIR.resolve()
            relative=path[len("/stochastica"):].lstrip("/") or "index.html"
            target=(root/relative).resolve()
            if target!=root and root not in target.parents:
                return self.send_json(404,{"error":"not found"})
            if target.is_dir(): target=target/"index.html"
            if not target.is_file():
                return self.send_json(404,{"error":"not found"})
            body=target.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type",(mimetypes.guess_type(str(target))[0] or "application/octet-stream"))
            self.send_header("Content-Length",str(len(body)))
            self.send_header("X-Content-Type-Options","nosniff")
            self.send_header("Cache-Control","no-store")
            self.send_header("Content-Security-Policy","default-src 'self'; script-src 'self' 'unsafe-inline' blob:; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; media-src 'self' blob:; connect-src 'self'; worker-src 'self' blob:; frame-ancestors 'self'")
            self.send_header("Permissions-Policy","microphone=(self), camera=(self), accelerometer=(self), gyroscope=(self)")
            self.end_headers()
            self.wfile.write(body)
            return
        if path=="/":
            body=UI_FILE.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type","text/html; charset=utf-8")
            self.send_header("Content-Security-Policy","default-src 'self'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'")
            self.send_header("X-Content-Type-Options","nosniff")
            self.send_header("Content-Length",str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path=="/api/native/status":
            if self.native is None:
                return self.send_json(200,{"enabled":False,"reason":"set AETHER_NATIVE_ENABLED=1 to enable the guest-local native runtime"})
            return self.send_json(200,self.native.status())
        if path=="/api/diagnostics":
            return self.send_json(200,_diagnostic_snapshot(
                self.store,self.runtime,self.runner,self.vm,self.kubevirt,self.bus,self.ai))
        if path=="/api/health":
            health=_health_snapshot(self.store,self.runtime,self.runner)
            return self.send_json(200 if health["ok"] else 503,health)
        if path=="/api/libvirt":
            return self.send_json(200,self.libvirt.snapshot())
        if path=="/api/hypervisors":
            return self.send_json(200,self.hypervisors.snapshot())
        if path=="/api/realm-fabric":
            # Read-only planning only. Existing backend owners retain lifecycle authority.
            try:
                inventory = self.hypervisors.snapshot()
                host = snapshot()
                resources = resource_snapshot()
                vm_state = self.vm.status()
                disk_value = vm_state.get("disk") if isinstance(vm_state, dict) else None
                disk = Path(disk_value) if isinstance(disk_value, str) and disk_value else Path()
                guest_image_ready = bool(disk.is_file())
                fabric = AdaptiveRealmFabric()
                firecracker_kernel = os.environ.get("AETHER_FIRECRACKER_KERNEL", "")
                firecracker_rootfs = os.environ.get("AETHER_FIRECRACKER_ROOTFS", "")
                firecracker_guest_ready = bool(
                    firecracker_kernel and firecracker_rootfs
                    and Path(firecracker_kernel).is_file()
                    and Path(firecracker_rootfs).is_file()
                )
                observed = fabric.observe(
                    inventory=inventory, host=host, resources=resources,
                    guest_image_ready=guest_image_ready,
                    backend_artifacts={"firecracker_guest_ready": firecracker_guest_ready},
                )
                return self.send_json(200, {
                    "observation": observed,
                    "plans": {
                        isolation: fabric.plan(observed, isolation=isolation, allow_fallback=False)
                        for isolation in ("microvm", "container", "wasm", "capsule", "any")
                    },
                })
            except Exception as error:
                return self.send_json(503, {
                    "schema": "aether.realm.fabric.v1",
                    "status": "observation_unavailable",
                    "host_mutation": False,
                    "reason": str(error)[:240],
                })
        if path=="/api/cloud-hypervisor":
            return self.send_json(200,self.cloud_hypervisor.status())
        if path=="/api/cloud-hypervisor/preflight":
            return self.send_json(200,self.cloud_hypervisor.preflight())
        if path=="/api/kubevirt":
            try:
                return self.send_json(200,self.kubevirt.status())
            except KubeVirtError as error:
                return self.send_json(error.status or 503,{"configured":False,"available":False,"reason":str(error)})
        if path=="/api/host": return self.send_json(200,snapshot())
        if path=="/api/capabilities": return self.send_json(200,snapshot()["capabilities"])
        if path=="/api/resources": return self.send_json(200,resource_snapshot())
        if path=="/api/topology": return self.send_json(200,cpu_topology())
        if path=="/api/cpu/features":
            topology=cpu_topology()
            return self.send_json(200,cpu_features(allowed_cpu_ids=topology["allowed_cpu_ids"]))
        if path=="/api/architecture": return self.send_json(200,registry())
        if path=="/api/coverage": return self.send_json(200,coverage())
        if path=="/api/jobs": return self.send_json(200,{"jobs":self.store.list()})
        if path=="/api/audit": return self.send_json(200,{"events":self.store.list_audit()})
        if path=="/api/vms": return self.send_json(200,self.vmfleet.list_instances())
        if path=="/api/vms/default": return self.send_json(200,self.vm.status())
        fleet_inspect=re.fullmatch(r"/api/vms/([a-z][a-z0-9-]{0,30})/inspect",path)
        if fleet_inspect:
            return self.send_json(200,self.vmfleet.get(fleet_inspect.group(1)).inspect())
        fleet_console=re.fullmatch(r"/api/vms/([a-z][a-z0-9-]{0,30})/serial",path)
        if fleet_console:
            return self.send_json(200,self.vmfleet.get(fleet_console.group(1)).serial_tail())
        fleet_agent=re.fullmatch(r"/api/vms/([a-z][a-z0-9-]{0,30})/agent",path)
        if fleet_agent:
            if not self._authorized_operator(): return
            return self.send_json(200,self.vmfleet.get(fleet_agent.group(1)).guest_agent("guest-info"))
        fleet_match=re.fullmatch(r"/api/vms/([a-z][a-z0-9-]{0,30})",path)
        if fleet_match:
            manager=self.vmfleet.get(fleet_match.group(1))
            return self.send_json(200,manager.status())
        if path=="/api/vm": return self.send_json(200,self.vm.status())
        if path=="/api/vm/log": return self.send_json(200,self.vm.log_tail())
        if path=="/api/vm/serial": return self.send_json(200,self.vm.serial_tail())
        if path=="/api/vm/inspect": return self.send_json(200,self.vm.inspect())
        if path=="/api/vm/snapshots": return self.send_json(200,self.vm.list_snapshots())
        if path=="/api/bus/status":
            try: return self.send_json(200,self.bus.status())
            except BusError as error: return self.send_json(error.status,{"available":False,"error":str(error)})
        if path=="/api/bus/results":
            try: return self.send_json(200,self.bus.results())
            except BusError as error: return self.send_json(error.status,{"error":str(error)})
        if path=="/api/ai/status":
            try: return self.send_json(200,self.ai.status())
            except AIError as error: return self.send_json(error.status,{"available":False,"error":str(error)})
        if path=="/api/preflight": return self.send_json(200,self.vm.preflight())
        if path=="/api/meta/assessment":
            result=MetaEngine(self.vm,self.runtime).assess()
            self.store.audit("local_ui","meta_assessment","meta",{
                "finding_count":len(result["findings"]),"proposal_count":len(result["proposals"])})
            return self.send_json(200,result)
        if path=="/metrics":
            state=snapshot()
            caps=state.get("capabilities",{})
            lines=[
                "# HELP aether_cpu_threads Logical CPU threads visible to the process.",
                "# TYPE aether_cpu_threads gauge",
                "aether_cpu_threads {0}".format(state.get("cpu_count") or 0),
                "# HELP aether_kvm_available Whether KVM is accessible.",
                "# TYPE aether_kvm_available gauge",
                "aether_kvm_available {0}".format(int(bool(caps.get("kvm")))),
                "# HELP aether_vfio_available Whether VFIO is present.",
                "# TYPE aether_vfio_available gauge",
                "aether_vfio_available {0}".format(int(bool(caps.get("vfio")))),
            ]
            body=("\n".join(lines)+"\n").encode()
            self.send_response(200)
            self.send_header("Content-Type","text/plain; version=0.0.4; charset=utf-8")
            self.send_header("Content-Length",str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        return self.send_json(404,{"error":"not found"})

    def do_POST(self):
        if not self._allowed_host(): return self.send_json(400,{"error":"host header is not allowlisted"})
        path=urlparse(self.path).path
        # External hardware has no browser Origin; its separate HMAC gate authenticates it.
        if path!="/stochastica/energy-sample" and not self._same_origin():
            return self.send_json(403,{"error":"cross-origin operation rejected"})
        allowed=path in {"/api/jobs","/api/actions","/api/ai/generate","/api/bus/agent","/api/bus/cpu","/api/bus/gpu","/api/placement/plan","/api/kubevirt/start","/api/kubevirt/stop","/api/kubevirt/migrate","/api/diagnostics/repair","/api/cloud-hypervisor/start","/api/cloud-hypervisor/pause","/api/cloud-hypervisor/resume","/api/cloud-hypervisor/stop","/api/cloud-hypervisor/reconcile","/api/native/step","/api/native/reconcile","/api/native/genomes/register","/stochastica/energy-sample","/stochastica/features","/stochastica/cognition/train","/stochastica/cognition/chat"} or path.startswith("/api/vm/") or path.startswith("/api/vms/")
        if not allowed: return self.send_json(404,{"error":"not found"})
        if path=="/stochastica/features":
            if not self.headers.get("Origin"):
                return self.send_json(403,{"error":"browser feature ingestion requires a same-origin browser request"})
            try:
                data=self._read_json()
                result=self.runtime.ingest_features(data)
                return self.send_json(202,result)
            except (ValueError,json.JSONDecodeError) as error:
                return self.send_json(400,{"error":str(error)})
        if path=="/stochastica/energy-sample":
            try:
                data=self._read_json()
            except (ValueError,json.JSONDecodeError) as error:
                return self.send_json(400,{"error":str(error)})
            secret=os.environ.get("AETHER_HARVESTER_HMAC_KEY","")
            signature=self.headers.get("X-Harvester-Signature","")
            if not secret:
                return self.send_json(503,{"error":"external harvester ingestion is disabled; configure AETHER_HARVESTER_HMAC_KEY (32+ bytes)"})
            if not verify_harvester_signature(data,signature,secret):
                return self.send_json(401,{"error":"invalid external harvester signature"})
            try:
                record=self.runtime.ingest_energy_sample(data)
                self.store.audit("authenticated_harvester","energy_sample",str(data.get("source_id","unknown")),{"input_j":record["source_input_energy_j"],"load_j":record["load_output_energy_j"],"calibration_id":record["calibration_id"]})
                return self.send_json(202,{"accepted":True,"record":record})
            except ValueError as error:
                return self.send_json(400,{"error":str(error)})
        if path in {"/stochastica/cognition/train","/stochastica/cognition/chat"}:
            if not self._stochastica_local_only():
                return self.send_json(403,{"error":"STOCHASTICA cognition is available only through the loopback control plane"})
            try:
                data=self._read_json()
                if path=="/stochastica/cognition/train":
                    model=self.cognition.train(self.runtime.learning_samples())
                    self.store.audit("stochastica_cognition","train","temporal-readout",{"training_samples":model["training_samples"],"weights_sha256":model["weights_sha256"]})
                    return self.send_json(200,{"ok":True,"model":model})
                message=data.get("message")
                if not isinstance(message,str) or not message.strip() or len(message)>2000:
                    return self.send_json(400,{"error":"message must contain 1..4000 characters"})
                history=data.get("history",[])
                if not isinstance(history,list) or len(history)>8:
                    return self.send_json(400,{"error":"history must contain at most 8 messages"})
                history_lines=[]
                for item in history:
                    if not isinstance(item,dict) or item.get("role") not in {"user","assistant"} or not isinstance(item.get("content"),str) or not item["content"].strip() or len(item["content"])>500:
                        return self.send_json(400,{"error":"each history item must have role user/assistant and 1..500 characters"})
                    history_lines.append(item["role"].upper()+": "+item["content"])
                conversation="\n".join(history_lines)
                cpu_count=max(1,os.cpu_count() or 1)
                threads=data.get("cpu_threads",min(2,cpu_count))
                ctx=data.get("num_ctx",2048)
                temperature=data.get("temperature",0.2)
                top_p=data.get("top_p",0.9)
                reflect=data.get("reflect",True)
                if not isinstance(reflect,bool):
                    return self.send_json(400,{"error":"reflect must be a boolean"})
                if isinstance(threads,bool) or not isinstance(threads,int) or not 1<=threads<=min(64,cpu_count):
                    return self.send_json(400,{"error":"cpu_threads must be an integer within the available CPU count"})
                if isinstance(ctx,bool) or not isinstance(ctx,int) or not 512<=ctx<=8192:
                    return self.send_json(400,{"error":"num_ctx must be an integer from 512 to 8192"})
                if isinstance(temperature,bool) or not isinstance(temperature,(int,float)) or not math.isfinite(temperature) or not 0<=temperature<=1.5:
                    return self.send_json(400,{"error":"temperature must be a finite number from 0 to 1.5"})
                if isinstance(top_p,bool) or not isinstance(top_p,(int,float)) or not math.isfinite(top_p) or not 0.1<=top_p<=1:
                    return self.send_json(400,{"error":"top_p must be a finite number from 0.1 to 1"})
                runtime_state=self.runtime.status()
                reservoir=runtime_state.get("reservoir") or {}
                self.cognition.predict_interval_ms(reservoir.get("state",[]))
                model=self.cognition.status(cpu_count)
                context={"model":model["name"],"trained_samples":model["training_samples"],"readout_rmse":model["rmse"],"weight_sha256":model["weights_sha256"],"predicted_interval_ms":model["predicted_interval_ms"],"reservoir_steps":reservoir.get("steps",0),"browser_feature_events":reservoir.get("browser_feature_events",0),"temporal_method":(runtime_state.get("temporal_model") or {}).get("method"),"sensor_entropy_credit_bits":0}
                prompt=("You are STOCHASTICA COGNITION Ω, a local research assistant embedded in a measured reservoir-computing system. "
                    "Use runtime context as measured telemetry, not as proof of consciousness, general intelligence, physical entropy, or energy harvesting. "
                    "The native ESN readout predicts temporal dynamics; it is not itself a language model. Be explicit about uncertainty. "
                    "Do not claim sensor noise trains language weights or that random seeds create intelligence. No tools or host actions are available. "
                    "Apply a bounded evidence-first meta-cognitive cycle: identify observations, form a tentative explanation, challenge it against the telemetry and alternatives, then revise or abstain. Do not expose private chain-of-thought; provide only concise evidence and uncertainty.\n\n"
                    "STOCHASTICA CONTEXT: "+json.dumps(context,separators=(",",":"))+"\n\nRECENT CONVERSATION:\n"+conversation+"\n\nUSER: "+message)
                options={"num_thread":threads,"num_ctx":ctx,"temperature":float(temperature),"top_p":float(top_p)}
                generated=self.ai.generate(prompt,options=options)
                answer=generated.get("response","")
                token_count=generated.get("eval_count") or 0
                reflection_passes=1
                if reflect:
                    review_prompt=("You are the bounded meta-cognitive verification pass for STOCHASTICA COGNITION Ω. "
                        "Audit the draft for unsupported claims, contradictions, confusion between OS-CSPRNG seed material and fresh entropy, "
                        "mistaking reservoir prediction for language understanding, and overconfidence. Correct errors and produce the final answer only. "
                        "Do not expose private chain-of-thought.\n\nREQUEST CONTEXT:\n"+prompt[:3200]+"\n\nDRAFT TO REVIEW:\n"+answer[:3500])
                    reviewed=self.ai.generate(review_prompt,options=options)
                    answer=reviewed.get("response",answer)
                    token_count += reviewed.get("eval_count") or 0
                    reflection_passes=2
                return self.send_json(200,{"ok":True,"model":generated.get("model"),"response":answer,"eval_count":token_count,"reflection_passes":reflection_passes,"cognition":context,"cpu_parameters":options})
            except ValueError as error:
                return self.send_json(400,{"error":str(error)})
            except Exception as error:
                return self.send_json(int(getattr(error,"status",503)),{"error":str(error)})
        if not self._authorized_operator(): return
        try:
            data=self._read_json()
            if path in {"/api/native/step","/api/native/reconcile","/api/native/genomes/register"}:
                if self.native is None:
                    return self.send_json(503,{"error":"native runtime is disabled; set AETHER_NATIVE_ENABLED=1"})
                if path=="/api/native/genomes/register":
                    genome=Genome.from_dict(data.get("genome",data))
                    if genome.entry!="status-probe":
                        return self.send_json(400,{"error":"only the trusted built-in status-probe entrypoint is exposed through the operator API"})
                    self.native.capsules.register(genome)
                    self.native.fabric.declare(genome)
                    result={"registered":True,"name":genome.name,"digest":genome.digest(),"entry":genome.entry}
                    self.store.audit("authenticated_operator","native_genome_registered",genome.name,{"digest":genome.digest()})
                    return self.send_json(201,result)
                if path=="/api/native/step":
                    count=data.get("max_tasks",1)
                    if type(count) is not int or not 1 <= count <= 100:
                        return self.send_json(400,{"error":"max_tasks must be an integer from 1 to 100"})
                    ran=self.native.step(max_tasks=count)
                    result={"ok":True,"tasks_stepped":ran,"status":self.native.status()}
                else:
                    result=self.native.reconcile()
                self.store.audit("authenticated_operator","native_runtime_operation",path,{"result":result})
                return self.send_json(200,result)
            if path=="/api/placement/plan":
                result=plan_placement(data)
                self.store.audit("authenticated_operator","placement_plan_generated","cpu",{"feasible":result.get("feasible"),"selected_cpu_ids":result.get("selected_cpu_ids",[])})
                return self.send_json(200,result)
            if path=="/api/diagnostics/repair":
                target = data.get("target")
                if target == "job_workers":
                    result = self.runner.reconcile() if self.runner is not None else {"ok": False, "reason": "worker runner unavailable"}
                elif target == "stochastica_runtime":
                    if self.runtime is None:
                        result = {"ok": False, "reason": "STOCHASTICA runtime unavailable"}
                    else:
                        before = self.runtime.status()
                        if before.get("state") == "LIVE":
                            result = {"ok": True, "restarted": False, "reason": "runtime already live"}
                        else:
                            previous_ticks = int(before.get("ticks", 0))
                            self.runtime.start()
                            deadline = time.monotonic() + max(1.0, float(self.runtime.period_s) * 5.0)
                            after = self.runtime.status()
                            while not (
                                after.get("state") == "LIVE"
                                and int(after.get("ticks", 0)) > previous_ticks
                                and after.get("last_tick_age_s", float("inf")) <= max(2.0, float(self.runtime.period_s) * 10.0)
                            ) and time.monotonic() < deadline:
                                time.sleep(0.02)
                                after = self.runtime.status()
                            recovered = bool(
                                after.get("state") == "LIVE"
                                and int(after.get("ticks", 0)) > previous_ticks
                                and after.get("last_tick_age_s", float("inf")) <= max(2.0, float(self.runtime.period_s) * 10.0)
                            )
                            result = {"ok": recovered, "restarted": True,
                                      "state": after.get("state"), "ticks": after.get("ticks", 0),
                                      "new_tick_observed": int(after.get("ticks", 0)) > previous_ticks}
                else:
                    return self.send_json(400,{"error":"repair target must be job_workers or stochastica_runtime"})
                self.store.audit("authenticated_operator","diagnostic_repair",str(target),result)
                return self.send_json(200 if result.get("ok") else 503,{"accepted":result.get("ok",False),"repair":result})
            if path=="/api/cloud-hypervisor/start":
                memory_mib=data.get("memory_mib",2048)
                cpus=data.get("cpus",2)
                observed=self.cloud_hypervisor.status()
                allocation=dict(observed,id="cloud-hypervisor")
                result=self.vmfleet.start_external(
                    "cloud-hypervisor",self.cloud_hypervisor,memory_mib,cpus,[allocation])
                self.store.audit("authenticated_operator","cloud_hypervisor_start","cloud-hypervisor",{"result":result})
                return self.send_json(200,result)
            if path=="/api/cloud-hypervisor/pause":
                result=self.cloud_hypervisor.pause()
                self.store.audit("authenticated_operator","cloud_hypervisor_pause","cloud-hypervisor",{"result":result})
                return self.send_json(200,result)
            if path=="/api/cloud-hypervisor/resume":
                result=self.cloud_hypervisor.resume()
                self.store.audit("authenticated_operator","cloud_hypervisor_resume","cloud-hypervisor",{"result":result})
                return self.send_json(200,result)
            if path=="/api/cloud-hypervisor/stop":
                result=self.cloud_hypervisor.stop()
                self.store.audit("authenticated_operator","cloud_hypervisor_stop","cloud-hypervisor",{"result":result})
                return self.send_json(200,result)
            if path=="/api/cloud-hypervisor/reconcile":
                result=self.cloud_hypervisor.reconcile()
                self.store.audit("authenticated_operator","cloud_hypervisor_reconcile","cloud-hypervisor",{"result":result})
                return self.send_json(200,result)
            if path=="/api/kubevirt/start":
                result=self.kubevirt.start()
            elif path=="/api/kubevirt/stop":
                result=self.kubevirt.stop()
            elif path=="/api/kubevirt/migrate":
                result=self.kubevirt.migrate()
            else:
                result=None
            if path.startswith("/api/kubevirt/"):
                self.store.audit("authenticated_operator","kubevirt_action",path,{"result":result})
                return self.send_json(202,{"accepted":True,"action":path.rsplit("/",1)[-1],"result":result})
            if path=="/api/jobs":
                result=self.store.submit(str(data.get("kind","")))
                self.store.audit("authenticated_operator","job_requested",result["kind"],{"job_id":result["id"]})
                return self.send_json(202,result)
            if path=="/api/actions":
                action=str(data.get("action",""))
                if action not in ACTIONS: return self.send_json(400,{"error":"action is not allowlisted"})
                result=self.store.submit(ACTION_JOBS[action])
                execution="awaiting-explicit-host-operator" if result["status"]=="awaiting_operator" else "read-only-worker"
                self.store.audit("authenticated_operator","action_requested",action,{"job_id":result["id"],"execution":execution})
                result.update({"requested_action":action,"implementation":ACTIONS[action],"execution":execution})
                return self.send_json(202,result)
            if path=="/api/bus/agent": result=self.bus.publish_agent(data.get("tool"),data.get("args",{}))
            elif path=="/api/bus/cpu": result=self.bus.publish_cpu(data.get("kind"),data)
            elif path=="/api/bus/gpu": result=self.bus.publish_gpu(data.get("kind"),data)
            if path.startswith("/api/bus/"):
                self.store.audit("authenticated_operator","bus_task_published",path,{"result":result})
                return self.send_json(202,result)
            if path=="/api/ai/generate":
                result=self.ai.generate(data.get("prompt",""))
                self.store.audit("authenticated_operator","ai_generate","ollama",{"model":result.get("model"),"prompt_chars":len(data.get("prompt",""))})
                return self.send_json(200,result)
            if path=="/api/vms/reconcile":
                result=self.vmfleet.reconcile()
                self.store.audit("authenticated_operator","vm_fleet_reconcile","fleet",result)
                return self.send_json(200,result)
            if path=="/api/vms/create":
                result=self.vmfleet.create(data.get("id",""),data.get("size_gib",16))
            elif path.startswith("/api/vms/"):
                match=re.fullmatch(r"/api/vms/([a-z][a-z0-9-]{0,30})/(start|start-aetheros|stop|pause|resume|snapshot|restore)",path)
                if not match: return self.send_json(404,{"error":"not found"})
                manager=self.vmfleet.get(match.group(1))
                action=match.group(2)
                if action=="start": result=self.vmfleet.start(match.group(1),data.get("memory_mib",2048),data.get("cpus",2),data.get("accelerator","auto"))
                elif action=="start-aetheros": result=self.vmfleet.start_aetheros(match.group(1),data.get("memory_mib",2048),data.get("cpus",2),data.get("accelerator","auto"))
                elif action=="stop": result=manager.stop()
                elif action=="pause": result=manager.pause()
                elif action=="resume": result=manager.resume()
                elif action=="snapshot": result=manager.snapshot(data.get("name",""))
                else: result=manager.restore_snapshot(data.get("name",""),data.get("confirmation",""))
            elif path=="/api/vm/disk": result=self.vm.create_disk(data.get("size_gib",16))
            elif path=="/api/vm/start": result=self.vmfleet.start("default",data.get("memory_mib",2048),data.get("cpus",2),data.get("accelerator","auto"))
            elif path=="/api/vm/start-aetheros": result=self.vmfleet.start_aetheros("default",data.get("memory_mib",2048),data.get("cpus",2),data.get("accelerator","auto"))
            elif path=="/api/vm/stop": result=self.vm.stop()
            elif path=="/api/vm/pause": result=self.vm.pause()
            elif path=="/api/vm/resume": result=self.vm.resume()
            elif path=="/api/vm/snapshot": result=self.vm.snapshot(data.get("name",""))
            elif path=="/api/vm/restore": result=self.vm.restore_snapshot(data.get("name",""),data.get("confirmation",""))
            else: return self.send_json(404,{"error":"not found"})
            self.store.audit("authenticated_operator","vm_action" if path.startswith("/api/vm/") else "bus_task_published",path,{"result":result})
            status=201 if path in ("/api/vm/disk","/api/vm/snapshot","/api/vms/create") else 202 if path.startswith("/api/bus/") else 200
            return self.send_json(status,result)
        except JobQueueFull as error:
            return self.send_json(429,{"error":str(error)})
        except BusError as error:
            self.store.audit("authenticated_operator","bus_request_rejected",path,{"reason":str(error)})
            return self.send_json(error.status,{"error":str(error)})
        except AIError as error:
            self.store.audit("authenticated_operator","ai_request_rejected",path,{"reason":str(error)})
            return self.send_json(error.status,{"error":str(error)})
        except KubeVirtError as error:
            self.store.audit("authenticated_operator","kubevirt_request_rejected",path,{"reason":str(error)})
            return self.send_json(error.status or 503,{"error":str(error)})
        except CloudHypervisorError as error:
            self.store.audit("authenticated_operator","cloud_hypervisor_request_rejected",path,{"reason":str(error)})
            return self.send_json(409,{"error":str(error)})
        except (ValueError,json.JSONDecodeError,VMError) as error:
            self.store.audit("authenticated_operator","request_rejected",path,{"reason":str(error)})
            return self.send_json(400,{"error":str(error)})
        except Exception as error:
            self.store.audit("authenticated_operator","request_failed",path,{"error":"{0}: {1}".format(type(error).__name__,error)})
            return self.send_json(500,{"error":"{0}: {1}".format(type(error).__name__,error)})

def _startup_vm_reconcile(vmfleet):
    """Best-effort, fail-closed reconciliation before accepting API traffic."""
    try:
        report = vmfleet.reconcile()
        summary = report.get("summary", {})
        print("AETHER VM startup reconciliation: verified={0} fail_closed={1} unavailable={2}; autostart=disabled".format(
            summary.get("verified", 0), summary.get("fail_closed", 0), summary.get("unavailable", 0)),
            flush=True)
        return report
    except Exception as error:
        # Keep the control plane available for operator diagnosis. VM starts
        # still pass through fail-closed fleet state inspection.
        print("WARNING: AETHER VM startup reconciliation failed: {0}".format(error), flush=True)
        return {"error": str(error), "autostart": False, "signals_sent": False}


def main():
    token=os.environ.get("AETHER_OPERATOR_TOKEN","")
    require_bind(API_HOST,token)
    DATA_DIR.mkdir(parents=True,exist_ok=True)
    Handler.store=JobStore(DB_PATH)
    Handler.vm=VMManager()
    Handler.vmfleet=VMFleet(Handler.vm,max_instances=int(os.environ.get("AETHER_VM_MAX_INSTANCES","8")))
    _startup_vm_reconcile(Handler.vmfleet)
    Handler.ai=OllamaClient()
    Handler.bus=JetStreamBus()
    Handler.kubevirt=KubeVirtClient()
    Handler.libvirt=LibvirtProbe()
    Handler.cloud_hypervisor=CloudHypervisorManager(DATA_DIR/"cloud-hypervisor")
    try:
        cloud_reconcile=Handler.cloud_hypervisor.reconcile()
        if cloud_reconcile.get("action")=="retained_fail_closed":
            print("WARNING: Cloud Hypervisor startup reconciliation retained ambiguous state: {0}".format(cloud_reconcile),flush=True)
    except Exception as error:
        print("WARNING: Cloud Hypervisor startup reconciliation failed: {0}".format(error),flush=True)
    Handler.hypervisors=HypervisorInventory(Handler.vmfleet,Handler.libvirt,Handler.kubevirt,Handler.cloud_hypervisor)
    Handler.native = AetherNativeRuntime(audit=lambda event, fields:
        Handler.store.audit("aether_native", event, "native", fields)) if os.environ.get("AETHER_NATIVE_ENABLED") == "1" else None
    calibration_ids={value.strip() for value in os.environ.get("AETHER_HARVESTER_CALIBRATION_IDS","").split(",") if value.strip()}
    Handler.runtime=StochasticaRuntime(period_s=float(os.environ.get("STOCHASTICA_RUNTIME_PERIOD_S","0.1")),calibration_ids=calibration_ids)
    Handler.runtime.start()
    Handler.cognition=StochasticaCognition(DATA_DIR / "stochastica-cognition.json")
    runner=JobRunner(Handler.store,workers=int(os.environ.get("AETHER_WORKERS","1")))
    Handler.runner=runner
    runner.start()
    if os.environ.get("AETHER_ENABLED") == "1" and os.environ.get("AETHER_ECHO_SHADOW") == "1":
        from .mini.echo import EchoHTTPServer, EchoJournal
        journal_path = os.environ.get("AETHER_ECHO_JOURNAL", str(DATA_DIR / "aether-echo-shadow.jsonl"))
        echo_journal = EchoJournal(journal_path)
        server = EchoHTTPServer((API_HOST, API_PORT), Handler, journal=echo_journal)
        if Handler.native is not None:
            Handler.native.attach_echo_journal(echo_journal)
    else:
        server = ThreadingHTTPServer((API_HOST, API_PORT), Handler)
    _systemd_notify("READY=1\nSTATUS=AETHER control plane and worker loops started")
    watchdog_stop,watchdog_thread=_start_keepalive_watchdog(Handler.store,Handler.runtime,runner)
    container_loopback = os.environ.get("AETHER_LOOPBACK_PUBLISHED_CONTAINER") == "1"
    if not is_loopback(API_HOST) and not container_loopback:
        tls=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.minimum_version=ssl.TLSVersion.TLSv1_2
        tls.load_cert_chain(os.environ["AETHER_TLS_CERT"],os.environ["AETHER_TLS_KEY"])
        server.socket=tls.wrap_socket(server.socket,server_side=True)
    scheme="http" if is_loopback(API_HOST) or container_loopback else "https"
    print("AETHER control plane at {0}://{1}:{2}".format(scheme,API_HOST,API_PORT),flush=True)
    def _graceful_terminate(_signum, _frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, _graceful_terminate)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        _systemd_notify("STOPPING=1\nSTATUS=AETHER control plane stopping")
        if watchdog_stop is not None:
            watchdog_stop.set()
        if watchdog_thread is not None:
            watchdog_thread.join(timeout=2.0)
        server.server_close()
        runner.stop()
        Handler.runtime.stop()
if __name__=="__main__": main()
