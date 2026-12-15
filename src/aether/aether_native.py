"""Composition root for the additive AETHER native runtime."""
from __future__ import annotations

from .aether_core import Capability, Clock, ComputeMesh, Hydra, Lane
from .aether_capsule import CapsuleRuntime, EchoAdapter, Fabric
from .aether_cognition import Enclave, LatentBus, SelfProtocol, Studio


class AetherNativeRuntime:
    """Owns only guest-process resources; never takes over host/hypervisor authority."""
    def __init__(self, topology=None, audit=None, echo_journal=None):
        self.clock = Clock()
        self.mesh = ComputeMesh(topology=topology, clock=self.clock)
        self.kernel = Hydra(self.mesh, self.clock)
        self.capsules = CapsuleRuntime(self.kernel)
        self.fabric = Fabric(self.capsules)
        self.bus = LatentBus(self.clock)
        self.studio = Studio()
        self._audit_events = []
        self._audit = audit or self._record_audit
        self.enclave = Enclave(self._audit)
        self.self_protocol = SelfProtocol(self._audit)
        self.echo = EchoAdapter(echo_journal) if echo_journal is not None else None

    def _record_audit(self, event, fields):
        self._audit_events.append({"time": self.clock.now(), "event": event,
                                   "fields": fields})
        if len(self._audit_events) > 2000:
            del self._audit_events[:-2000]
        if self.echo is not None:
            self.echo.record(self.clock.now(), event, fields)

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
            "audit_entries": len(self._audit_events),
        }

    def step(self, max_tasks=1):
        return self.kernel.step(max_tasks=max_tasks)

    def close(self):
        for task_id in list(self.kernel.tasks):
            self.kernel.cancel(task_id)
