"""Control-plane HTTP routes.

Every route is a plain function returning ``(status, payload)``. The handler in
``api.py`` owns transport, host/origin checks, authentication and error mapping.
"""

import inspect
import os
import re
import time
from pathlib import Path

from . import guest_ops, images
from .aether_capsule import Genome
from .architecture import registry
from .coverage import coverage
from .cpu_features import snapshot as cpu_features
from .diagnostics import diagnostic_snapshot, health_snapshot, runtime_is_live
from .guest_features import CATALOGUE
from .host import snapshot
from .hostctl import HostDevices, mig_status
from .job_kinds import KINDS
from .jobs import JobNotFound
from .machine import parse
from .meta import MetaEngine
from .placement import plan_placement
from .realm_fabric import AdaptiveRealmFabric
from .resources import snapshot as resource_snapshot
from .topology import snapshot as cpu_topology

OPERATOR = "authenticated_operator"
VM_ID = r"([a-z][a-z0-9-]{0,30})"

# action name -> (host script the operator would run, bounded job kind that is queued)
ACTIONS = {
    "os_build": ("os/build-os.sh", "os_build_request"),
    "vm_preflight": ("scripts/run-vm.sh", "vm_preflight"),
    "platform_verify": ("scripts/verify-platform.sh", "host_snapshot"),
    "gaming_preflight": ("scripts/gaming-mode.sh", "gaming_preflight"),
    "meta_observe": ("scripts/meta-agent.sh", "meta_observe"),
}


# --- reads -----------------------------------------------------------------


def native_status(h):
    if h.native is None:
        return 200, {"enabled": False, "reason": "set AETHER_NATIVE_ENABLED=1 to enable the guest-local native runtime"}
    return 200, h.native.status()


def diagnostics(h):
    return 200, diagnostic_snapshot(h.store, h.runtime, h.runner, h.vm, h.kubevirt, h.bus, h.ai)


def health(h):
    result = health_snapshot(h.store, h.runtime, h.runner)
    return (200 if result["ok"] else 503), result


def _is_file(value):
    return bool(value) and Path(value).is_file()


def realm_fabric(h):
    """Read-only planning. Existing backend owners retain lifecycle authority."""
    try:
        fabric = AdaptiveRealmFabric()
        observed = fabric.observe(
            inventory=h.hypervisors.snapshot(),
            host=snapshot(),
            resources=resource_snapshot(),
            guest_image_ready=_is_file(h.vm.status().get("disk")),
            backend_artifacts={
                "firecracker_guest_ready": _is_file(os.environ.get("AETHER_FIRECRACKER_KERNEL"))
                and _is_file(os.environ.get("AETHER_FIRECRACKER_ROOTFS"))
            },
        )
        plans = {
            isolation: fabric.plan(observed, isolation=isolation, allow_fallback=False)
            for isolation in ("microvm", "container", "wasm", "capsule", "any")
        }
        return 200, {"observation": observed, "plans": plans}
    except Exception as error:
        return 503, {
            "schema": "aether.realm.fabric.v1",
            "status": "observation_unavailable",
            "host_mutation": False,
            "reason": str(error)[:240],
        }


def isa_features(h):
    return 200, cpu_features(allowed_cpu_ids=cpu_topology()["allowed_cpu_ids"])


def meta_assessment(h):
    result = MetaEngine(h.vm, h.runtime).assess()
    h.store.audit(
        "local_ui",
        "meta_assessment",
        "meta",
        {"finding_count": len(result["findings"]), "proposal_count": len(result["proposals"])},
    )
    return 200, result


def metrics_text(store):
    state = snapshot()
    capabilities = state.get("capabilities", {})
    gauges = (
        ("aether_cpu_threads", "Logical CPU threads visible to the process.", state.get("cpu_count") or 0),
        ("aether_kvm_available", "Whether KVM is accessible.", int(bool(capabilities.get("kvm")))),
        ("aether_vfio_available", "Whether VFIO is present.", int(bool(capabilities.get("vfio")))),
    )
    queue = store.stats()
    lines = []
    for name, description, value in gauges:
        lines += [f"# HELP {name} {description}", f"# TYPE {name} gauge", f"{name} {value}"]
    lines += ["# HELP aether_jobs Stored jobs by state.", "# TYPE aether_jobs gauge"]
    for status in ("blocked", "awaiting_operator", "queued", "running", "completed", "failed", "cancelled"):
        lines.append(f'aether_jobs{{status="{status}"}} {queue["counts"].get(status, 0)}')
    lines += [
        "# HELP aether_job_oldest_ready_seconds How long the oldest ready job has waited.",
        "# TYPE aether_job_oldest_ready_seconds gauge",
        f"aether_job_oldest_ready_seconds {queue['oldest_ready_seconds']}",
    ]
    return "\n".join(lines) + "\n"


GET_ROUTES = {
    "/api/ai/engine": lambda h: (200, h.engine.status()),
    "/api/ai/status": lambda h: (200, h.ai.status()),
    "/api/architecture": lambda h: (200, registry()),
    "/api/audit": lambda h: (200, {"events": h.store.list_audit()}),
    "/api/bus/results": lambda h: (200, h.bus.results()),
    "/api/bus/status": lambda h: (200, h.bus.status()),
    "/api/capabilities": lambda h: (200, snapshot()["capabilities"]),
    "/api/cloud-hypervisor": lambda h: (200, h.cloud_hypervisor.status()),
    "/api/cloud-hypervisor/preflight": lambda h: (200, h.cloud_hypervisor.preflight()),
    "/api/coverage": lambda h: (200, coverage()),
    "/api/cpu/features": isa_features,
    "/api/diagnostics": diagnostics,
    "/api/firecracker": lambda h: (200, h.firecracker.status()),
    "/api/health": health,
    "/api/host": lambda h: (200, snapshot()),
    "/api/host/devices": lambda h: (200, {"devices": HostDevices().list(), "mig": mig_status()}),
    "/api/hypervisors": lambda h: (200, h.hypervisors.snapshot()),
    "/api/jobs": lambda h: (200, {"jobs": h.store.list(), **h.store.stats()}),
    "/api/jobs/kinds": lambda h: (200, {"kinds": job_catalogue()}),
    "/api/kubevirt": lambda h: (200, h.kubevirt.status()),
    "/api/images": lambda h: (200, {"images": h.machines.images.list(), "systems": images.catalogue()}),
    "/api/ledger": lambda h: (200, h.store.ledger.signed_head()),
    "/api/lineage": lambda h: (200, h.store.ledger.lineage()),
    "/api/libvirt": lambda h: (200, h.libvirt.snapshot()),
    "/api/meta/assessment": meta_assessment,
    "/api/native/status": native_status,
    "/api/preflight": lambda h: (200, h.vm.preflight()),
    "/api/nodes": lambda h: (200, h.federation.overview()),
    "/api/realm-fabric": realm_fabric,
    "/api/resources": lambda h: (200, resource_snapshot()),
    "/api/guardian": lambda h: (200, h.guardian.overview()),
    "/api/timelines": lambda h: (200, h.timelines.overview()),
    "/api/topology": lambda h: (200, cpu_topology()),
    "/api/usage": lambda h: (200, h.warden.overview()),
    "/api/vm": lambda h: (200, h.vm.status()),
    "/api/vm/inspect": lambda h: (200, h.vm.inspect()),
    "/api/vm/log": lambda h: (200, h.vm.log_tail()),
    "/api/vm/serial": lambda h: (200, h.vm.serial_tail()),
    "/api/vm/snapshots": lambda h: (200, h.vm.list_snapshots()),
    "/api/vms": lambda h: (200, h.vmfleet.list_instances()),
    "/api/vms/default": lambda h: (200, h.vm.status()),
    "/api/workers": lambda h: (200, {"workers": h.store.list_workers()}),
}


def job_catalogue():
    return {
        name: {
            "level": kind.level,
            "summary": kind.summary,
            "runnable": kind.runnable,
            "fields": {field: {"type": t.__name__, "required": need} for field, (t, need) in kind.fields.items()},
        }
        for name, kind in KINDS.items()
    }


def match_job(path):
    match = re.fullmatch(r"/api/jobs/([0-9a-f]{32})", path)
    return match.group(1) if match else None


def _own_job(h, job_id, actor):
    """Return a job the caller may see. To an agent, other jobs do not exist."""
    job = h.store.get(job_id)
    if actor == "agent" and job["actor"] != "agent":
        raise JobNotFound("job does not exist")
    return job


def read_job(h, job_id, actor):
    return 200, _own_job(h, job_id, actor)


FLEET_READS = {
    None: lambda manager: manager.status(),
    "inspect": lambda manager: manager.inspect(),
    "features": lambda manager: feature_choices(manager),
    "serial": lambda manager: manager.serial_tail(),
    "agent": lambda manager: manager.guest_agent("guest-info"),
}


def guest_history(h, vm_id):
    """The guest's flight recorder: what was done to it and what it did, oldest first."""
    return 200, {"id": vm_id, "entries": h.store.ledger.entries(guest=vm_id)}


def feature_choices(manager):
    chosen = manager.features().load()
    return {
        "features": {
            name: {"value": chosen[name], "choices": allowed, "summary": summary}
            for name, (_, allowed, summary) in CATALOGUE.items()
        }
    }


def match_fleet_read(path):
    """Return ``(vm_id, view)`` for a named-guest read, or ``None``."""
    match = re.fullmatch(rf"/api/vms/{VM_ID}(?:/(inspect|serial|agent|features))?", path)
    return match.groups() if match else None


# --- operator actions ------------------------------------------------------


def register_genome(h, data):
    genome = Genome.from_dict(data.get("genome", data))
    if genome.entry != "status-probe":
        return 400, {"error": "only the trusted built-in status-probe entrypoint is exposed through the operator API"}
    h.native.capsules.register(genome)
    h.native.fabric.declare(genome)
    h.store.audit(OPERATOR, "native_genome_registered", genome.name, {"digest": genome.digest()})
    return 201, {"registered": True, "name": genome.name, "digest": genome.digest(), "entry": genome.entry}


def step_native(h, data):
    count = data.get("max_tasks", 1)
    if type(count) is not int or not 1 <= count <= 100:
        return 400, {"error": "max_tasks must be an integer from 1 to 100"}
    ran = h.native.step(max_tasks=count)
    result = {"ok": True, "tasks_stepped": ran, "status": h.native.status()}
    h.store.audit(OPERATOR, "native_runtime_operation", "/api/native/step", {"result": result})
    return 200, result


def reconcile_native(h, data):
    result = h.native.reconcile()
    h.store.audit(OPERATOR, "native_runtime_operation", "/api/native/reconcile", {"result": result})
    return 200, result


def _requires_native(route):
    def guarded(h, data):
        if h.native is None:
            return 503, {"error": "native runtime is disabled; set AETHER_NATIVE_ENABLED=1"}
        return route(h, data)

    return guarded


def plan_cpu_placement(h, data):
    result = plan_placement(data)
    h.store.audit(
        OPERATOR,
        "placement_plan_generated",
        "cpu",
        {"feasible": result.get("feasible"), "selected_cpu_ids": result.get("selected_cpu_ids", [])},
    )
    return 200, result


def _restart_runtime(runtime):
    if runtime is None:
        return {"ok": False, "reason": "STOCHASTICA runtime unavailable"}
    before = runtime.status()
    if before.get("state") == "LIVE":
        return {"ok": True, "restarted": False, "reason": "runtime already live"}
    previous_ticks = int(before.get("ticks", 0))
    runtime.start()
    deadline = time.monotonic() + max(1.0, float(runtime.period_s) * 5.0)
    after = runtime.status()
    while not runtime_is_live(after, runtime.period_s, previous_ticks) and time.monotonic() < deadline:
        time.sleep(0.02)
        after = runtime.status()
    return {
        "ok": runtime_is_live(after, runtime.period_s, previous_ticks),
        "restarted": True,
        "state": after.get("state"),
        "ticks": after.get("ticks", 0),
        "new_tick_observed": int(after.get("ticks", 0)) > previous_ticks,
    }


def repair(h, data):
    target = data.get("target")
    if target == "job_workers":
        result = h.runner.reconcile() if h.runner is not None else {"ok": False, "reason": "worker runner unavailable"}
    elif target == "stochastica_runtime":
        result = _restart_runtime(h.runtime)
    else:
        return 400, {"error": "repair target must be job_workers or stochastica_runtime"}
    h.store.audit(OPERATOR, "diagnostic_repair", str(target), result)
    return (200 if result.get("ok") else 503), {"accepted": result.get("ok", False), "repair": result}


def start_cloud_hypervisor(h, data):
    allocation = dict(h.cloud_hypervisor.status(), id="cloud-hypervisor")
    result = h.vmfleet.start_external(
        "cloud-hypervisor", h.cloud_hypervisor, data.get("memory_mib", 2048), data.get("cpus", 2), [allocation]
    )
    h.store.audit(OPERATOR, "cloud_hypervisor_start", "cloud-hypervisor", {"result": result})
    return 200, result


def _cloud_hypervisor(operation):
    def route(h, data):
        result = getattr(h.cloud_hypervisor, operation)()
        h.store.audit(OPERATOR, f"cloud_hypervisor_{operation}", "cloud-hypervisor", {"result": result})
        return 200, result

    return route


def _kubevirt(operation):
    def route(h, data):
        result = getattr(h.kubevirt, operation)()
        h.store.audit(OPERATOR, "kubevirt_action", f"/api/kubevirt/{operation}", {"result": result})
        return 202, {"accepted": True, "action": operation, "result": result}

    return route


JOB_OPTIONS = ("priority", "delay_s", "deadline_s", "max_attempts", "after", "idempotency_key")


def submit_job(h, data):
    unknown = sorted(set(data) - {"kind", "payload", *JOB_OPTIONS})
    if unknown:
        raise ValueError("unknown job options: " + ", ".join(unknown))
    options = {name: data[name] for name in JOB_OPTIONS if name in data}
    if h.actor == "agent":
        for dependency in options.get("after") or ():
            _own_job(h, dependency, h.actor)
    result = h.store.submit(str(data.get("kind", "")), data.get("payload"), **options, actor=h.actor)
    h.store.audit(h.actor, "job_requested", result["kind"], {"job_id": result["id"]})
    return (200 if result.get("duplicate") else 202), result


def submit_workflow(h, data):
    return 202, h.store.submit_workflow(data.get("jobs"), actor=h.actor)


def _job_action(operation):
    def route(h, data):
        job_id = str(data.get("id", ""))
        if operation == "cancel":
            _own_job(h, job_id, h.actor)
            result = h.store.cancel(job_id, actor=h.actor)
        else:
            result = getattr(h.store, operation)(job_id)
        h.store.audit(h.actor, f"job_{operation}", job_id, result)
        return 200, result

    return route


def request_action(h, data):
    action = str(data.get("action", ""))
    if action not in ACTIONS:
        return 400, {"error": "action is not allowlisted"}
    implementation, job_kind = ACTIONS[action]
    result = h.store.submit(job_kind)
    execution = "awaiting-explicit-host-operator" if result["status"] == "awaiting_operator" else "read-only-worker"
    h.store.audit(OPERATOR, "action_requested", action, {"job_id": result["id"], "execution": execution})
    return 202, {**result, "requested_action": action, "implementation": implementation, "execution": execution}


def _publish(lane):
    def route(h, data):
        if lane == "agent":
            result = h.bus.publish_agent(data.get("tool"), data.get("args", {}))
        else:
            result = getattr(h.bus, f"publish_{lane}")(data.get("kind"), data)
        h.store.audit(OPERATOR, "bus_task_published", f"/api/bus/{lane}", {"result": result})
        return 202, result

    return route


def generate_text(h, data):
    prompt = data.get("prompt", "")
    result = h.ai.generate(prompt)
    h.store.audit(OPERATOR, "ai_generate", "ollama", {"model": result.get("model"), "prompt_chars": len(prompt)})
    return 200, result


def reconcile_fleet(h, data):
    result = h.vmfleet.reconcile()
    h.store.audit(OPERATOR, "vm_fleet_reconcile", "fleet", result)
    return 200, result


def create_guest(h, data):
    if data.get("image"):
        return 201, h.machines.create(data.get("id", ""), data["image"], data.get("size_gib", 16))
    result = h.vmfleet.create(data.get("id", ""), data.get("size_gib", 16))
    h.store.audit(OPERATOR, "vm_action", "/api/vms/create", {"result": result})
    return 201, result


def _start_options(data):
    return data.get("memory_mib", 2048), data.get("cpus", 2), data.get("accelerator", "auto")


def erase_guest(h, vm_id, vm, data):
    result = h.timelines.erase(vm_id, data.get("confirmation", ""))
    h.networks.leave(vm_id)
    if vm_id in h.guardian.overview().get("guests", {}):
        h.guardian.release(vm_id)
    return result


VM_ACTIONS = {
    "erase": erase_guest,
    "start": lambda h, vm_id, vm, data: h.vmfleet.start(vm_id, *_start_options(data)),
    "start-aetheros": lambda h, vm_id, vm, data: h.vmfleet.start_aetheros(vm_id, *_start_options(data)),
    "stop": lambda h, vm_id, vm, data: vm.stop(),
    "pause": lambda h, vm_id, vm, data: vm.pause(),
    "resume": lambda h, vm_id, vm, data: vm.resume(),
    "snapshot": lambda h, vm_id, vm, data: vm.snapshot(data.get("name", "")),
    "restore": lambda h, vm_id, vm, data: vm.restore_snapshot(data.get("name", ""), data.get("confirmation", "")),
    "guard": lambda h, vm_id, vm, data: h.guardian.guard(vm_id, data),
    "unguard": lambda h, vm_id, vm, data: h.guardian.release(vm_id),
    "checkpoint": lambda h, vm_id, vm, data: h.timelines.checkpoint(vm_id, data.get("name", "")),
    "rewind": lambda h, vm_id, vm, data: h.timelines.rewind(
        vm_id, data.get("checkpoint", ""), data.get("confirmation", "")
    ),
    "promote": lambda h, vm_id, vm, data: h.timelines.promote(vm_id, data.get("confirmation", "")),
    "features": lambda h, vm_id, vm, data: vm.set_features(data),
    "policy": lambda h, vm_id, vm, data: h.warden.set_policy(vm_id, data.get("policy"), data.get("confirmation", "")),
    "discard": lambda h, vm_id, vm, data: h.timelines.discard(vm_id, data.get("confirmation", "")),
    "trial": lambda h, vm_id, vm, data: h.timelines.start_trial(
        vm_id, data.get("candidates"), data.get("check"), data.get("timeout_s", 120)
    ),
}
for _operation in guest_ops.OPERATIONS:
    VM_ACTIONS[_operation] = lambda h, vm_id, vm, data, operation=_operation: guest_ops.run(vm, operation, data)
ACTION_STATUS = {"disk": 201, "snapshot": 201, "checkpoint": 201, "trial": 202}


def match_vm_action(path):
    """Return ``(vm_id, action)`` for a guest lifecycle request, or ``None``."""
    match = re.fullmatch(rf"/api/(?:vm|vms/{VM_ID})/([a-z-]+)", path)
    if not match:
        return None
    vm_id, action = match.groups()
    if action in VM_ACTIONS or (vm_id is None and action == "disk"):
        return vm_id or "default", action
    return None


def run_vm_action(h, path, vm_id, action, data):
    vm = h.vm if vm_id == "default" else h.vmfleet.get(vm_id)
    h.warden.allow(vm_id, action)
    result = vm.create_disk(data.get("size_gib", 16)) if action == "disk" else VM_ACTIONS[action](h, vm_id, vm, data)
    if action not in ("screen", "input"):  # frames and keystrokes are private, and too many to log
        h.store.audit(OPERATOR, "vm_action", path, {"result": result})
    return ACTION_STATUS.get(action, 200), result


def fork_checkpoint(h, data):
    origin = h.timelines.find(data.get("checkpoint", ""))
    if origin:
        h.warden.allow(origin["source"], "fork")
    result = h.timelines.fork(data.get("checkpoint", ""), data.get("id", ""))
    h.store.audit(OPERATOR, "vm_action", "/api/timelines/fork", {"result": result})
    return 201, result


def delete_checkpoint(h, data):
    result = h.timelines.delete_checkpoint(data.get("checkpoint", ""), data.get("confirmation", ""))
    h.store.audit(OPERATOR, "vm_action", "/api/timelines/delete", {"result": result})
    return 200, result


def verify_ledger(h, data):
    return 200, {"valid": True, "head": h.store.ledger.verify(data.get("head"))}


def _machine(data):
    given = data.get("machine")
    return parse(given) if isinstance(given, str) else given


def draft_machine(h, data):
    return 200, h.machines.draft(h.engine.chat, data.get("request"))


def _invoke(function, names, data):
    """Call a manager with the fields it accepts, and name any that are missing."""
    given = {name: data[name] for name in names if name in data}
    try:
        inspect.signature(function).bind(**given)
    except TypeError as error:
        raise ValueError(str(error).replace("argument", "field")) from None
    return function(**given)


def _firecracker(operation, *names):
    def route(h, data):
        result = _invoke(getattr(h.firecracker, operation), names, data)
        h.store.audit(OPERATOR, "firecracker_" + operation, "firecracker", {"result": result})
        return 200, result

    return route


def _engine(operation, *names):
    def route(h, data):
        result = _invoke(getattr(h.engine, operation), names, data)
        if operation != "chat":  # conversations stay out of the audit trail
            h.store.audit(OPERATOR, "ai_" + operation, "engine", {"result": result})
        return 200, result

    return route


def _node(operation, *names):
    def route(h, data):
        result = _invoke(getattr(h.federation, operation), names, data)
        h.store.audit(OPERATOR, f"node_{operation}", str(data.get("name")), result)
        return 200, result

    return route


POST_ROUTES = {
    "/api/actions": request_action,
    "/api/ai/benchmark": _engine("benchmark", "model"),
    "/api/ai/chat": _engine("chat", "messages", "max_tokens"),
    "/api/ai/generate": generate_text,
    "/api/ai/start": _engine("start", "model", "backend", "context"),
    "/api/ai/stop": _engine("stop"),
    "/api/bus/agent": _publish("agent"),
    "/api/bus/cpu": _publish("cpu"),
    "/api/bus/gpu": _publish("gpu"),  # deprecated alias; forwards to the CPU lane
    "/api/cloud-hypervisor/pause": _cloud_hypervisor("pause"),
    "/api/cloud-hypervisor/reconcile": _cloud_hypervisor("reconcile"),
    "/api/cloud-hypervisor/resume": _cloud_hypervisor("resume"),
    "/api/cloud-hypervisor/start": start_cloud_hypervisor,
    "/api/cloud-hypervisor/stop": _cloud_hypervisor("stop"),
    "/api/diagnostics/repair": repair,
    "/api/firecracker/pause": _firecracker("pause"),
    "/api/firecracker/restore": _firecracker("restore", "name", "confirmation"),
    "/api/firecracker/resume": _firecracker("resume"),
    "/api/firecracker/snapshot": _firecracker("snapshot", "name"),
    "/api/firecracker/start": _firecracker("start", "memory_mib", "cpus"),
    "/api/firecracker/stop": _firecracker("stop"),
    "/api/jobs": submit_job,
    "/api/jobs/approve": _job_action("approve"),
    "/api/jobs/cancel": _job_action("cancel"),
    "/api/jobs/retry": _job_action("retry"),
    "/api/workflows": submit_workflow,
    "/api/kubevirt/migrate": _kubevirt("migrate"),
    "/api/kubevirt/start": _kubevirt("start"),
    "/api/kubevirt/stop": _kubevirt("stop"),
    "/api/ledger/prove": lambda h, data: (200, h.store.ledger.prove(data.get("entry"))),
    "/api/ledger/verify": verify_ledger,
    "/api/lineage/descendants": lambda h, data: (200, {"found": h.store.ledger.descendants(str(data.get("of", "")))}),
    "/api/machines/draft": draft_machine,
    "/api/machines/plan": lambda h, data: (200, h.machines.plan(_machine(data))),
    "/api/native/genomes/register": _requires_native(register_genome),
    "/api/native/reconcile": _requires_native(reconcile_native),
    "/api/native/step": _requires_native(step_native),
    "/api/placement/plan": plan_cpu_placement,
    "/api/nodes/add": _node("add", "name", "address", "certificate"),
    "/api/nodes/remove": _node("remove", "name"),
    "/api/timelines/delete": delete_checkpoint,
    "/api/timelines/fork": fork_checkpoint,
    "/api/vms/create": create_guest,
    "/api/vms/reconcile": reconcile_fleet,
}

# The only changes an agent token may request. Approving and retrying stay with the operator.
AGENT_ROUTES = frozenset({"/api/jobs", "/api/jobs/cancel", "/api/workflows"})
