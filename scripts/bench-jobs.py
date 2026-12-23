#!/usr/bin/env python3
"""Measure the job queue on this machine: submission, claim and completion latency, and total throughput."""

import argparse
import json
import multiprocessing
import os
import platform
import sqlite3
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from aether.jobs import JobStore


def percentiles(samples):
    ordered = sorted(samples)
    pick = lambda share: round(ordered[min(len(ordered) - 1, int(share * len(ordered)))] * 1000, 3)  # noqa: E731
    return {"p50_ms": pick(0.5), "p95_ms": pick(0.95), "p99_ms": pick(0.99), "max_ms": pick(1)}


def timed(call, samples):
    started = time.perf_counter()
    result = call()
    samples.append(time.perf_counter() - started)
    return result


def drain(path, output):
    store, claims, completions = JobStore(path), [], []
    while job := timed(store.claim, claims):
        timed(lambda job=job: store.complete(job["id"], job["lease_token"], {"ok": True}), completions)
    output.put((claims[:-1], completions))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jobs", type=int, default=900, help="up to the active job limit")
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--folder", help="where to put the test database; defaults to the temporary folder")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(dir=args.folder) as folder:
        store, submissions, output = JobStore(Path(folder) / "jobs.sqlite3"), [], multiprocessing.Queue()
        for _ in range(args.jobs):
            timed(lambda: store.submit("host_snapshot"), submissions)
        workers = [multiprocessing.Process(target=drain, args=(store.path, output)) for _ in range(args.workers)]
        started = time.perf_counter()
        for worker in workers:
            worker.start()
        measured = [output.get() for _ in workers]
        elapsed = time.perf_counter() - started
        for worker in workers:
            worker.join()
        if store.stats()["counts"] != {"completed": args.jobs}:
            raise SystemExit("FAIL: some jobs were lost or repeated")
    report = {
        "environment": {
            "machine": platform.machine(),
            "cpus": os.cpu_count(),
            "python": platform.python_version(),
            "sqlite": sqlite3.sqlite_version,
        },
        "workload": {"jobs": args.jobs, "worker_processes": args.workers, "durability": "WAL, synchronous=FULL"},
        "submit": percentiles(submissions),
        "claim": percentiles([value for claims, _ in measured for value in claims]),
        "complete": percentiles([value for _, done in measured for value in done]),
        "claim_and_complete_per_second": round(args.jobs / elapsed, 1),
    }
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
