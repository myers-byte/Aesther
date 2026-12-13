#!/usr/bin/env python3
"""Real KVM acceptance for two independent AetherOS guests in one VMFleet."""
import argparse
import json
import os
import shutil
import subprocess
import sys
import runpy
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from aether.vm import VMManager
from aether.vmfleet import VMFleet


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--kernel", default="build/buildroot/output/images/bzImage")
    parser.add_argument("--rootfs", default="build/buildroot/output/images/rootfs.ext4")
    parser.add_argument("--artifacts", default="build/kvm-fleet-acceptance")
    parser.add_argument("--timeout", type=int, default=240)
    parser.add_argument("--memory-mib", type=int, default=512)
    parser.add_argument("--cpus", type=int, default=1)
    args = parser.parse_args()

    kernel = Path(args.kernel).resolve()
    rootfs = Path(args.rootfs).resolve()
    kvm = Path("/dev/kvm")
    if not kvm.is_char_device() or not os.access(kvm, os.R_OK | os.W_OK):
        raise SystemExit("A usable /dev/kvm character device is required")
    if not shutil.which("qemu-system-x86_64") or not shutil.which("qemu-img"):
        raise SystemExit("qemu-system-x86_64 and qemu-img are required")
    if not kernel.is_file() or not rootfs.is_file():
        raise SystemExit("AetherOS Buildroot kernel and rootfs images are required")
    if not 512 <= args.memory_mib <= 4096 or not 1 <= args.cpus <= 4:
        raise SystemExit("Acceptance guest resources must be within 512..4096 MiB and 1..4 vCPUs")

    artifacts = Path(args.artifacts).resolve()
    artifacts.mkdir(parents=True, exist_ok=True)
    runtime = artifacts / "runtime"
    if runtime.exists():
        raise SystemExit("Refusing to reuse an existing KVM acceptance runtime directory")
    runtime.mkdir(mode=0o700)

    boot_helpers = runpy.run_path(str(Path(__file__).with_name("boot-test-buildroot.py")))
    wait_for_guest_agent = boot_helpers["wait_for_guest_agent"]

    default = VMManager(runtime / "vms", runtime / "vms" / "default.qcow2")
    fleet = VMFleet(default, max_instances=3, max_memory_mib=4096, max_vcpus=8)
    fleet.create("guest-a", size_gib=4)
    guest_ids = ("default", "guest-a")
    managers = {guest_id: fleet.get(guest_id) for guest_id in guest_ids}
    report = {
        "schema": "aether.kvm.fleet-acceptance.v1",
        "accelerator": "kvm",
        "kernel": str(kernel),
        "rootfs": str(rootfs),
        "guest_count": len(guest_ids),
        "guests": {},
        "checks": {},
    }
    started = []
    failure = None
    try:
        os.environ["AETHER_KERNEL"] = str(kernel)
        os.environ["AETHER_ROOTFS"] = str(rootfs)
        for guest_id in guest_ids:
            result = fleet.start_aetheros(
                guest_id, memory_mib=args.memory_mib, cpus=args.cpus, accelerator="kvm"
            )
            started.append(guest_id)
            report["guests"][guest_id] = {
                "pid": result.get("pid"),
                "disk": result.get("disk"),
                "boot_mode": result.get("boot_mode"),
                "accelerator": result.get("accelerator"),
                "memory_mib": result.get("memory_mib"),
                "cpus": result.get("cpus"),
            }

        for guest_id in guest_ids:
            manager = managers[guest_id]
            state = manager.status()
            if state.get("status") != "running" or state.get("accelerator") != "kvm":
                raise RuntimeError("Guest did not enter verified KVM running state: " + guest_id)
            guest_info = wait_for_guest_agent(manager.agent_dir / "agent.sock", args.timeout)
            inspection = manager.inspect()
            qmp = inspection.get("qmp", {}).get("observations", {}).get("query-status", {})
            if inspection.get("qmp", {}).get("available") is not True or qmp.get("running") is not True:
                raise RuntimeError("QMP did not verify the running guest: " + guest_id)
            report["guests"][guest_id].update({
                "qga_version": guest_info["version"],
                "qmp_status": qmp.get("status"),
                "serial_log_path": str(manager.vm_dir / "default.serial.log"),
            })

        disks = [report["guests"][guest_id]["disk"] for guest_id in guest_ids]
        if len(set(disks)) != len(guest_ids):
            raise RuntimeError("Fleet guests do not have independent active disks")
        report["checks"]["two_kvm_guests_running"] = True
        report["checks"]["independent_storage_paths"] = True
        report["checks"]["guest_agent_handshakes"] = True
        report["checks"]["qmp_running_state"] = True

        first = managers[guest_ids[0]]
        first.pause()
        if first.status().get("status") != "paused":
            raise RuntimeError("First guest did not enter paused state")
        first.resume()
        if first.status().get("status") != "running":
            raise RuntimeError("First guest did not resume")
        if managers[guest_ids[1]].status().get("status") != "running":
            raise RuntimeError("Pausing one guest affected the independent peer")
        report["checks"]["independent_pause_resume"] = True

        inventory = fleet.list_instances()
        active = [item for item in inventory["instances"] if item.get("status") in ("running", "paused")]
        if len(active) != 2:
            raise RuntimeError("Fleet inventory did not report both active guests")
        budget = inventory["resource_budget"]
        if budget.get("allocated_memory_mib") != args.memory_mib * 2:
            raise RuntimeError("Fleet memory accounting does not match the two guests")
        if budget.get("allocated_vcpus") != args.cpus * 2:
            raise RuntimeError("Fleet vCPU accounting does not match the two guests")
        report["resource_budget"] = budget
        report["checks"]["aggregate_resource_accounting"] = True

        for guest_id in guest_ids:
            stopped = managers[guest_id].stop()
            if stopped.get("status") != "stopped" or managers[guest_id].status().get("status") != "stopped":
                raise RuntimeError("Guest did not stop cleanly: " + guest_id)
        started.clear()
        report["checks"]["both_guests_stopped"] = True

        for guest_id in guest_ids:
            manager = managers[guest_id]
            snapshot = manager.snapshot("kvm-acceptance")
            verified = manager.list_snapshots()["snapshots"]
            item = next((entry for entry in verified if entry.get("name") == "kvm-acceptance"), None)
            if not snapshot.get("created") or not item or item.get("verified") is not True:
                raise RuntimeError("Snapshot integrity acceptance failed: " + guest_id)
            restored = manager.restore_snapshot("kvm-acceptance", "RESTORE:kvm-acceptance")
            if restored.get("restored") != "kvm-acceptance":
                raise RuntimeError("Snapshot restore acceptance failed: " + guest_id)
        report["checks"]["snapshot_sha256_qcow2_restore"] = True

    except Exception as error:
        failure = error
        report["error"] = "{0}: {1}".format(type(error).__name__, error)
    finally:
        for guest_id in reversed(started):
            try:
                state = managers[guest_id].status()
                if state.get("status") in ("running", "paused"):
                    managers[guest_id].stop()
            except Exception as error:
                report.setdefault("cleanup_errors", []).append(
                    "{0}: {1}".format(guest_id, error)
                )
        for guest_id, manager in managers.items():
            serial = manager.vm_dir / "default.serial.log"
            if serial.is_file():
                shutil.copy2(serial, artifacts / (guest_id + ".serial.log"))
        (artifacts / "report.json").write_text(
            json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )

    if failure is not None:
        raise failure
    if report.get("cleanup_errors"):
        raise RuntimeError("KVM fleet acceptance passed but cleanup reported errors")
    print("PASS: two AetherOS guests booted on KVM; QGA, QMP, independent storage, "
          "pause/resume, aggregate admission, snapshot integrity and restore verified.")
    print(json.dumps(report, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
