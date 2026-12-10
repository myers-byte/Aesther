"""Small local SQLite worker for strictly allowlisted, read-only jobs."""
import argparse
import json
import os
import time
from .host import snapshot
from .jobs import JobStore

def execute(kind):
    host = snapshot()
    if kind == "host_snapshot":
        return host
    if kind == "vm_preflight":
        return {"qemu": host["qemu"], "qemu_img": host["qemu_img"], "kvm_device": host["kvm_device"]}
    if kind == "capacity_estimate":
        return {"cpu_count": host["cpu_count"], "memory_bytes": host["memory_bytes"]}
    raise ValueError("job kind is not allowlisted")

def run(once=False, interval=1.0):
    store = JobStore(os.environ.get("AETHER_JOB_DB", "var/jobs.sqlite3"))
    while True:
        job = store.claim()
        if job:
            try:
                result = execute(job["kind"])
                store.finish(job["id"], result)
                print(json.dumps({"id": job["id"], "status": "completed", "result": result}))
            except Exception as exc:
                store.fail(job["id"], str(exc))
                print(json.dumps({"id": job["id"], "status": "failed", "error": str(exc)}))
        elif once:
            break
        else:
            time.sleep(interval)

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--interval", type=float, default=1.0)
    args = parser.parse_args()
    run(args.once, args.interval)
