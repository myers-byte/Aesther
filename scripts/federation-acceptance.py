#!/usr/bin/env python3
"""One of several machines that pair with each other, share work, and check who did it.

Start it on each machine with the same shared folder, which is used only to swap certificates.
"""

import json
import platform
import shutil
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from aether.federation import Federation
from aether.jobs import JobStore
from aether.workers import WAITING_KINDS, JobRunner

JOBS = 5


def until(what, check, seconds=300):
    limit = time.monotonic() + seconds
    while time.monotonic() < limit:
        value = check()
        if value:
            return value
        time.sleep(0.2)
    raise SystemExit(f"FAIL: timed out waiting for {what}")


def main():
    name, address, shared, machines = sys.argv[1], sys.argv[2], Path(sys.argv[3]), int(sys.argv[4])
    folder = Path(tempfile.mkdtemp())
    store = JobStore(folder / "jobs.sqlite3")
    node = Federation(folder / "node", store, name)
    node.start("0.0.0.0", 8790)
    runners = [
        JobRunner(store, poll_seconds=0.1),
        JobRunner(store, poll_seconds=0.1, kinds=WAITING_KINDS, federation=node),
    ]
    for runner in runners:
        runner.start()

    def publish(kind, content):
        part = shared / f"{name}.part"
        part.write_text(json.dumps(content))
        part.rename(shared / f"{name}.{kind}")

    def everyone(kind):
        found = list(shared.glob(f"*.{kind}"))
        return found if len(found) == machines else None

    me = {"address": f"{address}:8790", "certificate": node.identity(), "processor": platform.machine()}
    publish("card", me)
    others = {card.stem: json.loads(card.read_text()) for card in until("the other machines", lambda: everyone("card"))}
    del others[name]
    for other, card in others.items():
        node.add(other, card["address"], card["certificate"])
    publish("paired", True)
    until("everyone to pair", lambda: everyone("paired"))

    for other, card in others.items():
        jobs = [store.submit("remote_job", {"kind": "host_snapshot", "machine": other})["id"] for _ in range(JOBS)]
        for job in jobs:
            done = until("a job", lambda job=job: (s := store.get(job))["status"] in ("completed", "failed") and s)
            if done["status"] != "completed" or done["result"]["machine"] != other:
                raise SystemExit(f"FAIL: {done}")
            if f'"{card["processor"]}"' not in json.dumps(done["result"]):
                raise SystemExit(f"FAIL: {other} did not report {card['processor']}: {done['result']}")
        print(f"ok: {name} ({me['processor']}) had {JOBS} jobs done by {other} ({card['processor']})", flush=True)
    for other in others:
        try:
            node.call(other, "POST", "/node/teleport", {"name": "x"})
        except ValueError as error:
            print(f"ok: {other} refused a machine it had not agreed to receive: {error}", flush=True)
        else:
            raise SystemExit("FAIL: an unrequested machine was accepted")
    publish("done", True)
    until("everyone to finish", lambda: everyone("done"))
    node.stop()
    for runner in runners:
        runner.stop(timeout=5)
    shutil.rmtree(folder)
    print(f"PASS: {name}", flush=True)


main()
