"""Read-only observer for locally managed libvirt domains.

AETHER's QEMU VMFleet remains the sole lifecycle authority for its own guests.
This optional probe inventories other local libvirt domains for operator
visibility; it never starts, stops, edits, or adopts those domains.
"""

import os
import re
import shutil
import subprocess


class LibvirtProbeError(RuntimeError):
    pass


_UUID = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
_MEMORY = re.compile(r"^([0-9]+)\s+KiB$", re.IGNORECASE)


def _parse_dominfo(raw, domain_uuid):
    fields = {}
    for line in raw.splitlines():
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        fields[key.strip().lower()] = value.strip()

    def integer(key):
        value = fields.get(key, "")
        match = re.fullmatch(r"[0-9]+", value)
        return int(value) if match else None

    def memory_mib(key):
        match = _MEMORY.fullmatch(fields.get(key, ""))
        return int(match.group(1)) // 1024 if match else None

    return {
        "uuid": domain_uuid,
        "name": fields.get("name", "unknown")[:128],
        "state": fields.get("state", "unknown")[:64].lower(),
        "vcpus": integer("cpu(s)"),
        "max_memory_mib": memory_mib("max memory"),
        "used_memory_mib": memory_mib("used memory"),
        "persistent": fields.get("persistent", "").lower() == "yes",
        "autostart": fields.get("autostart", "").lower() == "enable",
        "ownership": "external_libvirt_domain",
    }


class LibvirtProbe:
    def __init__(self, uri=None, timeout=1.5, max_domains=16):
        self.uri = uri or os.environ.get("AETHER_LIBVIRT_URI", "qemu:///system")
        self.timeout = float(timeout)
        self.max_domains = int(max_domains)
        if not (self.uri.startswith("qemu:///") or self.uri.startswith("test:///")):
            raise LibvirtProbeError("Only local qemu:/// and test:/// libvirt URIs are permitted")
        if not 0.1 <= self.timeout <= 10:
            raise LibvirtProbeError("Libvirt probe timeout must be 0.1..10 seconds")
        if not 1 <= self.max_domains <= 64:
            raise LibvirtProbeError("Libvirt domain limit must be 1..64")

    def snapshot(self):
        virsh = shutil.which("virsh")
        if not virsh:
            return {
                "available": False,
                "configured": True,
                "uri": self.uri,
                "reason": "virsh is not installed",
                "domains": [],
                "control": "read_only",
            }
        base = [virsh, "--readonly", "-c", self.uri]
        try:
            result = subprocess.run(
                [*base, "list", "--all", "--uuid"],
                check=True,
                capture_output=True,
                text=True,
                timeout=self.timeout,
                stdin=subprocess.DEVNULL,
            )
        except (OSError, subprocess.SubprocessError) as error:
            return {
                "available": False,
                "configured": True,
                "uri": self.uri,
                "reason": "libvirt inventory query failed: " + str(error),
                "domains": [],
                "control": "read_only",
            }

        uuids = [line.strip() for line in result.stdout.splitlines() if _UUID.fullmatch(line.strip())]
        truncated = len(uuids) > self.max_domains
        domains = []
        errors = []
        for domain_uuid in uuids[: self.max_domains]:
            try:
                info = subprocess.run(
                    [*base, "dominfo", domain_uuid],
                    check=True,
                    capture_output=True,
                    text=True,
                    timeout=self.timeout,
                    stdin=subprocess.DEVNULL,
                )
                domains.append(_parse_dominfo(info.stdout, domain_uuid))
            except (OSError, subprocess.SubprocessError) as error:
                errors.append({"uuid": domain_uuid, "reason": str(error)})
        return {
            "available": True,
            "configured": True,
            "uri": self.uri,
            "domain_count": len(uuids),
            "returned_count": len(domains),
            "truncated": truncated,
            "domains": domains,
            "errors": errors,
            "control": "read_only",
            "ownership_note": "These domains are externally managed and are not adopted into AETHER VMFleet.",
        }
