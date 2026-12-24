#!/usr/bin/env python3
"""Use real services: locked storage (Versity's S3 gateway), a container registry, and the public vulnerability database."""

import hashlib
import os
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from aether import vulnerabilities
from aether.offsite import Offsite, OffsiteError
from aether.registry_images import Registry, RegistryError

STORAGE = os.environ.get("AETHER_STORAGE", "versity/versitygw:v1.12.0")
REGISTRY = os.environ.get("AETHER_REGISTRY", "registry:2")


def docker(*arguments):
    return subprocess.run(["docker", *arguments], check=True, capture_output=True, text=True).stdout.strip()


def ready(url):
    for _ in range(120):
        try:
            urllib.request.urlopen(url, timeout=2).close()
            return
        except urllib.error.HTTPError:
            return
        except OSError:
            time.sleep(0.5)
    raise SystemExit(f"{url} never answered")


def offsite(folder):
    user, password = "aether-test", "aether-test-secret"
    settings = ["-e", f"ROOT_ACCESS_KEY={user}", "-e", f"ROOT_SECRET_KEY={password}", "--entrypoint", "sh"]
    serve = "mkdir -p /data /versions && exec versitygw --port :9000 posix --versioning-dir /versions /data"
    box = docker("run", "-d", "--rm", "-p", "127.0.0.1:19000:9000", *settings, STORAGE, "-c", serve)
    try:
        ready("http://127.0.0.1:19000/")
        store = Offsite("http://127.0.0.1:19000", "backups", user, password, lock_days=1)
        store._call("PUT", headers={"x-amz-bucket-object-lock-enabled": "true"})
        original = folder / "1-full.qcow2"
        original.write_bytes(os.urandom(70 << 20))  # more than one piece
        sent = store.put(original, "aether/web/1-full.qcow2")
        assert sent["locked_until"], sent
        assert store.list("aether/") and store.list("aether/")[0]["bytes"] == 70 << 20
        store.fetch("aether/web/1-full.qcow2", folder / "back")
        assert (folder / "back").read_bytes() == original.read_bytes()
        version = store._call("HEAD", "aether/web/1-full.qcow2")[1]["x-amz-version-id"]
        try:
            store._call("DELETE", "aether/web/1-full.qcow2", f"versionId={version}")
            raise SystemExit("a locked copy was deleted")
        except OffsiteError as error:
            print("  deleting a locked copy:", error)
        plain = Offsite("http://127.0.0.1:19000", "plain", user, password, lock_days=1)
        plain._call("PUT")
        try:
            plain.put(folder / "back", "x")
            raise SystemExit("a bucket that cannot lock was accepted")
        except OffsiteError as error:
            print("  a bucket without locks:", error)
        try:
            Offsite("http://127.0.0.1:19000", "backups", user, "wrong").list()
            raise SystemExit("a wrong key was accepted")
        except OffsiteError:
            pass
    finally:
        docker("rm", "-f", box)
    print("PASS: off-site storage")


def registry(folder):
    box = docker("run", "-d", "--rm", "-p", "127.0.0.1:19001:5000", REGISTRY)
    try:
        ready("http://127.0.0.1:19001/v2/")
        image = folder / "image"
        image.write_bytes(os.urandom(20 << 20))
        digest = "sha256:" + hashlib.sha256(image.read_bytes()).hexdigest()
        pushed = Registry("127.0.0.1:19001/team/web:1.0").push(image, digest, {"name": "web", "kind": "disk"})
        for name in ("127.0.0.1:19001/team/web:1.0", f"127.0.0.1:19001/team/web@{pushed['manifest']}"):
            pulled = Registry(name).pull(folder / "pulled")
            assert pulled["image"] == digest and (folder / "pulled").read_bytes() == image.read_bytes()
        Registry("127.0.0.1:19001/team/web:1.1").push(image, digest, {"name": "web"})  # nothing to send twice
        try:
            Registry("127.0.0.1:19001/team/none:1").pull(folder / "none")
            raise SystemExit("a missing image was found")
        except RegistryError:
            pass
    finally:
        docker("rm", "-f", box)
    print("PASS: container registry")


def scan():
    """An old Debian has known problems; the program lists them from the public database."""

    def run(argv):
        done = subprocess.run(["docker", "run", "--rm", "debian:12.0", *argv], capture_output=True, text=True)
        return {"exit_code": done.returncode, "output": done.stdout}

    found = vulnerabilities.scan(run)
    print(f"  {found['system']}: {found['vulnerabilities']} known problems in {found['packages']} packages")
    assert found["packages"] > 50 and found["vulnerabilities"] > 20
    print("PASS: vulnerability database")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as scratch:
        offsite(Path(scratch))
        registry(Path(scratch))
    scan()
