"""Policies a guest must keep, and what each guest uses.

A policy is checked before a guest starts and again every few seconds against the QEMU process that is really
running. Its digest is recorded in the ledger. If the policy file no longer matches, the guest does not start.
A guest that breaks its policy is paused, with the evidence written to the ledger.
"""

import hashlib
import json
import math
import os
import threading
import time
from pathlib import Path

from .guest_features import validate
from .ledger import canonical
from .vm import VMError

TICKS = os.sysconf("SC_CLK_TCK")
RAPL = Path("/sys/class/powercap")
LIMITS = {
    "max_memory_mib": (512, 65536),
    "max_cpus": (1, 64),
    "max_cpu_seconds": (1, 10**9),
    "max_ai_tokens_per_day": (1, 10**8),
}
DENIABLE = frozenset(
    [
        "start",
        "start-aetheros",
        "stop",
        "pause",
        "resume",
        "snapshot",
        "restore",
        "checkpoint",
        "rewind",
        "promote",
        "features",
        "trial",
        "guard",
        "fork",
        "teleport",
        "screen",
        "input",
        "set-memory",
        "add-cpu",
        "grow-disk",
        "limit-disk",
        "cable",
        "interrupt",
        "set-cpu",
        "backup",
    ]
)
PRESETS = {
    "sealed": {
        "require": {"tpm": True, "encrypted_disk": True, "network": "isolated", "shared_folder": False},
        "deny": ["teleport"],
    },
    "offline": {"require": {"network": "isolated", "shared_folder": False}},
    "sandbox": {
        "require": {"network": "isolated", "shared_folder": False, "pci_devices": []},
        "max_memory_mib": 2048,
        "max_cpus": 2,
        "max_cpu_seconds": 3600,
    },
}


class PolicyError(VMError):
    status = 403


def digest(value):
    return "sha256:" + hashlib.sha256(canonical(value)).hexdigest()


def check_policy(policy):
    """Return the policy, or explain what is wrong with it."""
    if isinstance(policy, str):
        if policy not in PRESETS:
            raise ValueError(f"unknown policy; choose from {', '.join(PRESETS)} or write your own")
        policy = PRESETS[policy]
    if not isinstance(policy, dict) or not policy:
        raise ValueError("a policy must be an object with at least one rule")
    unknown = sorted(set(policy) - {"require", "deny", *LIMITS})
    if unknown:
        raise ValueError("unknown rule: " + ", ".join(unknown))
    if "require" in policy:
        validate(policy["require"])
    if "deny" in policy:
        deny = policy["deny"]
        if not isinstance(deny, list) or not all(isinstance(item, str) and item in DENIABLE for item in deny):
            raise ValueError("deny must list actions from: " + ", ".join(sorted(DENIABLE)))
    for name, (low, high) in LIMITS.items():
        if name in policy and (type(policy[name]) is not int or not low <= policy[name] <= high):
            raise ValueError(f"{name} must be a whole number from {low} to {high}")
    return policy


def observed(command):
    """What a running QEMU command line really provides."""
    text = "\0".join(command)

    def after(option, usual=""):
        return command[command.index(option) + 1] if option in command else usual

    net = after("-netdev")
    return {
        "tpm": "\0-tpmdev\0" in text,
        "encrypted_disk": "encrypt.format=luks" in text,
        "secure_boot": "property=secure,value=on" in text,
        "network": "isolated" if not net or "restrict=on" in net.split(",") else "nat",
        "shared_folder": "\0-virtfs\0" in text,
        "pci_devices": [item.split("host=")[1] for item in command if item.startswith("vfio-pci,host=")],
        "memory_mib": int(after("-m", "0") or 0),
        "cpus": int(after("-smp", "0").split(",")[0] or 0),
    }


def broken_rules(policy, features, memory_mib, cpus, used_seconds=0.0):
    """The rules this guest breaks, each with what was wanted and what was found."""
    found = []
    for name, wanted in policy.get("require", {}).items():
        if name in features and features[name] != wanted:
            found.append({"rule": name, "wanted": wanted, "found": features[name]})
    for name, value in (("max_memory_mib", memory_mib), ("max_cpus", cpus), ("max_cpu_seconds", used_seconds)):
        if name in policy and value > policy[name]:
            found.append({"rule": name, "wanted": policy[name], "found": round(value, 1)})
    return found


def host_joules(root=RAPL):
    """Energy the processor packages have used, or ``None`` when this computer does not say or needs root."""
    total, found = 0, False
    for zone in root.glob("intel-rapl:*"):
        if zone.name.count(":") == 1:
            try:
                total += int((zone / "energy_uj").read_text())
                found = True
            except (OSError, ValueError):
                return None
    return total / 1e6 if found else None


class Unusual:
    """Learns a guest's usual load and says when it leaves it. A hint for a person, never proof."""

    def __init__(self, learn=60, sigmas=6.0, decay=0.05):
        self.learn, self.sigmas, self.decay = learn, sigmas, decay
        self.count, self.mean, self.variance = 0, 0.0, 0.0

    def see(self, value):
        away = value - self.mean
        # A floor, so that a guest that is always idle is not reported for its first small task.
        strange = self.count >= self.learn and abs(away) > self.sigmas * max(math.sqrt(self.variance), 0.05)
        weight = max(self.decay, 1 / (self.count + 1))
        self.mean += weight * away
        self.variance = (1 - weight) * (self.variance + weight * away * away)
        self.count += 1
        return strange


class Warden:
    def __init__(self, fleet, ledger, branch_source=lambda vm_id: None, clock=time.time, proc="/proc", rapl=RAPL):
        self.fleet, self.ledger, self.branch_source, self.clock = fleet, ledger, branch_source, clock
        self.proc, self.rapl = Path(proc), rapl
        self.policies, self.usage = fleet.root / "policies.json", fleet.root / "usage.json"
        self._lock, self._stop, self._thread = threading.RLock(), threading.Event(), None
        self.watchers = []  # called with the running guests after each look
        self._last, self._energy, self._usual, self._busy = {}, None, {}, None

    @staticmethod
    def _load(path):
        try:
            return json.loads(path.read_text())
        except FileNotFoundError:
            return {}

    @staticmethod
    def _save(path, value):
        partial = path.with_suffix(".tmp")
        partial.write_text(json.dumps(value, indent=2) + "\n")
        os.replace(partial, path)

    # --- policies -----------------------------------------------------------------

    def set_policy(self, vm_id, policy, confirmation=""):
        self.fleet.get(vm_id)
        with self._lock:
            saved = self._load(self.policies)
            if policy is None:
                if vm_id not in saved:
                    raise ValueError("that guest has no policy")
                if confirmation != "REMOVE:" + vm_id:
                    raise ValueError(f"confirm with REMOVE:{vm_id}")
                del saved[vm_id]
                mark = None
            else:
                saved[vm_id] = check_policy(policy)
                mark = digest(saved[vm_id])
            # The ledger first: a policy that is in force but not recorded would stop the guest from starting.
            self.ledger.append("authenticated_operator", "policy_set", f"guest:{vm_id}", {"digest": mark})
            self._save(self.policies, saved)
        return {"id": vm_id, "policy": saved.get(vm_id), "digest": mark}

    def policy(self, vm_id):
        """This guest's policy, or its original's if it is a branch. Fails if it was changed outside AETHER."""
        owner = vm_id
        with self._lock:
            saved = self._load(self.policies)
            seen = set()
            while owner not in saved and owner not in seen:
                seen.add(owner)
                owner = self.branch_source(owner) or owner
            records = self.ledger.entries(guest=owner, event="policy_set", limit=1)
        recorded = records[-1]["details"]["digest"] if records else None
        policy = saved.get(owner)
        if (digest(policy) if policy is not None else None) != recorded:
            raise PolicyError(f"the policy of {owner} was changed outside AETHER; set it again to accept it")
        return policy

    def limit(self, vm_id, name):
        return (self.policy(vm_id) or {}).get(name)

    def allow(self, vm_id, action):
        """Refuse an action the policy forbids, and resuming a guest that would only be paused again."""
        policy = self.policy(vm_id)
        if policy and action == "resume":
            state = self.fleet.get(vm_id).status()
            self.allow_start(vm_id, state.get("memory_mib", 0), state.get("cpus", 0))
        if policy and action in policy.get("deny", ()):
            self.ledger.append("warden", "action_refused", f"guest:{vm_id}", {"action": action})
            raise PolicyError(f"the policy of {vm_id} does not allow {action}")

    def allow_start(self, vm_id, memory_mib, cpus):
        policy = self.policy(vm_id)
        if not policy:
            return
        features = self.fleet.get(vm_id).features().load()
        broken = broken_rules(policy, features, memory_mib, cpus, self.used(vm_id)["cpu_seconds"])
        if broken:
            self.ledger.append("warden", "start_refused", f"guest:{vm_id}", {"broken": broken})
            raise PolicyError(
                f"{vm_id} does not meet its policy: "
                + "; ".join(f"{item['rule']} must be {item['wanted']}, not {item['found']}" for item in broken)
            )

    def _inspect(self, vm_id, manager, state):
        """Compare a running guest with its policy, and pause it if it breaks one."""
        policy = None
        try:
            policy = self.policy(vm_id)
            if not policy:
                return
            seen = observed((self.proc / str(state["pid"]) / "cmdline").read_bytes().decode().split("\0"))
            broken = broken_rules(policy, seen, seen["memory_mib"], seen["cpus"], self.used(vm_id)["cpu_seconds"])
        except PolicyError as error:
            broken = [{"rule": "policy", "wanted": "the recorded policy", "found": str(error)}]
        if broken:
            manager.pause()
            details = {"broken": broken, "policy": digest(policy) if policy else None}
            self.ledger.append("warden", "guest_paused", f"guest:{vm_id}", details)

    # --- usage --------------------------------------------------------------------

    def used(self, vm_id):
        usual = {"cpu_seconds": 0.0, "joules": 0.0, "since": self.clock()}
        return {**usual, **self._load(self.usage).get(vm_id, {})}

    def overview(self):
        """Usage per guest. Energy is the guest's share of what the processor measured, by processor time."""
        grams = os.environ.get("AETHER_CARBON_G_PER_KWH")
        guests = {}
        for vm_id, record in self._load(self.usage).items():
            measured = record.get("energy_measured", False)
            guests[vm_id] = {**record, "joules": round(record["joules"], 1) if measured else None}
            guests[vm_id]["cpu_seconds"] = round(record["cpu_seconds"], 1)
            if measured and grams:
                guests[vm_id]["grams_co2"] = round(record["joules"] / 3.6e6 * float(grams), 4)
        policies = self._load(self.policies)
        return {"guests": guests, "policies": policies, "presets": PRESETS, "energy_source": self._source()}

    def _source(self):
        return "processor energy counters" if host_joules(self.rapl) is not None else "not available on this computer"

    def _host_busy(self):
        """Seconds the whole computer's processors have worked. Android does not tell."""
        if not os.access(self.proc / "stat", os.R_OK):
            return None
        numbers = [int(item) for item in (self.proc / "stat").read_text().split("\n", 1)[0].split()[1:9]]
        return (sum(numbers) - numbers[3] - numbers[4]) / TICKS

    def _measure(self, running):
        now, busy, energy = self.clock(), self._host_busy(), host_joules(self.rapl)
        worked = max(1e-9, busy - self._busy) if None not in (busy, self._busy) else None
        spent = energy - self._energy if None not in (energy, self._energy) and energy >= self._energy else None
        records, events = self._load(self.usage), []
        for vm_id, state in running.items():
            fields = (self.proc / str(state["pid"]) / "stat").read_text().rsplit(")", 1)[1].split()
            total, mark = (int(fields[11]) + int(fields[12])) / TICKS, (state["pid"], state["proc_start_ticks"])
            before = self._last.get(vm_id)
            record = records.setdefault(
                vm_id, {"cpu_seconds": 0.0, "joules": 0.0, "since": now, "energy_measured": False}
            )
            if before and before[0] == mark:
                used, seconds = max(0.0, total - before[1]), now - before[2]
                record["cpu_seconds"] += used
                if spent is not None and worked:
                    record["joules"] += spent * min(1.0, used / worked)
                    record["energy_measured"] = True
                load = used / seconds if seconds > 0 else 0.0
                record["load"] = round(load, 3)
                if self._usual.setdefault(vm_id, Unusual()).see(load):
                    events.append((vm_id, load))
            self._last[vm_id] = (mark, total, now)
        for vm_id in set(self._last) - set(running):
            del self._last[vm_id]
        self._busy, self._energy = busy, energy
        self._save(self.usage, records)
        for vm_id, load in events:
            details = {"load": round(load, 2), "usual": round(self._usual[vm_id].mean, 2)}
            self.ledger.append("warden", "unusual_load", f"guest:{vm_id}", details)

    def tick(self):
        with self._lock:
            running = {}
            for item in self.fleet.list_instances()["instances"]:
                if item["status"] == "running":
                    state = self.fleet.get(item["id"]).status()
                    if state.get("status") == "running":
                        running[item["id"]] = state
            try:
                self._measure(running)
            except (OSError, ValueError, IndexError) as error:
                print(f"aether-warden: usage: {error}", flush=True)  # a guest may exit while it is being read
            for watcher in self.watchers:
                try:
                    watcher(running)
                except Exception as error:  # one that fails must not blind the others
                    print(f"aether-warden: {type(error).__name__}: {error}", flush=True)
            for vm_id, state in running.items():
                try:
                    self._inspect(vm_id, self.fleet.get(vm_id), state)
                except (OSError, VMError, ValueError, IndexError) as error:
                    print(f"aether-warden: {vm_id}: {error}", flush=True)

    def close_books(self):
        """Write each guest's totals to the ledger, so a bill can be checked against it later."""
        for vm_id, record in self._load(self.usage).items():
            self.ledger.append("warden", "usage", f"guest:{vm_id}", {k: record[k] for k in ("cpu_seconds", "joules")})

    def start(self, seconds=5, books_every_s=3600):
        def loop():
            closed = time.monotonic()
            while not self._stop.wait(seconds):
                try:
                    self.tick()
                    if time.monotonic() - closed >= books_every_s:
                        closed = time.monotonic()
                        self.close_books()
                except Exception as error:  # watching must outlive any single surprise
                    print(f"aether-warden: {type(error).__name__}: {error}", flush=True)

        self._thread = threading.Thread(target=loop, name="warden", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=30)
