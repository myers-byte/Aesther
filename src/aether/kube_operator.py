"""The Kubernetes operator: AETHER machines, networks, secrets and checkpoints as Kubernetes objects.

It compares what the cluster asks for with what the control plane has, and closes the difference. Each look starts from
the present state, so a missed event or a restart costs nothing. Of several copies, the one holding the lease works.
"""

import base64
import datetime
import hashlib
import json
import os
import signal
import socket
import ssl
import sys
import threading
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen

from .client import ApiError, Client

GROUP, VERSION = "aether.myers-byte.github.io", "v1alpha1"
FINALIZER = f"{GROUP}/erase"
ADOPT = f"{GROUP}/adopt"
KINDS = {
    "Network": "networks",
    "GuestSecret": "guestsecrets",
    "Machine": "machines",
    "Checkpoint": "checkpoints",
}  # in the order they depend on each other
ACCOUNT = Path("/var/run/secrets/kubernetes.io/serviceaccount")
FIELDS = {"memoryMib": "memory_mib", "diskGib": "disk_gib", "sshKey": "ssh_key"}
LEASE_S = 15


class ClusterError(RuntimeError):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


class Cluster:
    """The Kubernetes API, for one namespace."""

    def __init__(self, url, token, ca_file, namespace):
        self.url, self._token, self.namespace = url.rstrip("/"), token, namespace
        self._tls = ssl.create_default_context(cafile=ca_file) if url.startswith("https:") else None

    @classmethod
    def from_pod(cls):
        host, port = os.environ["KUBERNETES_SERVICE_HOST"], os.environ.get("KUBERNETES_SERVICE_PORT", "443")
        host = f"[{host}]" if ":" in host else host
        namespace = os.environ.get("AETHER_NAMESPACE") or (ACCOUNT / "namespace").read_text().strip()
        # The token is replaced while the pod runs, so it is read again for each request.
        return cls(
            f"https://{host}:{port}", lambda: (ACCOUNT / "token").read_text().strip(), ACCOUNT / "ca.crt", namespace
        )

    def open(self, method, path, body=None, kind="application/json", timeout=30):
        headers = {"Authorization": f"Bearer {self._token()}", "Content-Type": kind, "Accept": "application/json"}
        data = None if body is None else json.dumps(body).encode()
        try:
            return urlopen(Request(self.url + path, data, headers, method=method), timeout=timeout, context=self._tls)
        except HTTPError as error:
            raise ClusterError(error.code, error.read(2000).decode(errors="replace")) from None

    def call(self, *arguments, **options):
        with self.open(*arguments, **options) as answer:
            return json.load(answer)

    def path(self, plural, name="", part=""):
        whole = f"/apis/{GROUP}/{VERSION}/namespaces/{self.namespace}/{plural}"
        return whole + (f"/{quote(name)}" if name else "") + (f"/{part}" if part else "")

    def secret(self, name):
        return self.call("GET", f"/api/v1/namespaces/{self.namespace}/secrets/{quote(name)}")

    def patch(self, plural, name, change, part=""):
        return self.call("PATCH", self.path(plural, name, part), change, kind="application/merge-patch+json")


class Waiting(Exception):
    """Nothing is wrong; it is not finished."""

    def __init__(self, reason, message, **status):
        super().__init__(message)
        self.reason, self.status = reason, status


class Blocked(Exception):
    """It needs someone to change something."""


def now():
    return datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def condition(old, ready, reason, message, generation):
    """Kubernetes' usual ``Ready`` condition, whose time moves only when its state does."""
    status = "True" if ready else "False"
    before = next((item for item in old if item["type"] == "Ready"), {})
    at = before.get("lastTransitionTime") if before.get("status") == status else None
    item = {"type": "Ready", "status": status, "reason": reason, "message": message[:1000]}
    return [{**item, "observedGeneration": generation, "lastTransitionTime": at or now()}]


class Operator:
    def __init__(self, cluster, aether, clock=time.monotonic):
        self.cluster, self.aether, self.clock = cluster, aether, clock
        self.wake, self.stop = threading.Event(), threading.Event()
        self.identity = f"{socket.gethostname()}-{os.getpid()}"
        self.looked = 0.0

    # --- one object of each kind ----------------------------------------------

    def _job(self, item, kind, payload):
        """Submit a job for this version of the object once, and follow it."""
        mark = json.dumps([item["metadata"]["uid"], kind, payload], sort_keys=True)
        known = item.get("status", {}).get("job", {})
        mark = hashlib.sha256(mark.encode()).hexdigest()[:32]
        if known.get("for") == mark:
            try:
                job = self.aether.get(f"/api/jobs/{known['id']}")
            except ApiError as error:
                if error.status != 404:
                    raise
                job = None
            if job and job["status"] == "completed":
                return job["result"]
            if job and job["status"] in ("failed", "cancelled"):
                raise Blocked(f"{kind}: {job.get('error') or job['status']}")
            if job:
                raise Waiting("Working", f"{kind} is {job['status']}")
        started = self.aether.post("/api/jobs", kind=kind, payload=payload)
        raise Waiting("Working", f"{kind} has started", job={"id": started["id"], "for": mark})

    def network(self, item):
        name, rules = item["metadata"]["name"], item["spec"].get("rules", [])
        have = {n["name"]: n for n in self.aether.get("/api/networks")["networks"]}.get(name)
        generation = item["metadata"]["generation"]
        if have is None or item.get("status", {}).get("applied") != generation or self._drifted(have, item):
            have = self.aether.post("/api/networks/set", name=name, rules=rules)
        members = [f"{m['id']} {m['address']}" for m in have["members"]]
        return {"subnet": have["subnet"], "rules": have["rules"], "members": members, "applied": generation}

    @staticmethod
    def _drifted(have, item):
        return have["rules"] != item.get("status", {}).get("rules")

    def network_gone(self, item):
        name = item["metadata"]["name"]
        have = {n["name"]: n for n in self.aether.get("/api/networks")["networks"]}.get(name)
        if have and have["members"]:
            raise Waiting("InUse", f"still used by {', '.join(m['id'] for m in have['members'])}")
        if have:
            self.aether.post("/api/networks/remove", name=name, confirmation=f"REMOVE:{name}")

    def guestsecret(self, item):
        name, spec = item["metadata"]["name"], item["spec"]
        source = spec["secretKeyRef"]
        try:
            found = self.cluster.secret(source["name"])
        except ClusterError as error:
            if error.status != 404:
                raise
            raise Blocked(f"there is no Secret {source['name']}") from None
        if source["key"] not in found.get("data", {}):
            raise Blocked(f"the Secret {source['name']} has no key {source['key']}")
        have = {s["name"]: s for s in self.aether.get("/api/secrets")["secrets"]}.get(name)
        guests, version = sorted(set(spec.get("machines", []))), found["metadata"]["resourceVersion"]
        if have is None or item.get("status", {}).get("source") != version:
            value = base64.b64decode(found["data"][source["key"]]).decode()
            have = self.aether.post("/api/secrets/put", name=name, value=value, guests=guests)
        elif have["guests"] != guests:
            have = self.aether.post("/api/secrets/put", name=name, guests=guests)
        return {"version": have["version"], "source": version}

    def guestsecret_gone(self, item):
        if any(s["name"] == item["metadata"]["name"] for s in self.aether.get("/api/secrets")["secrets"]):
            self.aether.post("/api/secrets/delete", name=item["metadata"]["name"])

    def machine(self, item):
        name, spec, status = item["metadata"]["name"], dict(item["spec"]), item.get("status", {})
        running, _ = spec.pop("running", True), spec.pop("deletionPolicy", None)
        wanted = {"name": name, **{FIELDS.get(key, key): value for key, value in spec.items()}}
        guests = {guest["id"]: guest for guest in self.aether.guests()}
        if name in guests and not status.get("owned") and item["metadata"].get("annotations", {}).get(ADOPT) != "true":
            raise Blocked(f"a machine called {name} exists already; annotate this with {ADOPT}=true to take it over")
        if not status.get("owned"):  # written down before anything is made, so that a crash cannot orphan it
            raise Waiting("Starting", "about to make it", owned=True)
        plan = self.aether.post("/api/machines/plan", machine=wanted)
        if plan["blocked"]:
            raise Blocked("; ".join(plan["blocked"]))
        on = guests.get(name, {}).get("status") == "running"
        changes = [step for step in plan["steps"] if step.startswith("change ")]
        if changes and on:
            self.aether.guest(name, "stop")  # sizes and features take effect at a start
            raise Waiting("Changing", "; ".join(changes))
        shown = {"digest": plan["digest"], "image": plan["image"]}
        if name not in guests or changes or (running and not on):
            self._job(item, "machine_up", {"machine": wanted})
            # That job finished, and yet the machine is not as wanted: it stopped later. Start it again.
            if name in guests and running and not on and not changes:
                self.aether.guest(name, "start", memory_mib=plan["spec"]["memory_mib"], cpus=plan["spec"]["cpus"])
        elif on and not running:
            self.aether.guest(name, "stop")
        state = self.aether.get(f"/api/vms/{name}")["status"]
        if (state == "running") != running:
            raise Waiting("Starting" if running else "Stopping", f"it is {state}", **shown)
        return {**shown, "state": state}

    def machine_gone(self, item):
        name = item["metadata"]["name"]
        ours = item.get("status", {}).get("owned") and item["spec"].get("deletionPolicy", "Delete") == "Delete"
        if ours and name in {guest["id"] for guest in self.aether.guests()}:
            self.aether.guest(name, "stop")
            self.aether.guest(name, "erase", confirmation=f"ERASE:{name}")

    def checkpoint(self, item):
        name, machine = item["metadata"]["name"], item["spec"]["machine"]
        have = {c["name"]: c for c in self.aether.get("/api/timelines")["checkpoints"]}.get(name)
        if have is None:
            if item.get("status", {}).get("digest"):
                raise Blocked("this checkpoint was deleted outside Kubernetes, and that moment cannot be saved again")
            if not any(g["id"] == machine and g["status"] == "running" for g in self.aether.guests()):
                raise Waiting("MachineNotRunning", f"{machine} is not running yet")
            self._job(item, "vm_checkpoint", {"vm": machine, "name": name})
            raise Waiting("Working", "looking again")
        if have["source"] != machine:
            raise Blocked(f"a checkpoint called {name} exists already, of {have['source']}")
        return {"digest": have["digest"], "pauseMs": have["pause_ms"]}

    def checkpoint_gone(self, item):
        name = item["metadata"]["name"]
        kept = {c["name"] for c in self.aether.get("/api/timelines")["checkpoints"]}
        if name in kept and item.get("status", {}).get("digest"):
            self.aether.post("/api/timelines/delete", checkpoint=name, confirmation=f"DELETE:{name}")

    # --- every object -------------------------------------------------------------

    def reconcile(self, kind, item):
        plural, meta = KINDS[kind], item["metadata"]
        name, old = meta["name"], item.get("status", {})
        act = getattr(self, kind.lower() + ("_gone" if meta.get("deletionTimestamp") else ""))
        if meta.get("deletionTimestamp"):
            if FINALIZER not in meta.get("finalizers", []):
                return
        elif FINALIZER not in meta.get("finalizers", []):
            # Before anything is made, so that deleting this object cannot leave it behind.
            kept = [*meta.get("finalizers", []), FINALIZER]
            change = {"metadata": {"finalizers": kept, "resourceVersion": meta["resourceVersion"]}}
            item = self.cluster.patch(plural, name, change)
        changes = {}
        try:
            changes = act(item) or {}
            ready = (True, "Ready", "as described")
        except Waiting as wait:
            changes, ready = wait.status, (False, wait.reason, str(wait))
            self.wake_in(2)
        except (Blocked, ApiError) as error:
            ready = (False, "Blocked" if isinstance(error, Blocked) else "Refused", str(error))
        if meta.get("deletionTimestamp") and ready[0]:
            kept = [one for one in meta["finalizers"] if one != FINALIZER]
            self.cluster.patch(plural, name, {"metadata": {"finalizers": kept}})
            return
        shown = condition(old.get("conditions", []), *ready, item["metadata"]["generation"])
        new = {**old, **changes, "conditions": shown, "observedGeneration": item["metadata"]["generation"]}
        if new != old:
            self.cluster.patch(plural, name, {"status": new}, "status")

    def look(self):
        for kind, plural in KINDS.items():
            for item in self.cluster.call("GET", self.cluster.path(plural))["items"]:
                try:
                    self.reconcile(kind, item)
                except ClusterError as error:
                    if error.status not in (404, 409):  # gone, or changed meanwhile: the next look sees it
                        print(f"aether-operator: {kind} {item['metadata']['name']}: {error}", flush=True)
        self.looked = self.clock()

    def wake_in(self, seconds):
        timer = threading.Timer(seconds, self.wake.set)
        timer.daemon = True
        timer.start()

    def _watch(self, plural):
        """Notice changes at once. What changed does not matter; the next look reads everything."""
        while not self.stop.is_set():
            try:
                with self.cluster.open(
                    "GET", self.cluster.path(plural) + "?watch=1&timeoutSeconds=300", timeout=330
                ) as events:
                    for _ in events:
                        self.wake.set()
            except (OSError, ClusterError, ValueError):
                self.stop.wait(5)

    # --- which copy works -----------------------------------------------------------

    def lead(self):
        """Take or renew the lease. Returns whether this copy holds it."""
        path = f"/apis/coordination.k8s.io/v1/namespaces/{self.cluster.namespace}/leases"
        stamp = datetime.datetime.now(datetime.UTC)
        text = stamp.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        mine = {"holderIdentity": self.identity, "leaseDurationSeconds": LEASE_S, "renewTime": text}
        try:
            lease = self.cluster.call("GET", f"{path}/aether-operator")
        except ClusterError as error:
            if error.status != 404:
                raise
            lease = {"apiVersion": "coordination.k8s.io/v1", "kind": "Lease", "metadata": {"name": "aether-operator"}}
            method, path = "POST", path
        else:
            held = lease["spec"]
            renewed = datetime.datetime.fromisoformat(held["renewTime"].replace("Z", "+00:00"))
            if (
                held["holderIdentity"] != self.identity
                and (stamp - renewed).total_seconds() < held["leaseDurationSeconds"]
            ):
                return False
            method, path = "PUT", f"{path}/aether-operator"
        try:
            self.cluster.call(method, path, {**lease, "spec": mine})
        except ClusterError as error:
            if error.status == 409:  # another copy was quicker
                return False
            raise
        return True

    def run(self, every=30):
        for plural in KINDS.values():
            threading.Thread(target=self._watch, args=(plural,), daemon=True, name=f"watch-{plural}").start()
        renewed, leading = 0.0, False
        while not self.stop.is_set():
            try:
                if self.clock() - renewed > LEASE_S / 3:
                    leading, renewed = self.lead(), self.clock()
                if leading and (self.wake.is_set() or self.clock() - self.looked > every):
                    self.wake.clear()
                    self.look()
            except (OSError, ClusterError, ValueError) as error:
                print(f"aether-operator: {type(error).__name__}: {error}", flush=True)
                leading, renewed = False, 0.0  # work only while the lease is certainly ours
                self.stop.wait(5)
            self.wake.wait(1)


def main():
    if not os.environ.get("AETHER_TOKEN"):
        sys.exit("aether-operator: set AETHER_TOKEN to an access key")
    aether = Client(
        os.environ.get("AETHER_URL", "http://127.0.0.1:8787"),
        os.environ["AETHER_TOKEN"],
        ca_file=os.environ.get("AETHER_CA_FILE"),
    )
    operator = Operator(Cluster.from_pod(), aether)
    signal.signal(signal.SIGTERM, lambda *_: (operator.stop.set(), operator.wake.set()))
    print("aether-operator: watching", flush=True)
    operator.run()


if __name__ == "__main__":
    main()
