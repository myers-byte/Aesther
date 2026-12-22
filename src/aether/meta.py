"""Bounded observe/analyse/propose/simulate meta-control engine."""

from .host import snapshot
from .policy import evaluate
from .vm import VMManager


class MetaEngine:
    """Two-pass, evidence-only system reflection. It never actuates host state."""

    def __init__(self, vm=None, runtime=None):
        self.vm = vm or VMManager()
        self.runtime = runtime

    def assess(self):
        host = snapshot()
        preflight = self.vm.preflight()
        vm = self.vm.status()
        findings = []
        proposals = []

        qemu_available = bool(preflight.get("qemu"))
        image_ready = bool(preflight.get("aetheros_ready"))
        disk_exists = bool(preflight.get("disk_exists"))
        kvm_available = bool(preflight.get("kvm_available"))

        if not qemu_available:
            findings.append(
                {"level": "warning", "code": "QEMU_MISSING", "message": "QEMU system emulator is not installed"}
            )
        if not disk_exists:
            findings.append(
                {"level": "info", "code": "VM_DISK_MISSING", "message": "Default virtual disk has not been created"}
            )
            proposals.append(self._proposal("vm_disk_create", {"size_gib": 16}, "Create a new 16 GiB qcow2 disk"))
        if not kvm_available:
            findings.append(
                {
                    "level": "info",
                    "code": "KVM_UNAVAILABLE",
                    "message": "KVM acceleration is unavailable; TCG is the fallback",
                }
            )
        if not image_ready:
            findings.append(
                {
                    "level": "info",
                    "code": "AETHEROS_IMAGE_MISSING",
                    "message": "Buildroot kernel/rootfs output is not available for direct AetherOS boot",
                }
            )
        if vm.get("status") in ("running", "paused"):
            findings.append({"level": "info", "code": "VM_ACTIVE", "message": "Default VM is active"})

        runtime_status = None
        runtime_error = None
        if self.runtime is not None:
            try:
                runtime_status = self.runtime.status()
            except Exception as error:
                runtime_error = str(error)
                findings.append(
                    {
                        "level": "warning",
                        "code": "STOCHASTICA_STATUS_UNAVAILABLE",
                        "message": "STOCHASTICA runtime status could not be read: " + runtime_error,
                    }
                )
        entropy_credit_ok = None
        if runtime_status is not None:
            reservoir = runtime_status.get("reservoir") or {}
            security = runtime_status.get("security") or {}
            entropy_credit_ok = (
                reservoir.get("entropy_credit_bits") == 0 and security.get("sensor_entropy_credit_bits") == 0
            )
            if not entropy_credit_ok:
                findings.append(
                    {
                        "level": "critical",
                        "code": "STOCHASTICA_ENTROPY_CREDIT_INVARIANT_BROKEN",
                        "message": "Sensor-derived cryptographic entropy credit is not proven to be zero",
                    }
                )
            if runtime_status.get("state") != "LIVE":
                findings.append(
                    {
                        "level": "warning",
                        "code": "STOCHASTICA_RUNTIME_NOT_LIVE",
                        "message": "STOCHASTICA supervisor is not reporting LIVE",
                    }
                )
            energy_status = (runtime_status.get("energy_harvester") or {}).get("status", "UNKNOWN")
            if energy_status == "NOT_CONNECTED":
                findings.append(
                    {
                        "level": "info",
                        "code": "PHYSICAL_HARVESTER_NOT_CONNECTED",
                        "message": "No authenticated external harvesting hardware measurements have been received",
                    }
                )

        boot_status = (
            "NOT_BOOT_READY"
            if not qemu_available or not image_ready
            else "TCG_ONLY"
            if not kvm_available
            else "KVM_PREFLIGHT_AVAILABLE"
        )
        entropy_check = (
            "PASS" if entropy_credit_ok is True else "FAIL" if entropy_credit_ok is False else "NOT_OBSERVED"
        )
        energy_status = (
            (runtime_status.get("energy_harvester") or {}).get("status", "UNKNOWN")
            if runtime_status is not None
            else "NOT_OBSERVED"
        )

        # Pass 1 aggregates observed subsystem evidence. Pass 2 checks cross-domain invariants.
        reflection = {
            "bounded": True,
            "max_passes": 2,
            "completed_passes": 2,
            "actuation": "disabled",
            "passes": [
                {
                    "name": "evidence_aggregation",
                    "status": "complete",
                    "domains": ["host", "virtualization", "aetheros", "stochastica"],
                },
                {
                    "name": "cross_domain_consistency",
                    "status": "complete",
                    "checks": [
                        {"name": "sensor_entropy_credit_zero", "status": entropy_check},
                        {
                            "name": "external_harvester_truthful_state",
                            "status": "PASS"
                            if energy_status
                            in ("NOT_CONNECTED", "AUTHENTICATED_UNVERIFIED", "CALIBRATION_ID_ALLOWLISTED", "STALE")
                            else "NOT_OBSERVED",
                        },
                        {"name": "boot_readiness_classified", "status": "PASS", "result": boot_status},
                    ],
                },
            ],
            "conclusion": "Evidence was aggregated and checked once; no recursive actuation or host mutation occurred.",
        }
        readiness = {
            "status": boot_status,
            "qemu_available": qemu_available,
            "aetheros_image_available": image_ready,
            "kvm_available": kvm_available,
            "default_disk_exists": disk_exists,
            "qualification_note": "Capability classification only; it does not prove image build, guest boot, hardware acceleration or production qualification.",
        }
        return {
            "phase": "observe-analyse-propose-simulate",
            "host": host,
            "vm": vm,
            "preflight": preflight,
            "stochastica": runtime_status,
            "stochastica_error": runtime_error,
            "readiness": readiness,
            "reflection": reflection,
            "findings": findings,
            "proposals": proposals,
            "simulation": {
                "executed": False,
                "host_state_changed": False,
                "note": "Proposals are advisory. No action is automatically applied.",
            },
        }

    def _proposal(self, action, params, description):
        policy = evaluate(action, params)
        return {
            "action": action,
            "params": params,
            "description": description,
            "policy": policy,
            "simulation": {"would_execute": False, "side_effects": []},
        }
