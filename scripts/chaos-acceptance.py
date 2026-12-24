#!/usr/bin/env python3
"""Break a running control plane in every way we can think of, and check that it notices and recovers.

Starts the real service with a real guest, then kills, fills, corrupts and tampers. Needs QEMU; KVM is optional.
"""

import json
import os
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT / "src"))

from aether.client import ApiError, Client  # noqa: E402

PORT, TOKEN = 18791, "chaos"
FOLDER = Path(tempfile.mkdtemp(prefix="chaos-", dir="/var/tmp"))
DATA = FOLDER / "data"


def ok(text):
    print("ok:", text, flush=True)


def fail(text):
    raise SystemExit("FAIL: " + text)


def until(what, check, seconds=60):
    limit = time.monotonic() + seconds
    while time.monotonic() < limit:
        try:
            value = check()
        except (ApiError, OSError):
            value = None
        if value:
            return value
        time.sleep(0.3)
    fail(f"timed out waiting for {what}")


class Service:
    """The real service in its own process, so that it can be killed."""

    def __init__(self):
        self.client = Client(f"http://127.0.0.1:{PORT}", TOKEN)
        self.process = None

    def start(self, **extra):
        environment = {
            **os.environ,
            "PYTHONPATH": str(ROOT / "src"),
            "AETHER_DATA_DIR": str(DATA),
            "AETHER_API_PORT": str(PORT),
            "AETHER_OPERATOR_TOKEN": TOKEN,
            "AETHER_DISK": str(FOLDER / "guest.qcow2"),
            "AETHER_VM_HOST_MEMORY_RESERVE_MIB": "256",
            **extra,
        }
        with (FOLDER / "service.log").open("ab") as log:
            self.process = subprocess.Popen(
                [sys.executable, "-m", "aether.api"], env=environment, stdout=log, stderr=log, start_new_session=True
            )
        until("the service", lambda: self.client.get("/api/health"))
        return self.client

    def kill(self):
        self.process.kill()
        self.process.wait()


def refused(call, words):
    try:
        call()
    except ApiError as error:
        if words not in str(error):
            fail(f"expected {words!r}, got: {error}")
        return
    fail(f"this was allowed: {words}")


def main(service):
    client = service.start()
    client.post("/api/vm/disk", size_gib=4)

    # 1. The hypervisor dies.
    client.guest("default", "start", memory_mib=512, cpus=1)
    first = client.get("/api/vms/default")["pid"]
    os.kill(first, signal.SIGKILL)
    until("the dead guest to be noticed", lambda: client.get("/api/vms/default")["status"] == "stopped")
    client.guest("default", "start", memory_mib=512, cpus=1)
    ok("a killed guest is noticed and can be started again")

    # 2. The control plane dies; the guest must not.
    pid = client.get("/api/vms/default")["pid"]
    service.kill()
    os.kill(pid, 0)
    client = service.start()
    found = client.get("/api/vms/default")
    if (found["status"], found["pid"]) != ("running", pid):
        fail(f"the guest was lost: {found}")
    ok("the guest outlives a killed control plane, which finds it again")

    # 3. The control plane dies while a job runs.
    before = client.get("/api/ledger")
    jobs = [client.post("/api/jobs", kind="queue_backup")["id"] for _ in range(12)]
    service.kill()
    client = service.start()
    for job in jobs:
        state = until(
            "a job", lambda job=job: (j := client.get(f"/api/jobs/{job}"))["status"] == "completed" and j, 180
        )
        ends = [item for item in state.get("history", state.get("events", [])) if item.get("event") == "completed"]
        if len(ends) > 1:
            fail(f"a job finished twice: {state}")
    ok("12 jobs cut off by a crash each finished exactly once")

    # 4. History survives, and cannot be rewritten quietly.
    client.post("/api/ledger/verify", head=before)
    client.guest("default", "policy", policy={"max_cpus": 1})
    kept = client.get("/api/ledger")
    service.kill()
    copy = FOLDER / "ledger-copy"
    shutil.copytree(DATA, copy, ignore=lambda folder, names: [n for n in names if not n.startswith("ledger")])
    with sqlite3.connect(DATA / "ledger.sqlite3") as db:
        db.execute("DELETE FROM entries WHERE event = 'policy_set'")
    client = service.start()
    refused(lambda: client.post("/api/ledger/verify", head=kept), "")
    ok("a deleted ledger entry is noticed")
    refused(lambda: client.guest("default", "resume"), "changed outside AETHER")
    ok("and the policy it recorded can no longer be trusted, so the guest is held")
    service.kill()
    for name in ("ledger.sqlite3", "ledger.sqlite3-wal", "ledger.sqlite3-shm"):
        (DATA / name).unlink(missing_ok=True)
        if (copy / name).exists():
            shutil.copy2(copy / name, DATA / name)
    client = service.start()

    # 5. A policy file edited behind AETHER's back.
    policies = DATA / "vms/instances/policies.json"
    good = policies.read_text()
    policies.write_text(json.dumps({"default": {"max_cpus": 64}}))
    until("the guest to be paused", lambda: client.get("/api/vms/default")["status"] == "paused")
    refused(lambda: client.guest("default", "start", memory_mib=512, cpus=1), "changed outside AETHER")
    policies.write_text(good)
    client.guest("default", "resume")
    ok("a running guest whose policy was edited is paused, and resumes once it is right")

    # 6. The disk fills up while a checkpoint is written.
    if os.geteuid() == 0:
        checkpoints = DATA / "vms/checkpoints"
        subprocess.run(["mount", "-t", "tmpfs", "-o", "size=20m", "tmpfs", str(checkpoints)], check=True)
        try:
            refused(lambda: client.guest("default", "checkpoint", name="toobig"), "")
            if any(item.name == "toobig" for item in checkpoints.iterdir()):
                fail("a partial checkpoint was kept")
            if client.get("/api/vms/default")["status"] != "running":
                fail("the guest was left stopped")
        finally:
            subprocess.run(["umount", str(checkpoints)], check=True)
        ok("a checkpoint that does not fit is refused, leaves nothing behind and the guest runs on")

    # 7. The guest's process stops answering.
    pid = client.get("/api/vms/default")["pid"]
    os.kill(pid, signal.SIGSTOP)
    started = time.monotonic()
    refused(lambda: client.guest("default", "set-memory", memory_mib=300), "")
    if time.monotonic() - started > 30:
        fail("a frozen guest froze its caller")
    client.get("/api/health")
    os.kill(pid, signal.SIGCONT)
    until(
        "the thawed guest",
        lambda: client.get("/api/vms/default/inspect")["qmp"]["observations"]["query-status"]["running"],
    )
    ok("a frozen guest does not freeze the control plane, and works again when it thaws")

    # 8. The job database is damaged.
    client.guest("default", "stop")
    service.kill()
    database = DATA / "jobs.sqlite3"
    data = bytearray(database.read_bytes())
    data[100:4096] = os.urandom(3996)
    database.write_bytes(data)
    for extra in ("-wal", "-shm"):
        Path(str(database) + extra).unlink(missing_ok=True)
    log = subprocess.run(
        [sys.executable, "-m", "aether.api"],
        env={**os.environ, "PYTHONPATH": str(ROOT / "src"), "AETHER_DATA_DIR": str(DATA), "AETHER_API_PORT": str(PORT)},
        capture_output=True,
        text=True,
        timeout=60,
    )
    if log.returncode == 0:
        fail("the service started on a damaged database")
    backup = max((DATA / "backups").glob("jobs-*"), key=lambda item: item.stat().st_mtime)
    done = subprocess.run(
        [sys.executable, "-m", "aether.cli", "restore", str(backup)],
        env={**os.environ, "PYTHONPATH": str(ROOT / "src"), "AETHER_DATA_DIR": str(DATA), "AETHER_API_PORT": str(PORT)},
        capture_output=True,
        text=True,
    )
    if done.returncode:
        fail("restoring failed: " + done.stderr)
    client = service.start()
    client.run_job("queue_backup", timeout=60)
    ok("a damaged job database stops the service from starting, and a backup brings it back")
    service.process.terminate()
    if service.process.wait(timeout=60) != 0:
        fail("it did not stop cleanly")
    ok("it stops cleanly when asked")
    shutil.rmtree(FOLDER)
    print("PASS")


service = Service()
try:
    main(service)
except BaseException:
    if service.process and service.process.poll() is None:
        service.kill()
    subprocess.run(["pkill", "-9", "-f", str(DATA / "vms")], check=False)
    log = FOLDER / "service.log"
    if log.exists():
        lines = [line for line in log.read_text(errors="replace").splitlines() if "HTTP/1.1" not in line]
        print("\n".join(lines[-40:]), file=sys.stderr)
    for log in sorted((DATA / "vms").rglob("default.log")):
        print(f"--- {log.name}\n{log.read_text(errors='replace')[-1500:]}", file=sys.stderr)
    raise
