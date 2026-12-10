package aether.agent

default allow := false
allowed_kinds := {"host_snapshot", "vm_preflight", "capacity_estimate"}

allow if {
  input.kind in allowed_kinds
  input.privileged != true
}

approval_required if {
  input.privileged == true
}
