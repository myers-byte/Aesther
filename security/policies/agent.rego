package aether.agent
import rego.v1

default allow := false

allow if {
  input.action == "host_snapshot"
}
allow if {
  input.action == "vm_preflight"
}
allow if {
  input.action == "capacity_estimate"
}

requires_approval if {
  input.action in {"vm_start", "vm_stop", "vm_pause", "vm_resume", "vm_disk_create", "vm_snapshot"}
}

deny_reason := "action is not in the AETHER capability allowlist" if not allow
