#!/usr/bin/env python3
"""Run a real Kubernetes API server and use the operator on it: make, change, protect and delete things.

Needs the kube-apiserver, etcd and kubectl of a release, in KUBEBUILDER_ASSETS or downloaded for this run.
"""

import json
import os
import socket
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from aether.client import Client  # noqa: E402
from aether.kube_operator import Cluster, Operator  # noqa: E402

RELEASE = os.environ.get("KUBERNETES", "1.35.0")
TOKEN, NAMESPACE, GROUP = "kubernetes-check", "aether-system", "aether.myers-byte.github.io"
running = []


def free_port():
    with socket.create_server(("127.0.0.1", 0)) as free:
        return free.getsockname()[1]


def start(name, folder, *command, env=None):
    log = (folder / f"{name}.log").open("wb")
    process = subprocess.Popen(list(map(str, command)), stdout=log, stderr=log, env=env, cwd=folder)
    running.append(process)
    return process


def until(what, look, seconds=90):
    end, last = time.monotonic() + seconds, None
    while time.monotonic() < end:
        try:
            last = look()
            if last:
                return last
        except Exception as error:
            last = error
        time.sleep(0.3)
    raise SystemExit(f"FAIL: {what}: {last}")


def binaries(folder):
    if os.environ.get("KUBEBUILDER_ASSETS"):
        return Path(os.environ["KUBEBUILDER_ASSETS"])
    name = f"envtest-v{RELEASE}-linux-amd64.tar.gz"
    url = f"https://github.com/kubernetes-sigs/controller-tools/releases/download/envtest-v{RELEASE}/{name}"
    urllib.request.urlretrieve(url, folder / name)
    with tarfile.open(folder / name) as archive:
        archive.extractall(folder, filter="data")
    return folder / "controller-tools/envtest"


def main(folder):
    tools = binaries(folder)
    etcd, peer, port, web = (free_port() for _ in range(4))
    start(
        "etcd", folder, tools / "etcd", "--data-dir", folder / "etcd",
        "--listen-client-urls", f"http://127.0.0.1:{etcd}", "--advertise-client-urls", f"http://127.0.0.1:{etcd}",
        "--listen-peer-urls", f"http://127.0.0.1:{peer}",
    )  # fmt: skip
    subprocess.run(["openssl", "genrsa", "-out", folder / "sa.key", "2048"], check=True, capture_output=True)
    (folder / "tokens").write_text("admin-token,admin,admin,system:masters\n")
    start(
        "apiserver", folder, tools / "kube-apiserver", f"--etcd-servers=http://127.0.0.1:{etcd}",
        f"--secure-port={port}", "--bind-address=127.0.0.1", f"--cert-dir={folder}", "--authorization-mode=RBAC",
        f"--token-auth-file={folder / 'tokens'}", "--service-account-issuer=https://check",
        f"--service-account-key-file={folder / 'sa.key'}", f"--service-account-signing-key-file={folder / 'sa.key'}",
        "--service-cluster-ip-range=10.0.0.0/24", "--disable-admission-plugins=ServiceAccount",
    )  # fmt: skip
    config = folder / "config"
    kubectl = [tools / "kubectl", "--kubeconfig", config]

    def kube(*arguments, data=None, fails=False):
        done = subprocess.run([*kubectl, *arguments], input=data, capture_output=True, text=True)
        if bool(done.returncode) != fails:
            raise RuntimeError(f"kubectl {' '.join(map(str, arguments))}: {done.stdout}{done.stderr}")
        return done.stdout + (done.stderr if fails else "")

    where = [f"--server=https://127.0.0.1:{port}", f"--certificate-authority={folder / 'apiserver.crt'}"]
    until("the API server's certificate", (folder / "apiserver.crt").exists)
    kube("config", "set-cluster", "c", *where)
    kube("config", "set-credentials", "u", "--token=admin-token")
    kube("config", "set-context", "x", "--cluster=c", "--user=u", f"--namespace={NAMESPACE}")
    kube("config", "use-context", "x")
    until("the API server", lambda: kube("get", "--raw", "/readyz") == "ok")
    print("Kubernetes", json.loads(kube("version", "-o", "json"))["serverVersion"]["gitVersion"])
    kube("create", "namespace", NAMESPACE)
    until("the operator's manifests", lambda: kube("apply", "-k", ROOT / "k8s/operator") or True)
    kube("wait", "--for=condition=Established", "crd", "--all", "--timeout=30s")

    clean = {key: value for key, value in os.environ.items() if not key.startswith("AETHER_")}
    url = f"http://127.0.0.1:{web}"
    settings = {"AETHER_DATA_DIR": str(folder / "data"), "AETHER_API_PORT": str(web), "AETHER_OPERATOR_TOKEN": TOKEN}
    start(
        "aether", folder, sys.executable, "-m", "aether.api", env={**clean, "PYTHONPATH": str(ROOT / "src"), **settings}
    )
    aether = Client(url, TOKEN)
    until("the control plane", lambda: aether.get("/api/health"))
    incoming = folder / "data/images/incoming"
    incoming.mkdir(parents=True)
    subprocess.run(["qemu-img", "create", "-q", "-f", "qcow2", incoming / "empty.qcow2", "1G"], check=True)
    image = aether.run_job("image_import", {"file": "empty.qcow2", "name": "empty"})["image"]

    # Two copies, with exactly the rights of their service account.
    token = kube("create", "token", "aether-operator").strip()
    copies = []
    for number in (1, 2):
        cluster = Cluster(f"https://127.0.0.1:{port}", lambda: token, folder / "apiserver.crt", NAMESPACE)
        copy = Operator(cluster, aether)
        copy.identity = f"copy-{number}"
        copies.append(copy)
        threading.Thread(target=copy.run, kwargs={"every": 3}, daemon=True).start()

    def thing(kind, name, spec):
        meta = {"apiVersion": f"{GROUP}/v1alpha1", "kind": kind, "metadata": {"name": name}}
        return json.dumps({**meta, "spec": spec})

    def why(kind, name):
        found = json.loads(kube("get", kind, name, "-o", "json")).get("status", {}).get("conditions", [{}])[0]
        return found.get("status"), found.get("reason"), found.get("message")

    def ready(kind, name):
        return until(
            f"{kind} {name}",
            lambda: why(kind, name)[0] == "True" or (_ for _ in ()).throw(RuntimeError(why(kind, name))),
        )

    machine = {"image": image, "memoryMib": 512, "cpus": 1, "diskGib": 4, "features": {"private_network": "shop"}}
    kube("create", "secret", "generic", "shop", "--from-literal=password=one")
    kube("apply", "-f", "-", data=thing("Network", "shop", {"rules": ["web may reach db on postgres"]}))
    kube("apply", "-f", "-", data=thing("Machine", "db", machine))
    kube(
        "apply",
        "-f",
        "-",
        data=thing(
            "GuestSecret", "db-password", {"secretKeyRef": {"name": "shop", "key": "password"}, "machines": ["db"]}
        ),
    )
    kube("apply", "-f", "-", data=thing("Checkpoint", "db-fresh", {"machine": "db"}))
    for item in (("network", "shop"), ("machine", "db"), ("guestsecret", "db-password"), ("checkpoint", "db-fresh")):
        ready(*item)
    assert aether.get("/api/vms/db")["status"] == "running"
    assert aether.get("/api/networks")["networks"][0]["rules"] == ["web may reach db on tcp/5432"]
    assert [item["name"] for item in aether.get("/api/timelines")["checkpoints"]] == ["db-fresh"]
    print(kube("get", "aether"))

    # Changes, and changes made behind its back.
    kube("patch", "machine", "db", "--type=merge", "-p", '{"spec":{"memoryMib":768}}')
    until("the larger machine", lambda: aether.get("/api/vms/db")["memory_mib"] == 768)
    ready("machine", "db")
    aether.guest("db", "stop")
    until("the machine to run again", lambda: aether.get("/api/vms/db")["status"] == "running")
    kube("patch", "machine", "db", "--type=merge", "-p", '{"spec":{"running":false}}')
    until("the machine to stop", lambda: aether.get("/api/vms/db")["status"] == "stopped")
    ready("machine", "db")
    aether.post("/api/networks/set", name="shop", rules=[])
    until("the rules to return", lambda: aether.get("/api/networks")["networks"][0]["rules"])
    kube("create", "secret", "generic", "shop", "--from-literal=password=two", "--dry-run=client", "-o", "yaml")
    kube("patch", "secret", "shop", "-p", '{"stringData":{"password":"two"}}')
    until("the new secret", lambda: aether.get("/api/secrets")["secrets"][0]["version"] == 2)

    # What is refused, and by whom.
    refused = kube("apply", "-f", "-", data=thing("Machine", "huge", {**machine, "memoryMib": 32768}), fails=True)
    assert "up to 8192 MiB" in refused, refused
    refused = kube("patch", "machine", "db", "--type=merge", "-p", '{"spec":{"diskGib":9}}', fails=True)
    assert "only be chosen when the machine is made" in refused, refused
    refused = kube("apply", "-f", "-", data=thing("Machine", "none", {}), fails=True)
    assert "either os or image" in refused, refused
    aether.post("/api/vms/create", id="mine")
    kube("apply", "-f", "-", data=thing("Machine", "mine", machine))
    until("the taken name to be noticed", lambda: why("machine", "mine")[1] == "Blocked")
    kube("delete", "machine", "mine", "--timeout=60s")
    assert aether.get("/api/vms/mine"), "a machine it did not make was erased"

    # The copy that works goes away, and the other continues.
    leader = kube("get", "lease", "aether-operator", "-o", "jsonpath={.spec.holderIdentity}")
    next(copy for copy in copies if copy.identity == leader).stop.set()
    until(
        "the other copy",
        lambda: kube("get", "lease", "aether-operator", "-o", "jsonpath={.spec.holderIdentity}") != leader,
    )

    for kind, name in (
        ("checkpoint", "db-fresh"),
        ("guestsecret", "db-password"),
        ("machine", "db"),
        ("network", "shop"),
    ):
        kube("delete", kind, name, "--timeout=60s")
    assert "db" not in {guest["id"] for guest in aether.guests()}
    assert not aether.get("/api/networks")["networks"] and not aether.get("/api/secrets")["secrets"]
    assert not aether.get("/api/timelines")["checkpoints"]
    print("PASS: Kubernetes operator")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as scratch:
        try:
            main(Path(scratch))
        except BaseException:
            for log in sorted(Path(scratch).glob("*.log")):
                print(f"--- {log.name}\n{log.read_text(errors='replace')[-1500:]}")
            raise
        finally:
            for process in reversed(running):
                process.kill()
            for process in running:
                process.wait(30)
