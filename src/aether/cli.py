"""Command line for an installed control plane: ``aether serve | doctor | image | backup | restore``."""

import argparse
import gzip
import hashlib
import os
import shutil
import socket
import sqlite3
import sys
import tempfile
from pathlib import Path
from urllib.request import urlopen

from . import __version__
from .config import API_PORT, DATA_DIR, DB_PATH
from .guest_arch import guest_arch
from .jobs import JobStore, restore_database

MIN_FREE_GIB = 8
RELEASES = "https://github.com/myers-byte/Aesther/releases/latest/download"


def fetch_image():
    """Download the published AetherOS image for this architecture and verify it before use."""
    arch, source = guest_arch(), os.environ.get("AETHER_IMAGE_SOURCE", RELEASES).rstrip("/")
    prefix = "arm64" if arch.name == "aarch64" else arch.name
    folder = arch.download_dir
    folder.mkdir(parents=True, exist_ok=True)

    def download(name, target):
        print(f"Downloading {name}", flush=True)
        with urlopen(f"{source}/{name}", timeout=60) as response, target.open("wb") as stream:
            shutil.copyfileobj(response, stream, 1024 * 1024)

    with tempfile.TemporaryDirectory(dir=folder, prefix=".partial-") as scratch:
        scratch = Path(scratch)
        download("SHA256SUMS", scratch / "SHA256SUMS")
        lines = (line.split() for line in (scratch / "SHA256SUMS").read_text().splitlines())
        sums = {parts[1].lstrip("*"): parts[0] for parts in lines if len(parts) == 2}
        for name, final in ((arch.kernel_name, arch.kernel_name), ("rootfs.ext4.gz", "rootfs.ext4")):
            published = f"aetheros-{prefix}-{name}"
            download(published, scratch / published)
            with (scratch / published).open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != sums.get(published):
                    raise ValueError(f"{published} does not match its published checksum")
            if name.endswith(".gz"):
                with gzip.open(scratch / published) as packed, (scratch / final).open("wb") as stream:
                    shutil.copyfileobj(packed, stream, 1024 * 1024)
            else:
                os.replace(scratch / published, scratch / final)
        # Replace both only after both are verified, so a kernel never runs with the wrong system.
        for final in (arch.kernel_name, "rootfs.ext4"):
            os.replace(scratch / final, folder / final)
    print(f"AetherOS is ready in {folder}")


def doctor():
    """Report what this machine can run. Only problems that stop the control plane fail."""
    checks = []

    def add(level, name, detail):
        checks.append(level)
        print(f"{level:<5} {name}: {detail}")

    add("ok" if sys.version_info >= (3, 11) else "fail", "Python", sys.version.split()[0])
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        writable = os.access(DATA_DIR, os.W_OK)
        free = shutil.disk_usage(DATA_DIR).free / 1024**3
        add("ok" if writable else "fail", "Data folder", f"{DATA_DIR} is {'' if writable else 'not '}writable")
        add(
            "ok" if free >= MIN_FREE_GIB else "warn", "Free disk", f"{free:.1f} GiB; guests need {MIN_FREE_GIB} or more"
        )
    except OSError as error:
        add("fail", "Data folder", str(error))
    qemu = guest_arch().qemu()
    add("ok" if qemu else "warn", "QEMU", qemu or "not installed, so guests cannot start")
    add("ok" if shutil.which("qemu-img") else "warn", "qemu-img", shutil.which("qemu-img") or "not installed")
    if not os.path.exists("/dev/kvm"):
        add("warn", "KVM", "not available; guests run in slower software emulation")
    elif os.access("/dev/kvm", os.R_OK | os.W_OK):
        add("ok", "KVM", "available")
    else:
        add("warn", "KVM", "present, but this account may not use it; add it to the kvm group")
    token = os.environ.get("AETHER_OPERATOR_TOKEN")
    add("ok" if token else "warn", "Operator token", "set" if token else "not set here, so changes are refused")
    return 1 if "fail" in checks else 0


def _running(worker):
    """A crashed worker leaves a recent heartbeat, so on this machine also check its process."""
    host, pid = worker["id"].split(":")[:2]
    return worker["healthy"] and (host != socket.gethostname() or Path(f"/proc/{pid}").exists())


def main(argv=None):
    parser = argparse.ArgumentParser(prog="aether", description="AETHER control plane")
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("serve", help=f"run the control plane on port {API_PORT}")
    commands.add_parser("doctor", help="check what this machine can run")
    commands.add_parser("image", help="download the published AetherOS guest image")
    commands.add_parser("backup", help="back up and verify the job database")
    restore = commands.add_parser("restore", help="replace the job database; stop the service first")
    restore.add_argument("file")
    args = parser.parse_args(argv)
    try:
        if args.command == "serve":
            from .api import main as serve

            serve()
        elif args.command == "doctor":
            return doctor()
        elif args.command == "image":
            fetch_image()
        elif args.command == "backup":
            print(JobStore(DB_PATH).backup()["file"])
        elif args.command == "restore":
            if DB_PATH.exists() and any(map(_running, JobStore(DB_PATH).list_workers())):
                raise ValueError("the control plane is running; stop it first")
            previous = restore_database(args.file, DB_PATH)
            print(f"Restored {DB_PATH}." + (f" The database it replaced is {previous}." if previous else ""))
    except (OSError, ValueError, RuntimeError, sqlite3.Error) as error:
        print(f"aether: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
