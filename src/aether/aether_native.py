"""Composition root for the additive AETHER native runtime."""
from __future__ import annotations

from .aether_core import Capability, Clock, ComputeMesh, Hydra, Lane, done
from .aether_capsule import CapsuleRuntime, DeterministicEcho, EchoAdapter, Fabric
from .aether_cognition import Enclave, LatentBus, SelfProtocol, Studio


class AetherNativeRuntime:
    """Owns only guest-process resources; never takes over host/hypervisor authority."""
    def __init__(self, topology=None, audit=None, echo_journal=None):
        self.clock = Clock()
        self.mesh = ComputeMesh(topology=topology, clock=self.clock)
        self.kernel = Hydra(self.mesh, self.clock)
        self.capsules = CapsuleRuntime(self.kernel)
        def _status_probe(ctx):
            ctx.log("built-in native status probe")
            yield done({"ok": True, "probe": "status-probe"})
        self.capsules.register_entrypoint("status-probe", _status_probe)
        adapter = EchoAdapter(echo_journal) if echo_journal is not None else None
        self.echo = DeterministicEcho(self.clock, adapter=adapter)
        self.echo.bind_kernel(self.kernel)
        self.capsules.echo = self.echo
        self.fabric = Fabric(self.capsules)
        self.bus = LatentBus(self.clock)
        self.studio = Studio()
        self._audit_events = []
        self._audit = audit or self._record_audit
        self.enclave = Enclave(self._audit)
        self.self_protocol = SelfProtocol(self._audit)

    def _record_audit(self, event, fields):
        self._audit_events.append({"time": self.clock.now(), "event": event,
                                   "fields": fields})
        if len(self._audit_events) > 2000:
            del self._audit_events[:-2000]
        if self.echo is not None:
            self.echo.record("audit." + str(event), {"virtual_time": self.clock.now(), "fields": fields})

    def attach_echo_journal(self, journal):
        self.echo.adapter = EchoAdapter(journal)
        self.echo.observer_error = None

    def emit(self, event, payload=None):
        return self.echo.emit(event, payload)

    def advance(self, duration):
        self.echo.record("clock.advance", {"duration": duration})
        self.clock.advance(duration)

    def reconcile(self):
        return self.fabric.reconcile()

    def status(self):
        return {
            "enabled": True,
            "authority": "guest_process_only",
            "host_actuation": False,
            "clock": self.clock.now(),
            "kernel": self.kernel.snapshot(),
            "fabric": self.fabric.status(),
            "latent_bus": {"topics": len(self.bus.subs),
                           "subscribers": sum(len(v) for v in self.bus.subs.values()),
                           "history_entries": len(self.bus.history)},
            "studio": {"tick": self.studio.tick, "fixed_dt": self.studio.dt,
                       "scenes": sorted(self.studio.scenes)},
            "enclave": {"mode": "software_sealed_context",
                        "hardware_attestation": False},
            "self_protocol": {"mode": "signed_data_manifest_only",
                              "executable_clone": False},
            "echo": self.echo.verify(),
            "audit_entries": len(self._audit_events),
        }

    def step(self, max_tasks=1):
        ran = self.kernel.step(max_tasks=max_tasks)
        self.echo.record("scheduler.step", {"max_tasks": max_tasks, "ran": ran})
        return ran

    def close(self):
        for task_id in list(self.kernel.tasks):
            self.kernel.cancel(task_id)
