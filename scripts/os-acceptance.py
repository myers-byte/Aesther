#!/usr/bin/env python3
"""Install a published operating system from a machine file, then branch, change and rewind it for real.

Usage: scripts/os-acceptance.py NAME [REPORT.json]. Needs QEMU, internet access and, for sensible speed, KVM.
"""

import json
import os
import platform
import shlex
import sys
import tempfile
import time
from pathlib import Path

DATA = tempfile.mkdtemp(prefix="os-", dir="/var/tmp")
os.environ["AETHER_DATA_DIR"] = DATA
os.environ.setdefault("AETHER_VM_HOST_MEMORY_RESERVE_MIB", "512")
sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from aether.images import CATALOGUE, Images  # noqa: E402
from aether.ledger import Ledger  # noqa: E402
from aether.machine import Machines  # noqa: E402
from aether.timelines import Timelines  # noqa: E402
from aether.vm import VMManager  # noqa: E402
from aether.vmfleet import VMFleet  # noqa: E402
from aether.warden import Warden  # noqa: E402

READY = "AETHER-READY"
LIMIT = int(os.environ.get("AETHER_OS_TIMEOUT", "900"))


def until(what, check, seconds=LIMIT):
    started = time.monotonic()
    while time.monotonic() - started < seconds:
        if check():
            return round(time.monotonic() - started, 1)
        time.sleep(1)
    raise SystemExit(f"FAIL: timed out waiting for {what}")


def main(name):
    root = Path(DATA)
    fleet = VMFleet(VMManager(root / "vms", root / "unused.qcow2"), max_memory_mib=8192, max_vcpus=8)
    timelines, ledger = Timelines(fleet), Ledger(root / "ledger.sqlite3")
    fleet.warden = Warden(fleet, ledger, timelines.source_of)
    images = Images(root / "images")
    machines = Machines(fleet, images, fleet.warden, platform.machine())
    copy, done, report = None, [], {"system": name, "title": CATALOGUE[name].title}

    def ok(text):
        done.append(text)
        print(f"ok: {name}: {text}", flush=True)

    started = time.monotonic()
    image = images.fetch(name, platform.machine())
    report |= {"image": image["image"], "source": image["source"]}
    ok(f"downloaded and matched its published checksum in {time.monotonic() - started:.0f} s")
    disk = max(12, -(-image["disk_bytes"] >> 30))
    spec = {"name": "guest", "os": name, "memory_mib": 2048, "cpus": 2, "disk_gib": disk}
    if name != "freebsd":
        spec["packages"] = (
            ["gcc", "musl-dev"]
            if name == "alpine"
            else ["gcc"]
            if name not in ("debian", "ubuntu", "ubuntu-24")
            else ["gcc", "libc6-dev"]
        )
    # The login service may be taking over the line at that very moment, so say it until it is written.
    say = f"[ -c /dev/$port ] || continue; for try in 1 2 3 4 5; do echo {READY} > /dev/$port && break; sleep 2; done"
    spec["run"] = [f"for port in ttyS0 ttyu0 ttyAMA0; do {say}; done; true"]
    machines.up(spec)
    guest = fleet.get("guest")
    report["accelerator"] = guest.status()["accelerator"]
    try:
        seconds = until("first boot", lambda: READY in guest.serial_tail(65536)["log"])
        ok(f"started and configured itself in {seconds:.0f} s ({report['accelerator']})")
        until("the guest agent", lambda: guest.guest_agent("guest-ping")["available"], 180)
        ok("its guest agent answers")
        saved = timelines.checkpoint("guest", "clean")
        ok(f"checkpointed; it paused for {saved['pause_ms']} ms")
        branch = timelines.fork("clean", "copy")
        ok(f"copied while running in {branch['fork_ms']} ms")
        copy = fleet.get("copy")
        pid = copy.status()["pid"]
        copy._qmp("set-action", {"shutdown": "pause"})  # if it stops by itself, keep it to be looked at
        shell = ["/bin/sh", "-c", "echo changed > /var/tmp/mark && . /etc/os-release && echo $PRETTY_NAME"]
        said = timelines.run_in_branch("copy", shell, 60)
        if said["exit_code"]:
            raise SystemExit(f"FAIL: a command in the copy failed: {said}")
        if said["duration_s"] > 20:
            raise SystemExit(f"FAIL: the copy's clock stood still: {said}")
        report["reported"] = said["output"].strip()
        ok(f"a command ran in the copy: {report['reported']}")
        program = '#include <stdio.h>\nint main(void) { puts("built here"); }\n'
        build = f"cd /var/tmp && printf %s {shlex.quote(program)} > a.c && cc a.c -o a && ./a"
        said = timelines.run_in_branch("copy", ["/bin/sh", "-c", build], 60)
        if said["output"].strip() != "built here":
            raise SystemExit(f"FAIL: building a program in the copy failed: {said}")
        ok("a C program was compiled and run in the copy")
        timelines.discard("copy", "DISCARD:copy")
        back = timelines.rewind("guest", "clean", "REWIND:clean")
        until("the guest agent after rewinding", lambda: guest.guest_agent("guest-ping")["available"], 120)
        ok(f"rewound without a reboot in {back['switch_ms']} ms")
        images.verify(image["image"])
        ok("the shared image is unchanged")
        ledger.verify()
    except BaseException:
        print(guest.serial_tail(65536)["log"][-6000:], flush=True)
        if copy:
            try:
                for question in ("info status", "info registers -a"):
                    print(copy._qmp("human-monitor-command", {"command-line": question}), flush=True)
            except Exception as error:
                print(f"the copy does not answer: {error}", flush=True)
                try:
                    print("its process ended with", os.waitpid(pid, os.WNOHANG), flush=True)
                except OSError as gone:
                    print(gone, flush=True)
        for log in sorted((root / "vms").rglob("*.log")):
            print(f"--- {log.relative_to(root)}\n{log.read_text(errors='replace')[-1500:]}", flush=True)
        raise
    finally:
        report["checks"] = done
        if len(sys.argv) > 2:
            Path(sys.argv[2]).write_text(json.dumps(report, indent=2) + "\n")
        for item in fleet.list_instances()["instances"]:
            if item["status"] == "running":
                fleet.get(item["id"]).stop()
    print(f"PASS: {CATALOGUE[name].title}")


main(sys.argv[1])
