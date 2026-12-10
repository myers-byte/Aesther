"""Bounded observe/analyse/propose/simulate meta-control engine."""
from .host import snapshot
from .vm import VMManager
from .policy import evaluate
class MetaEngine:
    def __init__(self,vm=None): self.vm=vm or VMManager()
    def assess(self):
        host=snapshot(); preflight=self.vm.preflight(); vm=self.vm.status()
        findings=[]; proposals=[]
        if not preflight["qemu"]:
            findings.append({"level":"warning","code":"QEMU_MISSING","message":"QEMU system emulator is not installed"})
        if not preflight["disk_exists"]:
            findings.append({"level":"info","code":"VM_DISK_MISSING","message":"Default virtual disk has not been created"})
            proposals.append(self._proposal("vm_disk_create",{"size_gib":16},"Create a new 16 GiB qcow2 disk"))
        if not preflight["kvm_available"]:
            findings.append({"level":"info","code":"KVM_UNAVAILABLE","message":"KVM acceleration is unavailable; TCG is the fallback"})
        if not preflight.get("aetheros_ready"):
            findings.append({"level":"info","code":"AETHEROS_IMAGE_MISSING","message":"Buildroot kernel/rootfs output is not available for direct AetherOS boot"})
        if vm.get("status") in ("running","paused"):
            findings.append({"level":"info","code":"VM_ACTIVE","message":"Default VM is active"})
        return {"phase":"observe-analyse-propose-simulate","host":host,"vm":vm,"preflight":preflight,
                "findings":findings,"proposals":proposals,
                "simulation":{"executed":False,"host_state_changed":False,
                              "note":"Proposals are advisory. No action is automatically applied."}}
    def _proposal(self,action,params,description):
        policy=evaluate(action,params)
        return {"action":action,"params":params,"description":description,
                "policy":policy,"simulation":{"would_execute":False,"side_effects":[]}}
