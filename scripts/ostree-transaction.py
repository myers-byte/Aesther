#!/usr/bin/env python3
"""Fail-closed transactional OSTree staging and rollback helper.

The helper never reboots the host. It records the booted deployment before
staging, verifies the new deployment appears in OSTree's deployment list, and
can stage the previous booted checksum as an explicit rollback.
"""
import argparse
import fcntl
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

STATE = Path(os.environ.get("AETHER_OSTREE_TRANSACTION_STATE",
                           "/var/lib/aether/ostree-transaction.json"))
TOKEN = re.compile(r"^[A-Za-z0-9_.+/-]{1,256}$")


class TransactionError(RuntimeError):
    pass


def run(*args):
    try:
        result = subprocess.run(args, check=True, text=True,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except FileNotFoundError as exc:
        raise TransactionError("required command is missing: " + args[0]) from exc
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or exc.stdout or "").strip()[-2000:]
        raise TransactionError("{} failed: {}".format(args[0], detail)) from exc
    return result.stdout


def deployments():
    raw = run("ostree", "admin", "status", "--json")
    try:
        value = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise TransactionError("ostree admin status returned invalid JSON") from exc
    if isinstance(value, dict):
        value = value.get("deployments")
    if not isinstance(value, list) or not value:
        raise TransactionError("OSTree status contains no deployment list")
    for item in value:
        if not isinstance(item, dict) or not isinstance(item.get("checksum"), str):
            raise TransactionError("OSTree status contains an invalid deployment")
    booted = [item for item in value if item.get("booted") is True]
    if len(booted) != 1:
        raise TransactionError("expected exactly one booted OSTree deployment")
    return value, booted[0]


def write_state(value):
    STATE.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".ostree-transaction-", dir=str(STATE.parent))
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(value, stream, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, STATE)
    finally:
        try:
            os.unlink(name)
        except FileNotFoundError:
            pass


def read_state():
    try:
        value = json.loads(STATE.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise TransactionError("no recorded OSTree transaction exists")
    except (OSError, json.JSONDecodeError) as exc:
        raise TransactionError("OSTree transaction state is unreadable") from exc
    if not isinstance(value, dict) or not all(
        isinstance(value.get(key), str) and value[key]
        for key in ("previous_checksum", "target", "staged_checksum")
    ):
        raise TransactionError("OSTree transaction state is invalid")
    return value


def stage(remote, ref):
    if os.geteuid() != 0:
        raise TransactionError("stage requires root")
    if not TOKEN.fullmatch(remote) or not TOKEN.fullmatch(ref):
        raise TransactionError("remote/ref contains unsupported characters")
    lock_path = STATE.with_suffix(".lock")
    lock_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with lock_path.open("a+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        existing = read_state() if STATE.exists() else None
        if existing is not None and existing.get("status") not in (
            "rolled_back_before_reboot", "rollback_staged"
        ):
            raise TransactionError(
                "an OSTree transaction is still active; inspect status or rollback it first"
            )
        before, booted = deployments()
        previous = booted["checksum"]
        if existing is not None:
            if previous != existing["previous_checksum"]:
                raise TransactionError(
                    "rollback is not complete on the booted deployment; refusing a new update"
                )
            if existing.get("status") == "rollback_staged":
                existing["status"] = "rollback_completed"
                write_state(existing)
        run("ostree", "pull", remote, ref)
        target_checksum = run("ostree", "rev-parse", remote + ":" + ref).strip()
        if not re.fullmatch(r"[0-9a-f]{64}", target_checksum):
            raise TransactionError("OSTree ref did not resolve to a valid 64-character checksum")
        if target_checksum == previous:
            raise TransactionError("requested OSTree target is already the booted deployment")
        if any(item.get("checksum") == target_checksum and item.get("booted") is not True
               for item in before):
            raise TransactionError("requested OSTree target already exists as a non-booted deployment")
        run("ostree", "admin", "deploy", remote + ":" + ref)
        after, current = deployments()
        if current["checksum"] != previous:
            raise TransactionError("booted deployment changed during staging; refusing to record transaction")
        staged = next((item["checksum"] for item in after
                       if item.get("checksum") == target_checksum
                       and item.get("booted") is not True), None)
        if staged is None:
            raise TransactionError("OSTree did not expose the requested target checksum as a staged deployment")
        write_state({"previous_checksum": previous, "target": remote + ":" + ref,
                     "staged_checksum": staged, "status": "staged"})
        print(json.dumps({"status": "staged", "previous": previous,
                          "target": remote + ":" + ref, "staged": staged}, sort_keys=True))


def rollback():
    if os.geteuid() != 0:
        raise TransactionError("rollback requires root")
    lock_path = STATE.with_suffix(".lock")
    lock_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with lock_path.open("a+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        transaction = read_state()
        current_list, current_booted = deployments()
        booted_checksum = current_booted["checksum"]
        if booted_checksum == transaction["previous_checksum"]:
            staged_indices = [str(index) for index, item in enumerate(current_list)
                              if item.get("checksum") == transaction["staged_checksum"]
                              and item.get("booted") is not True]
            if not staged_indices:
                raise TransactionError("staged update is absent; refusing rollback mutation")
            run("ostree", "admin", "undeploy", staged_indices[0])
            after, verified_booted = deployments()
            if verified_booted["checksum"] != transaction["previous_checksum"]:
                raise TransactionError("booted deployment changed during rollback")
            if any(item.get("checksum") == transaction["staged_checksum"]
                   and item.get("booted") is not True for item in after):
                raise TransactionError("staged update remains after undeploy")
            transaction["status"] = "rolled_back_before_reboot"
            write_state(transaction)
            print(json.dumps({"status": transaction["status"],
                              "booted": transaction["previous_checksum"]}, sort_keys=True))
            return
        if booted_checksum == transaction["staged_checksum"]:
            run("ostree", "admin", "deploy", transaction["previous_checksum"])
            after, verified_booted = deployments()
            if verified_booted["checksum"] != transaction["staged_checksum"]:
                raise TransactionError("booted deployment changed unexpectedly during rollback staging")
            if not any(item.get("checksum") == transaction["previous_checksum"]
                       and item.get("booted") is not True for item in after):
                raise TransactionError("previous deployment was not staged for next boot")
            transaction["status"] = "rollback_staged"
            write_state(transaction)
            print(json.dumps({"status": "rollback_staged",
                              "next_boot": transaction["previous_checksum"]}, sort_keys=True))
            return
        raise TransactionError("booted deployment matches neither recorded version; refusing rollback")


def status():
    value, booted = deployments()
    try:
        transaction = read_state()
    except TransactionError:
        transaction = None
    print(json.dumps({"booted": booted["checksum"],
                      "deployments": value, "transaction": transaction},
                     sort_keys=True))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    stage_parser = sub.add_parser("stage")
    stage_parser.add_argument("remote")
    stage_parser.add_argument("ref")
    sub.add_parser("rollback")
    sub.add_parser("status")
    args = parser.parse_args()
    try:
        if args.command == "stage":
            stage(args.remote, args.ref)
        elif args.command == "rollback":
            rollback()
        else:
            status()
    except TransactionError as exc:
        print("ostree-transaction: " + str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
