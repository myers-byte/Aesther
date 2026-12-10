from .host import snapshot
from .vm import VMManager
def render():
    h=snapshot(); vm=VMManager().status()
    lines=["# HELP aether_host_cpu_threads Logical CPU threads","# TYPE aether_host_cpu_threads gauge",
    "aether_host_cpu_threads {0}".format(h.get("cpu_count") or 0),
    "# HELP aether_kvm_available Whether /dev/kvm is accessible","# TYPE aether_kvm_available gauge",
    "aether_kvm_available {0}".format(int(bool(h.get("kvm_device")))),
    "# HELP aether_vm_running Whether the default VM is active","# TYPE aether_vm_running gauge",
    "aether_vm_running {0}".format(int(vm.get("status") in ("running","paused")))]
    return "\n".join(lines)+"\n"
