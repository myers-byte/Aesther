import pytest

from aether.aether_core import (
    Capability, Clock, ComputeMesh, Hydra, Lane, ResourceError,
    R_COMPUTE, R_ENCLAVE, R_MODEL_LOAD, R_MODEL_TRAIN,
    R_SELF_FORK, R_SELF_MERGE, done, sleep, await_event,
)
from aether.aether_capsule import CapsuleRuntime, Fabric, Genome
from aether.aether_cognition import (
    Enclave, LatentBus, Model, SelfProtocol, Studio, TinyMLP,
)
from aether.aether_native import AetherNativeRuntime


def test_capability_attenuation_and_scope():
    root = Capability.mint({R_COMPUTE, R_MODEL_LOAD}, "*")
    child = root.derive({R_COMPUTE}, "worker")
    assert child.allows(R_COMPUTE, "worker")
    assert not child.allows(R_MODEL_LOAD, "worker")
    assert not child.allows(R_COMPUTE, "other")
    with pytest.raises(PermissionError):
        child.derive({R_MODEL_LOAD}, "worker")


def test_mesh_lease_accounting_and_atomic_resplit():
    clock = Clock()
    mesh = ComputeMesh({Lane.SCALAR: 2}, clock)
    lease = mesh.allocate(Lane.SCALAR, 2, "test")
    with pytest.raises(ResourceError):
        mesh.resplit({Lane.SCALAR: 1})
    assert mesh.telemetry()["scalar"]["used"] == 2
    assert mesh.release(lease) is True
    assert mesh.release(lease) is False
    mesh.resplit({Lane.SCALAR: 1})
    assert mesh.telemetry()["scalar"] == {"total": 1, "used": 0, "free": 1}


def test_hydra_enforces_capability_and_releases_lease():
    mesh = ComputeMesh({Lane.SCALAR: 1})
    kernel = Hydra(mesh)
    with pytest.raises(PermissionError):
        kernel.spawn(lambda _t: iter(()), Capability.mint(set()), name="denied")

    cap = Capability.mint({R_COMPUTE}, "worker")
    def worker(_task):
        yield done("complete")
    task = kernel.spawn(worker, cap, name="worker")
    assert kernel.step() == 1
    assert task.state == "done"
    assert mesh.telemetry()["scalar"]["used"] == 0


def test_hydra_resource_blocking_does_not_busy_requeue():
    mesh = ComputeMesh({Lane.SCALAR: 1})
    kernel = Hydra(mesh)
    cap = Capability.mint({R_COMPUTE}, "*")
    def long_task(_task):
        yield sleep(2)
        yield done()
    a = kernel.spawn(long_task, cap, name="a")
    b = kernel.spawn(long_task, cap, name="b")
    assert kernel.step(max_tasks=2) == 1
    assert a.state == "sleeping"
    assert b.state == "resource_blocked"
    assert not kernel.ready
    kernel.clock.advance(2)
    assert kernel.step() == 1
    assert b.state == "ready"


def test_genome_content_address_and_agen_roundtrip(tmp_path):
    genome = Genome("demo", lanes={"scalar": 1}, capabilities=[R_COMPUTE])
    path = tmp_path / "demo.agen"
    genome.write_agen(path)
    assert Genome.from_agen(path).digest() == genome.digest()
    with pytest.raises(FileExistsError):
        genome.write_agen(path)


def test_capsule_runtime_and_fabric_reconcile():
    clock = Clock()
    kernel = Hydra(ComputeMesh({Lane.SCALAR: 2}, clock), clock)
    runtime = CapsuleRuntime(kernel)
    def entry(ctx):
        ctx.log("started")
        yield done()
    runtime.register_entrypoint("main", entry)
    genome = Genome("demo", lanes={"scalar": 1}, capabilities=[R_COMPUTE])
    runtime.register(genome)
    fabric = Fabric(runtime)
    fabric.declare(genome)
    result = fabric.reconcile()
    assert len(result["deployed"]) == 1
    assert runtime.list()[0]["state"] == "running"
    kernel.step()
    assert kernel.stats["completed"] == 1


def test_model_requires_separate_load_and_train_rights():
    model = Model("m", TinyMLP([2, 3, 1]), Capability.mint({R_MODEL_LOAD}))
    assert len(model.infer([0.2, 0.3])) == 1
    with pytest.raises(PermissionError):
        model.train_step([0.2, 0.3], [0.5])
    with pytest.raises(ValueError):
        model.infer([float("nan"), 0.3])


def test_latent_bus_bounded_delivery():
    bus = LatentBus(Clock(), queue_size=1)
    sid = bus.subscribe("topic")
    bus.publish("topic", {"v": 1})
    bus.publish("topic", {"v": 2})
    assert bus.poll(sid) == {"v": 2}


def test_studio_fixed_timestep_and_catchup_bound():
    studio = Studio(hz=10, max_catchup_steps=2)
    ticks = []
    studio.register("scene", lambda dt, tick: ticks.append((dt, tick)))
    result = studio.advance(1.0)
    assert result["steps"] == 2
    assert ticks == [(0.1, 0), (0.1, 1)]


def test_enclave_is_process_local_and_capability_gated():
    audit = []
    enclave = Enclave(lambda event, fields: audit.append((event, fields)))
    cap = Capability.mint({R_ENCLAVE}, "ctx")
    handle = enclave.seal("ctx", {"value": 42}, cap)
    assert enclave.open(handle, cap) == {"value": 42}
    with pytest.raises(PermissionError):
        enclave.open(handle, Capability.mint(set(), "ctx"))
    assert enclave.attest()["available"] is False


def test_self_protocol_requires_signed_manifest_and_conflict_detection():
    audit = []
    protocol = SelfProtocol(lambda event, fields: audit.append((event, fields)))
    cap = Capability.mint({R_SELF_FORK, R_SELF_MERGE})
    fork = protocol.fork({"a": 1}, cap, "peer-a")
    result = protocol.merge({"a": 1}, fork, cap)
    assert result["applied"] is True
    changed = dict(fork)
    changed["manifest"] = {"a": 2}
    with pytest.raises(PermissionError):
        protocol.merge({"a": 1}, changed, cap)


def test_composition_root_reports_guest_only_authority():
    runtime = AetherNativeRuntime(topology={Lane.SCALAR: 2})
    status = runtime.status()
    assert status["enabled"] is True
    assert status["authority"] == "guest_process_only"
    assert status["host_actuation"] is False
    runtime.close()


def test_fabric_partition_quota_and_undeclare_stop():
    clock = Clock()
    kernel = Hydra(ComputeMesh({Lane.SCALAR: 4}, clock), clock)
    runtime = CapsuleRuntime(kernel)
    def entry(ctx):
        while True:
            yield sleep(1)
    runtime.register_entrypoint("main", entry)
    fabric = Fabric(runtime)
    partition = fabric.partition("blue", {"scalar": 1})
    genome = Genome("blue-worker", lanes={"scalar": 1}, capabilities=[R_COMPUTE])
    fabric.declare(genome, partition="blue")
    assert partition.used["scalar"] == 1
    with pytest.raises(ResourceError):
        fabric.declare(Genome("blue-worker-2", lanes={"scalar": 1}, capabilities=[R_COMPUTE]), partition="blue")
    fabric.reconcile()
    assert runtime.list()[0]["state"] == "running"
    fabric.undeclare("blue-worker")
    assert runtime.list()[0]["state"] == "stopped"
    assert partition.used["scalar"] == 0


def test_capsule_state_tracks_completed_hydra_task():
    clock = Clock()
    kernel = Hydra(ComputeMesh({Lane.SCALAR: 1}, clock), clock)
    runtime = CapsuleRuntime(kernel)
    def entry(ctx):
        yield done()
    runtime.register_entrypoint("main", entry)
    capsule = runtime.deploy(Genome("short-lived", lanes={"scalar": 1},
                                    capabilities=[R_COMPUTE]))
    assert capsule.state == "running"
    kernel.step()
    assert runtime.list()[0]["state"] == "done"


def test_deterministic_echo_replays_virtual_clock_and_scheduler():
    def build_runtime():
        runtime = AetherNativeRuntime(topology={Lane.SCALAR: 1})
        def entry(ctx):
            yield sleep(0.25)
            yield done()
        runtime.capsules.register_entrypoint("main", entry)
        runtime.capsules.deploy(Genome("replay-worker", lanes={"scalar": 1},
                                       capabilities=[R_COMPUTE]))
        return runtime

    source = build_runtime()
    assert source.step() == 1
    source.advance(0.25)
    assert source.step() == 1
    assert source.echo.verify()["identical"] is True

    target = build_runtime()
    replay = source.echo.replay_into(target)
    assert replay["identical"] is True
    assert target.clock.now() == source.clock.now()
    assert target.capsules.list()[0]["state"] == "done"


def test_genome_cannot_self_grant_privileged_rights():
    kernel = Hydra(ComputeMesh({Lane.SCALAR: 1}))
    runtime = CapsuleRuntime(kernel)
    def entry(ctx):
        yield done()
    runtime.register_entrypoint("main", entry)
    genome = Genome("privilege-escalation", lanes={"scalar": 1},
                    capabilities=[R_COMPUTE, R_SELF_FORK])
    with pytest.raises(PermissionError, match="trusted in-process"):
        runtime.deploy(genome)


def test_native_builtin_probe_is_registered_and_reconcilable():
    runtime = AetherNativeRuntime(topology={Lane.SCALAR: 1})
    genome = Genome("control-center-probe", lanes={"scalar": 1},
                    capabilities=[R_COMPUTE], entry="status-probe")
    runtime.capsules.register(genome)
    runtime.fabric.declare(genome)
    result = runtime.reconcile()
    assert len(result["deployed"]) == 1
    assert runtime.step() == 1
    assert runtime.capsules.list()[0]["state"] == "done"


def test_native_echo_adapter_remains_attached_without_replacing_runtime_journal():
    class CaptureJournal:
        def __init__(self):
            self.entries = []
        def record(self, kind, fields):
            self.entries.append((kind, fields))
            return len(self.entries)

    journal = CaptureJournal()
    runtime = AetherNativeRuntime(topology={Lane.SCALAR: 1}, echo_journal=journal)
    runtime.advance(0.5)
    assert runtime.status()["echo"]["entries"] == 1
    assert len(journal.entries) == 1
    assert journal.entries[0][0] == "native.clock.advance"

    replacement = CaptureJournal()
    runtime.attach_echo_journal(replacement)
    runtime.step()
    assert len(replacement.entries) == 1
    assert runtime.status()["echo"]["identical"] is True
    runtime.close()


def test_fabric_partition_quota_and_undeclare_stop():
    clock = Clock()
    kernel = Hydra(ComputeMesh({Lane.SCALAR: 4}, clock), clock)
    runtime = CapsuleRuntime(kernel)
    def entry(ctx):
        while True:
            yield sleep(1)
    runtime.register_entrypoint("main", entry)
    fabric = Fabric(runtime)
    partition = fabric.partition("blue", {"scalar": 1})
    genome = Genome("blue-worker", lanes={"scalar": 1}, capabilities=[R_COMPUTE])
    fabric.declare(genome, partition="blue")
    assert partition.used["scalar"] == 1
    with pytest.raises(ResourceError):
        fabric.declare(Genome("blue-worker-2", lanes={"scalar": 1}, capabilities=[R_COMPUTE]), partition="blue")
    fabric.reconcile()
    assert runtime.list()[0]["state"] == "running"
    fabric.undeclare("blue-worker")
    assert runtime.list()[0]["state"] == "stopped"
    assert partition.used["scalar"] == 0


def test_capsule_state_tracks_completed_hydra_task():
    clock = Clock()
    kernel = Hydra(ComputeMesh({Lane.SCALAR: 1}, clock), clock)
    runtime = CapsuleRuntime(kernel)
    def entry(ctx):
        yield done()
    runtime.register_entrypoint("main", entry)
    capsule = runtime.deploy(Genome("short-lived", lanes={"scalar": 1},
                                    capabilities=[R_COMPUTE]))
    assert capsule.state == "running"
    kernel.step()
    assert runtime.list()[0]["state"] == "done"


def test_deterministic_echo_replays_virtual_clock_and_scheduler():
    def build_runtime():
        runtime = AetherNativeRuntime(topology={Lane.SCALAR: 1})
        def entry(ctx):
            yield sleep(0.25)
            yield done()
        runtime.capsules.register_entrypoint("main", entry)
        runtime.capsules.deploy(Genome("replay-worker", lanes={"scalar": 1},
                                       capabilities=[R_COMPUTE]))
        return runtime

    source = build_runtime()
    assert source.step() == 1
    source.advance(0.25)
    assert source.step() == 1
    assert source.echo.verify()["identical"] is True

    target = build_runtime()
    replay = source.echo.replay_into(target)
    assert replay["identical"] is True
    assert target.clock.now() == source.clock.now()
    assert target.capsules.list()[0]["state"] == "done"


def test_genome_cannot_self_grant_privileged_rights():
    kernel = Hydra(ComputeMesh({Lane.SCALAR: 1}))
    runtime = CapsuleRuntime(kernel)
    def entry(ctx):
        yield done()
    runtime.register_entrypoint("main", entry)
    genome = Genome("privilege-escalation", lanes={"scalar": 1},
                    capabilities=[R_COMPUTE, R_SELF_FORK])
    with pytest.raises(PermissionError, match="trusted in-process"):
        runtime.deploy(genome)


def test_native_builtin_probe_is_registered_and_reconcilable():
    runtime = AetherNativeRuntime(topology={Lane.SCALAR: 1})
    genome = Genome("control-center-probe", lanes={"scalar": 1},
                    capabilities=[R_COMPUTE], entry="status-probe")
    runtime.capsules.register(genome)
    runtime.fabric.declare(genome)
    result = runtime.reconcile()
    assert len(result["deployed"]) == 1
    assert runtime.step() == 1
    assert runtime.capsules.list()[0]["state"] == "done"
