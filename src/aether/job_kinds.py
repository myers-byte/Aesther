"""The job catalogue: what each kind may do, what it accepts and how far it is trusted.

Levels: 0 observes, 1 changes the private workspace, 2 runs commands in a disposable
VM branch, 3 changes a guest or the host. An agent's level 3 jobs wait for the operator.
"""

import json
from types import MappingProxyType
from typing import NamedTuple

MAX_PAYLOAD_BYTES = 16384
APPROVAL_LEVEL = 3


class Kind(NamedTuple):
    level: int
    summary: str
    fields: MappingProxyType = MappingProxyType({})  # name -> (type, required)
    private: bool = False  # payload and result stay out of the public job list
    runnable: bool = True


KINDS = {
    "host_snapshot": Kind(0, "Record host capabilities and load"),
    "vm_preflight": Kind(0, "Check whether a guest can start"),
    "capacity_estimate": Kind(0, "Record CPU and memory limits"),
    "gaming_preflight": Kind(0, "Check for gaming tools"),
    "meta_observe": Kind(0, "Summarise host and queue state"),
    "workspace_list": Kind(0, "List workspace files", {"path": (str, False)}, private=True),
    "workspace_read": Kind(0, "Read a workspace file", {"path": (str, True)}, private=True),
    "workspace_write": Kind(
        1,
        "Replace a workspace file atomically",
        {"path": (str, True), "content": (str, True), "expected_sha256": (str, False)},
        private=True,
    ),
    "workspace_delete": Kind(
        1, "Delete a workspace file", {"path": (str, True), "expected_sha256": (str, True)}, private=True
    ),
    "workspace_restore": Kind(
        1,
        "Return a workspace file to an earlier version",
        {"path": (str, True), "sha256": (str, True)},
        private=True,
    ),
    "queue_backup": Kind(1, "Back up and verify the job database"),
    "branch_command": Kind(
        2,
        "Run a command in a disposable copy of a checkpointed guest",
        {"checkpoint": (str, True), "command": (list, True), "timeout_s": (int, False)},
        private=True,
    ),
    "remote_job": Kind(
        2,
        "Run a job on another paired machine; it moves if that machine goes away",
        {"kind": (str, True), "payload": (dict, False), "machine": (str, False)},
        private=True,
    ),
    "vm_teleport": Kind(
        2, "Send a checkpoint to a paired machine", {"checkpoint": (str, True), "machine": (str, True)}
    ),
    "vm_when_broken": Kind(
        2,
        "Find the first of a guest's checkpoints in which a command fails",
        {"vm": (str, True), "command": (list, True), "timeout_s": (int, False)},
        private=True,
    ),
    "image_fetch": Kind(3, "Download an operating system and check it against its publisher", {"os": (str, True)}),
    "image_import": Kind(
        3,
        "Convert a disk, disc or OVA from the images/incoming folder",
        {"file": (str, True), "name": (str, True), "raw": (bool, False)},
    ),
    "machine_up": Kind(3, "Create or update a guest from a machine file", {"machine": (dict, True)}, private=True),
    "stack_up": Kind(
        3, "Create or update several guests and their network from one file", {"stack": (dict, True)}, private=True
    ),
    "vm_scan": Kind(3, "Look up a guest's packages in the public vulnerability database", {"vm": (str, True)}),
    "vm_patch_trial": Kind(
        3,
        "Install updates in a copy of a guest, check it there, and keep the copy for you to promote",
        {"vm": (str, True), "check": (list, False)},
        private=True,
    ),
    "offsite_copy": Kind(3, "Send a disk backup to locked off-site storage", {"vm": (str, True), "file": (str, True)}),
    "offsite_fetch": Kind(3, "Bring an off-site copy back into images/incoming", {"name": (str, True)}),
    "image_push": Kind(3, "Send a machine image to a container registry", {"image": (str, True), "to": (str, True)}),
    "image_pull": Kind(3, "Get a machine image from a container registry", {"from": (str, True), "name": (str, True)}),
    "plugin": Kind(3, "Run one of your plugins", {"name": (str, True), "data": (dict, False)}, private=True),
    "vm_checkpoint": Kind(3, "Checkpoint a running guest", {"vm": (str, True), "name": (str, True)}),
    "os_build_request": Kind(3, "Ask the host operator to build AetherOS", runnable=False),
}


def validate(kind, payload):
    """Return the canonical JSON payload, or raise ``ValueError``."""
    if kind not in KINDS:
        raise ValueError("job kind is not allowlisted")
    if not isinstance(payload, dict):
        raise ValueError("payload must be an object")
    fields = KINDS[kind].fields
    unknown = sorted(set(payload) - set(fields))
    if unknown:
        raise ValueError(f"{kind} does not accept: {', '.join(unknown)}")
    for name, (expected, required) in fields.items():
        if name not in payload:
            if required:
                raise ValueError(f"{kind} needs {name}")
        elif type(payload[name]) is not expected:
            raise ValueError(f"{name} must be a {expected.__name__}")
    if kind == "remote_job":
        if payload["kind"] == kind:
            raise ValueError("a remote job cannot send another remote job")
        validate(payload["kind"], payload.get("payload", {}))
    text = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    if len(text.encode()) > MAX_PAYLOAD_BYTES:
        raise ValueError(f"payload is larger than {MAX_PAYLOAD_BYTES} bytes")
    return text
