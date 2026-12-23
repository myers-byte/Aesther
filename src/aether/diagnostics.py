"""Read-only health and diagnostic evidence for the control plane."""

import shutil
import subprocess
from pathlib import Path

from . import __version__
from .config import DB_PATH
from .host import snapshot
from .resources import snapshot as resource_snapshot

REPAIR_POLICY = (
    "Only missing worker threads and a stopped STOCHASTICA supervisor are eligible for authenticated recovery; "
    "VM lifecycle, guest disks, snapshots, host, kernel, storage and entropy changes remain operator-controlled."
)


def runtime_is_live(status, period_s, after_ticks=0):
    """True when the runtime has ticked recently and advanced past ``after_ticks``."""
    return bool(
        status.get("state") == "LIVE"
        and int(status.get("ticks", 0)) > after_ticks
        and status.get("last_tick_age_s", float("inf")) <= max(2.0, float(period_s) * 10.0)
    )


def health_snapshot(store, runtime, runner):
    """Evaluate the three checks that decide readiness."""
    checks = {"database": False, "stochastica_runtime": False, "job_workers": False}
    try:
        with store.db() as connection:
            checks["database"] = connection.execute("SELECT 1").fetchone()[0] == 1
    except Exception:
        pass
    try:
        checks["stochastica_runtime"] = runtime is not None and runtime_is_live(runtime.status(), runtime.period_s)
    except Exception:
        pass
    try:
        checks["job_workers"] = (
            runner is not None
            and len(runner.threads) == runner.workers
            and all(thread.is_alive() for thread in runner.threads)
        )
    except Exception:
        pass
    return {
        "ok": all(checks.values()),
        "service": "aether-control",
        "version": __version__,
        "checks": checks,
    }


def _probe_database(add, store):
    """Run SQLite's own integrity check."""
    try:
        with store.db() as connection:
            integrity = connection.execute("PRAGMA quick_check(1)").fetchone()[0]
        database_ok = integrity == "ok"
        add(
            "database",
            "healthy" if database_ok else "critical",
            "SQLite quick_check passed" if database_ok else "SQLite quick_check: " + str(integrity),
        )
    except Exception as error:
        add("database", "critical", "SQLite integrity probe failed: " + str(error))


def _probe_workers(add, runner):
    """Count live job worker threads."""
    worker_threads = runner.threads if runner is not None else []
    live_workers = [thread.name for thread in worker_threads if thread.is_alive()]
    worker_ok = runner is not None and len(live_workers) == runner.workers
    add(
        "job_workers",
        "healthy" if worker_ok else "degraded",
        f"{len(live_workers)}/{runner.workers if runner else 0} worker threads alive",
        None if worker_ok else "restart_missing_job_workers",
    )


def _probe_runtime(add, runtime):
    """Check the STOCHASTICA supervisor, its sensors and its zero-entropy-credit invariant."""
    runtime_status = {}
    try:
        runtime_status = runtime.status() if runtime is not None else {}
        runtime_ok = runtime is not None and runtime_is_live(runtime_status, runtime.period_s)
        add(
            "stochastica_runtime",
            "healthy" if runtime_ok else "degraded",
            "state={}; ticks={}; last_tick_age_s={}".format(
                runtime_status.get("state", "unavailable"),
                runtime_status.get("ticks", 0),
                runtime_status.get("last_tick_age_s", "unknown"),
            ),
            None if runtime_ok or runtime is None else "restart_stochastica_runtime",
        )
    except Exception as error:
        runtime_status = {"error": str(error)}
        add("stochastica_runtime", "unavailable", str(error))

    _probe_entropy_invariant(add, runtime_status)
    _probe_sensors(add, runtime_status)
    return runtime_status


def _probe_entropy_invariant(add, runtime_status):
    """Sensor data must never earn cryptographic entropy credit."""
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


def _probe_sensors(add, runtime_status):
    """Report thermal and harvester telemetry."""
    sensors = runtime_status.get("host_sensors") or {}
    thermal = sensors.get("thermal_c")
    thermal_values = thermal if isinstance(thermal, list) else ([thermal] if isinstance(thermal, (int, float)) else [])
    thermal_values = [float(value) for value in thermal_values if isinstance(value, (int, float))]
    add(
        "thermal_telemetry",
        "healthy" if thermal_values else "not_observed",
        "read-only thermal channels={}; maximum_c={}".format(
            len(thermal_values), round(max(thermal_values), 2) if thermal_values else "unknown"
        ),
    )

    harvester = runtime_status.get("energy_harvester") or {}
    harvester_state = harvester.get("status", "UNKNOWN")
    if harvester_state == "NOT_CONNECTED":
        harvester_health = "not_configured"
    elif harvester_state in ("AUTHENTICATED_UNVERIFIED", "CALIBRATION_ID_ALLOWLISTED") or harvester_state == "STALE":
        harvester_health = "degraded"
    else:
        harvester_health = "not_observed"
    add(
        "physical_harvester",
        harvester_health,
        f"state={harvester_state}; calibration allowlisting is not independent instrument validation",
    )


def _probe_host(add):
    """Report host telemetry."""
    try:
        host_status = snapshot()
        add(
            "host_telemetry",
            "healthy" if host_status.get("cpu_count") else "degraded",
            "machine={}; logical_cpus={}".format(
                host_status.get("machine", "unknown"), host_status.get("cpu_count", 0)
            ),
        )
    except Exception as error:
        host_status = {"error": str(error)}
        add("host_telemetry", "unavailable", str(error))
    return host_status


def _probe_resources(add):
    """Report cgroup observations."""
    try:
        resources_status = resource_snapshot()
        add(
            "cgroup_resources",
            "healthy" if resources_status.get("cgroup_version") == 2 else "degraded",
            "cgroup_version={}; enforcement={}".format(
                resources_status.get("cgroup_version", "unknown"), resources_status.get("enforcement", "unknown")
            ),
        )
    except Exception as error:
        resources_status = {"error": str(error)}
        add("cgroup_resources", "unavailable", str(error))
    return resources_status


def _probe_storage(add):
    """Report free space on the data volume."""
    try:
        storage_path = Path(DB_PATH).parent
        if not storage_path.exists():
            storage_path = Path.cwd()
        usage = shutil.disk_usage(storage_path)
        free_percent = (usage.free / usage.total * 100.0) if usage.total else 0.0
        storage_state = "healthy" if free_percent >= 5.0 and usage.free >= 512 * 1024 * 1024 else "degraded"
        add("storage_capacity", storage_state, f"free_bytes={usage.free}; free_percent={free_percent:.1f}")
        storage_status = {
            "path": str(storage_path),
            "total_bytes": usage.total,
            "used_bytes": usage.used,
            "free_bytes": usage.free,
            "free_percent": round(free_percent, 2),
        }
    except OSError as error:
        storage_status = {"error": str(error)}
        add("storage_capacity", "unavailable", str(error))
    return storage_status


def _probe_vm(add, vm):
    """Report QEMU readiness, lifecycle state, disk integrity and snapshots."""
    try:
        vm_status = vm.status()
        vm_preflight = vm.preflight()
        qemu_ok = bool(vm_preflight.get("qemu"))
        add(
            "qemu_runtime",
            "healthy" if qemu_ok else "unavailable",
            "QEMU executable detected" if qemu_ok else "QEMU system emulator is not installed",
        )
        kvm_ok = bool(vm_preflight.get("kvm_device"))
        add(
            "kvm_acceleration",
            "healthy" if kvm_ok else "degraded",
            "KVM device accessible" if kvm_ok else "KVM unavailable; TCG fallback may be used",
        )
    except Exception as error:
        vm_status, vm_preflight = {"error": str(error)}, {"error": str(error)}
        add("virtual_machine", "unavailable", str(error))

    vm_state = vm_status.get("status") if isinstance(vm_status, dict) else None
    vm_pid = vm_status.get("pid") if isinstance(vm_status, dict) else None
    vm_lifecycle_state = "healthy" if vm_state in ("running", "paused", "stopped") else "degraded"
    add(
        "vm_lifecycle",
        vm_lifecycle_state,
        "state={}; pid={}; accelerator={}; boot_mode={}".format(
            vm_state or "unknown",
            vm_pid or "none",
            vm_status.get("accelerator", "none") if isinstance(vm_status, dict) else "unknown",
            vm_status.get("boot_mode", "none") if isinstance(vm_status, dict) else "unknown",
        ),
    )

    _probe_vm_disk(add, vm_status, vm_preflight)
    snapshot_inventory = _probe_vm_snapshots(add, vm)
    return {"status": vm_status, "preflight": vm_preflight, "snapshots": snapshot_inventory}


def _probe_vm_disk(add, vm_status, vm_preflight):
    """Check the guest disk, but only while the guest is verified stopped."""
    vm_state = vm_status.get("status") if isinstance(vm_status, dict) else None
    disk_path = Path(vm_status.get("disk", vm_preflight.get("disk", ""))) if isinstance(vm_status, dict) else Path()
    qemu_img = vm_preflight.get("qemu_img") if isinstance(vm_preflight, dict) else None
    if not disk_path.is_file():
        add("vm_disk_integrity", "not_configured", "configured guest disk does not exist")
    elif vm_state in ("running", "paused"):
        add(
            "vm_disk_integrity",
            "not_observed",
            "deferred: qemu-img integrity checks are unsafe against an active guest disk",
        )
    elif vm_state != "stopped":
        add(
            "vm_disk_integrity",
            "unavailable",
            "guest lifecycle state is not verified stopped; disk check was not attempted",
        )
    elif not qemu_img:
        add("vm_disk_integrity", "unavailable", "qemu-img is not installed; disk integrity was not checked")
    else:
        try:
            disk_check = subprocess.run(
                [qemu_img, "check", str(disk_path)], check=False, capture_output=True, text=True, timeout=30
            )
            add(
                "vm_disk_integrity",
                "healthy" if disk_check.returncode == 0 else "critical",
                "qemu-img check exit={}; {}".format(
                    disk_check.returncode, (disk_check.stdout or disk_check.stderr or "no detail").strip()[:240]
                ),
            )
        except (OSError, subprocess.SubprocessError) as error:
            add("vm_disk_integrity", "unavailable", "disk integrity check failed to execute: " + str(error))


def _probe_vm_snapshots(add, vm):
    """Report verified and unverified snapshots."""
    try:
        snapshot_inventory = vm.list_snapshots()
        snapshots = snapshot_inventory.get("snapshots", [])
        invalid_snapshots = [item for item in snapshots if not item.get("verified")]
        snapshot_state = "degraded" if invalid_snapshots else "healthy"
        add(
            "vm_snapshot_integrity",
            snapshot_state,
            f"verified={len(snapshots) - len(invalid_snapshots)}; invalid_or_unverified={len(invalid_snapshots)}",
        )
    except Exception as error:
        snapshot_inventory = {"snapshots": [], "error": str(error)}
        add("vm_snapshot_integrity", "unavailable", str(error))
    return snapshot_inventory


def _probe_kubevirt(add, kubevirt):
    """Report the optional KubeVirt adapter."""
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
    return kubevirt_status


def _probe_bus(add, bus):
    """Report the optional JetStream bus."""
    try:
        bus_status = bus.status() if bus is not None else {"available": False, "configured": False}
        if not bus_status.get("available"):
            bus_state = "not_configured" if bus is None else "unavailable"
        else:
            streams = bus_status.get("streams") or {}
            bus_state = "healthy" if streams and all(item.get("exists") for item in streams.values()) else "degraded"
        add(
            "jetstream_bus",
            bus_state,
            "available={}; streams={}".format(bus_status.get("available", False), len(bus_status.get("streams") or {})),
        )
    except Exception as error:
        bus_status = {"available": False, "error": str(error)}
        add("jetstream_bus", "unavailable", str(error))
    return bus_status


def _probe_ai(add, ai):
    """Report the optional local language model."""
    try:
        ai_status = ai.status() if ai is not None else {"available": False, "configured": False}
        ai_state = "healthy" if ai_status.get("available") else ("not_configured" if ai is None else "degraded")
        add(
            "local_ai_runtime",
            ai_state,
            "available={}; model_available={}".format(
                ai_status.get("available", False), ai_status.get("model_available", False)
            ),
        )
    except Exception as error:
        ai_status = {"available": False, "error": str(error)}
        add("local_ai_runtime", "unavailable", str(error))
    return ai_status


def diagnostic_snapshot(store, runtime, runner, vm, kubevirt, bus=None, ai=None):
    """Aggregate live, read-only evidence across the control plane and compute stack."""
    checks = []

    def add(name, status, detail, repair=None):
        checks.append({"name": name, "status": status, "detail": detail, "repair": repair})

    _probe_database(add, store)
    _probe_workers(add, runner)
    evidence = {
        "stochastica": _probe_runtime(add, runtime),
        "host": _probe_host(add),
        "resources": _probe_resources(add),
        "storage": _probe_storage(add),
        "vm": _probe_vm(add, vm),
        "kubevirt": _probe_kubevirt(add, kubevirt),
        "jetstream": _probe_bus(add, bus),
        "ai": _probe_ai(add, ai),
    }

    def count(*statuses):
        return sum(item["status"] in statuses for item in checks)

    return {
        "schema": "aether.system-diagnostics.v1",
        "health": health_snapshot(store, runtime, runner),
        "summary": {
            "domains": len(checks),
            "critical": count("critical"),
            "degraded": count("degraded", "unavailable"),
            "healthy": count("healthy"),
            "not_configured": count("not_configured"),
            "not_observed": count("not_observed"),
        },
        "checks": checks,
        **evidence,
        "repair_policy": REPAIR_POLICY,
    }
