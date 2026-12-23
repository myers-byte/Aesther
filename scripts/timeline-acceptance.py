#!/usr/bin/env python3
"""Boot AetherOS, then trial, promote and rewind it live. Evidence comes from inside the guest."""

import argparse
import base64
import json
import os
import socket
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from aether import guest_ops  # noqa: E402
from aether.guardian import Guardian  # noqa: E402
from aether.guest_agent import GuestAgentClient  # noqa: E402
from aether.jobs import JobStore  # noqa: E402
from aether.timelines import AS_SERVICE, Timelines  # noqa: E402
from aether.vm import VMManager  # noqa: E402
from aether.vmfleet import VMFleet  # noqa: E402
from aether.workers import JobRunner  # noqa: E402

MARKER = "/var/lib/timeline-marker"


def shell(command):
    return ["/bin/sh", "-c", command]


def wait_for(description, probe, timeout):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = probe()
        if value:
            return value
        time.sleep(1)
    raise SystemExit(f"FAIL: timed out waiting for {description}")


def require(condition, message):
    if not condition:
        raise SystemExit("FAIL: " + message)
    print("ok:", message, flush=True)


def run(timelines, boot_timeout):
    fleet, source = timelines.fleet, timelines.fleet.default_manager

    def read_source(name):
        """Commands never run in an original guest, so read its state through a throwaway branch."""
        timelines.checkpoint("default", name)
        timelines.fork(name, name)
        result = timelines.run_in_branch(
            name, shell(f"cat {MARKER} 2>/dev/null; cat /proc/sys/kernel/random/boot_id"), 90
        )
        timelines.discard(name, "DISCARD:" + name)
        return result["output"].split()

    fleet.start_aetheros("default", 512, 1, "auto")
    wait_for("the guest agent", lambda: source.guest_agent("guest-ping")["available"], boot_timeout)
    [boot_id] = read_source("probe-before")

    trial = timelines.start_trial(
        "default",
        {
            "good": shell(f"echo good > {MARKER}; sync"),
            "bad": shell(f"echo bad > {MARKER}; sync"),
        },
        check=shell(f"grep -qx good {MARKER}"),
        timeout=120,
    )

    def finished():
        latest = next(item for item in timelines.overview()["trials"] if item["id"] == trial["id"])
        return latest if latest["status"] != "running" else None

    trial = wait_for("the trial", finished, 600)
    print(json.dumps(trial, indent=2), flush=True)
    require(trial["status"] == "completed" and trial["winner"] == "good", "the passing candidate won")
    require(not trial["results"][1]["passed"], "the failing candidate was rejected")
    usage = trial["results"][0]["usage"]
    require(usage["memory_shared_bytes"] > usage["memory_own_bytes"], "the branch shares most of its memory")
    timelines.discard("bad", "DISCARD:bad")

    promoted = timelines.promote("good", "PROMOTE:good")
    timelines.discard("good", "DISCARD:good")
    require(read_source("probe-after") == ["good", boot_id], "promotion changed the guest without a reboot")
    timelines.rewind("default", promoted["undo_checkpoint"], "REWIND:" + promoted["undo_checkpoint"])
    require(read_source("probe-undo") == [boot_id], "rewind restored the guest as it was, without a reboot")
    run_jobs(timelines)
    require(source.reconcile()["action"] == "verified", "the guest is still managed")
    return {"trial": trial, "promoted": promoted}


def check_live_controls(timelines):
    """Change a running guest from outside and confirm from inside that it noticed."""
    guest = timelines.fleet.get("networked")

    def inside(text):
        return timelines.run_in_branch("networked", shell(text), 90)["output"].strip()

    carrier = "cat /sys/class/net/e*/carrier 2>/dev/null || echo 0"
    require(inside(carrier) == "1", "the guest sees its network cable")
    guest_ops.run(guest, "cable", {"connected": False})
    require(inside(carrier) != "1", "the guest noticed the cable was unplugged")
    guest_ops.run(guest, "cable", {"connected": True})
    before = guest_ops.run(guest, "set-memory", {"memory_mib": 512})["present_mib"]
    guest_ops.run(guest, "set-memory", {"memory_mib": 384})
    wait_for("the guest to hand back memory", lambda: guest._qmp("query-balloon")["actual"] < 400 << 20, 60)
    print(f"ok: the guest handed back memory, from {before} MiB to under 400 MiB", flush=True)
    timelines._load("jobs", verify=True)  # raises if giving memory back changed the shared file
    print("ok: the checkpoint it shares memory with is undamaged", flush=True)
    guest_ops.run(guest, "set-memory", {"memory_mib": 512})
    require(
        "virtio_rng" in inside("cat /sys/class/misc/hw_random/rng_available"), "the guest has a random number device"
    )


def run_jobs(timelines):
    """Run queued commands in branches of the live guest."""
    store = JobStore(timelines.root.parent / "jobs.sqlite3")
    runner = JobRunner(store, timelines=timelines)

    # QEMU's own router answers pings, so only a connection to a real service proves anything.
    listener = socket.create_server(("127.0.0.1", 0))
    address = ("10.0.2.2", listener.getsockname()[1])
    reach_host = f"python3 -c 'import socket; socket.create_connection({address}, 10)' 2>/dev/null".replace(
        "'10.0.2.2'", '"10.0.2.2"'
    )

    def command(text, after):
        payload = {"checkpoint": "jobs", "command": shell(text)}
        return {"kind": "branch_command", "payload": payload, "after": [after]}

    jobs = store.submit_workflow(
        {
            "save": {"kind": "vm_checkpoint", "payload": {"vm": "default", "name": "jobs"}},
            "pass": command(f"{reach_host} || echo from-a-branch", "save"),
            "fail": command("exit 7", "pass"),
            "skipped": {"kind": "host_snapshot", "after": ["fail"]},
        }
    )["jobs"]
    while runner.run_once():
        pass
    outcome = {name: store.get(job_id) for name, job_id in jobs.items()}
    states = {name: job["status"] for name, job in outcome.items()}
    print(json.dumps({name: [job["status"], job["error"]] for name, job in outcome.items()}), flush=True)
    timelines.fork("jobs", "networked")
    check_live_controls(timelines)
    reachable = timelines.run_in_branch("networked", shell(reach_host), 90)
    timelines.discard("networked", "DISCARD:networked")
    require(reachable["exit_code"] == 0, "an ordinary branch can reach this host")
    require(outcome["pass"]["status"] == "completed", "a queued command ran inside a branch")
    require(outcome["pass"]["result"]["output"].strip() == "from-a-branch", "it could not reach this host")
    require(states["fail"] == "failed" and states["skipped"] == "cancelled", "a failing command stopped the next job")
    require(not timelines.overview()["branches"], "no branch was left behind")


def check_self_healing(timelines):
    """Crash the guest's kernel for real, and let the guardian bring it back."""
    manager = timelines.fleet.default_manager
    client = GuestAgentClient(manager.agent_dir / "agent.sock", timeout=10)

    def inside(text):
        """Run in the original guest, which the product itself never does."""
        pid = Timelines._spawn(client, [*AS_SERVICE, *shell(text)])
        state = wait_for(
            "the guest to finish", lambda: (s := client.exchange("guest-exec-status", {"pid": pid}))["exited"] and s, 60
        )
        return base64.b64decode(state.get("out-data", "")).decode().strip()

    guardian = Guardian(timelines)
    guardian.guard("default", {"every_s": 30, "hang_after_s": 15})
    inside("echo precious > /run/precious")
    guardian.tick()
    require(guardian._moments("default"), "a healthy guest is remembered")
    started = inside("cat /proc/sys/kernel/random/boot_id")
    eat = "import itertools; kept = [bytearray(b'x' * (1 << 24)) for _ in itertools.count()]"
    crash = shell(f'echo 2 > /proc/sys/vm/panic_on_oom; python3 -c "{eat}"')
    Timelines._spawn(client, [*AS_SERVICE, *crash])  # out of memory, and told to panic when that happens
    wait_for("the kernel to crash", lambda: manager._qmp("query-status")["status"] == "guest-panicked", 60)
    begun = time.monotonic()
    guardian.tick()
    spent = round(time.monotonic() - begun, 1)
    state = guardian.overview()["guests"]["default"]
    require(
        state["healed"] == 1, f"a crashed kernel was noticed and healed in {spent} s: {state['events'][-1]['what']}"
    )
    same = inside("cat /proc/sys/kernel/random/boot_id") == started and inside("cat /run/precious") == "precious"
    require(same, "the guest carried on without a reboot, with its memory intact")
    require(any(name.startswith("crash-default-") for name in timelines._names()), "the crash was kept for study")
    guardian.release("default")

    timelines.checkpoint("default", "good")
    inside("touch /run/broken-by-this")
    timelines.checkpoint("default", "bad")
    found = timelines.when_broken("default", shell("test ! -e /run/broken-by-this"), 60)
    require(found["first_broken"] == "bad", f"the moment it broke was found: {json.dumps(found['tried'])}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--boot-timeout", type=int, default=360)
    parser.add_argument("--report", type=Path, default=ROOT / "build/timeline-acceptance.json")
    args = parser.parse_args()
    if (os.cpu_count() or 1) < 3:
        raise SystemExit("This test runs three single-CPU guests at once and needs at least 3 host CPUs")
    # Unix socket paths are short, so keep the working directory short too.
    with tempfile.TemporaryDirectory(prefix="tl-", dir="/var/tmp" if os.path.isdir("/var/tmp") else None) as work:
        source = VMManager(Path(work) / "vms", Path(work) / "disk.qcow2")
        timelines = Timelines(VMFleet(source))
        try:
            report = run(timelines, args.boot_timeout)
            check_self_healing(timelines)
        except BaseException:
            print(source.serial_tail()["log"][-4000:], source.log_tail()["log"][-2000:], file=sys.stderr)
            raise
        finally:
            for item in timelines.fleet.list_instances()["instances"]:
                manager = timelines.fleet.get(item["id"])
                manager._locked_call(timelines._quit, manager)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2) + "\n")
    print("PASS: live trial, promotion and rewind")


if __name__ == "__main__":
    main()
