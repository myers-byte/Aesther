"""Command line for an installed control plane: ``aether serve | setup | doctor | image | backup | restore``."""

import argparse
import hashlib
import json
import os
import shutil
import socket
import sqlite3
import sys
import tempfile
from pathlib import Path
from urllib.parse import quote
from urllib.request import urlopen

from . import __version__, hostctl
from .config import API_PORT, DATA_DIR, DB_PATH
from .guest_arch import guest_arch
from .hostctl import HostDevices
from .jobs import JobStore, restore_database
from .ledger import Ledger

MIN_FREE_GIB = 8
RELEASES = "https://github.com/myers-byte/Aesther/releases/latest/download"


def fetch_image():
    """Download the published AetherOS image for this architecture and verify it before use."""
    import gzip  # AetherOS leaves out zlib, and only this command needs it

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


def host_command(args):
    devices = HostDevices()
    if args.action == "list":
        return devices.list()
    if args.action == "mig" and args.gpu is None:
        return hostctl.mig_status()
    if os.geteuid() != 0:
        raise ValueError("this changes the computer's hardware setup; run it with sudo")
    if args.action == "assign":
        return devices.assign(args.address, args.screen, owner="aether")
    if args.action == "release":
        return devices.release(args.address)
    if args.action == "slice":
        return devices.slice(args.address, args.count)
    return hostctl.mig_split(args.gpu, args.profiles)


def _running(worker):
    """A crashed worker leaves a recent heartbeat, so on this machine also check its process."""
    host, pid = worker["id"].split(":")[:2]
    return worker["healthy"] and (host != socket.gethostname() or Path(f"/proc/{pid}").exists())


def node_command(args):
    from .federation import Federation

    federation = Federation(DATA_DIR / "node", name=os.environ.get("AETHER_NODE_NAME"))
    if args.action == "certificate":
        return federation.identity().strip()
    if args.action == "add":
        result = federation.add(args.name, args.address, Path(args.certificate).read_text())
    elif args.action == "remove":
        result = federation.remove(args.name)
    else:
        for name in federation.peers():
            federation.check(name)
        result = federation.overview()["machines"]
    return json.dumps(result, indent=2)


def observe_command(args):
    from . import observe

    if args.command == "watch":
        return observe.watch(args.seconds, args.top)
    if args.command == "latency":
        return observe.latency(args.seconds, args.budget_us)
    # Ask the service, because opening its files as root could change who owns them.
    with urlopen(f"http://127.0.0.1:{API_PORT}/api/vms", timeout=10) as answer:
        guests = json.load(answer)["instances"]
    state = next((item for item in guests if item["id"] == args.guest and item["status"] == "running"), None)
    if state is None:
        raise ValueError("that guest is not running")
    return observe.fence_group(observe.guest_group(args.guest, state["pid"]), args.state == "on")


def service_command(args):
    """Ask the running control plane, which holds the guests."""
    from .client import Client
    from .machine import parse

    aether = Client(f"http://127.0.0.1:{API_PORT}")
    match args.command, args.action:
        case "machine", "plan":
            return aether.post("/api/machines/plan", machine=Path(args.file).read_text())
        case "machine", "up":
            return aether.run_job("machine_up", {"machine": parse(Path(args.file).read_text())})
        case "machine", "draft":
            return aether.post("/api/machines/draft", request=args.request)
        case "os", "list":
            return aether.get("/api/images")
        case "os", "get":
            return aether.run_job("image_fetch", {"os": args.name})
        case "os", "import":
            raw = {"raw": True} if args.raw else {}
            return aether.run_job("image_import", {"file": args.file, "name": args.name, **raw})
        case "ledger", "head":
            return aether.get("/api/ledger")
        case "ledger", "history":
            return aether.get(f"/api/vms/{quote(args.name, safe='')}/history")
        case "ledger", "verify":
            kept = {"head": json.loads(Path(args.head).read_text())} if args.head else {}
            return aether.post("/api/ledger/verify", **kept)


def _service_running():
    if not DB_PATH.exists():
        return False
    try:
        return any(map(_running, JobStore(DB_PATH).list_workers()))
    except (sqlite3.Error, RuntimeError):  # too damaged to say, so see whether anything answers
        with socket.socket() as probe:
            probe.settimeout(2)
            return probe.connect_ex(("127.0.0.1", API_PORT)) == 0


def setup():
    """Show the address that makes the first account, and open it where there is a screen."""
    import webbrowser

    address, code = f"http://127.0.0.1:{API_PORT}/", DATA_DIR / "setup-code"
    try:
        said = code.read_text().strip()
    except PermissionError:
        print("Only the owner of this computer may see it: sudo aether setup", file=sys.stderr)
        return 1
    except FileNotFoundError:
        if (DATA_DIR / "access.sqlite3").exists():
            print(f"There is an account already. Sign in at {address}")
            return 0
        print("AETHER has not run here yet. Start it with: aether serve", file=sys.stderr)
        return 1
    print(f"Open this on this computer to make the first account:\n{address}#setup={said}")
    if sys.stdout.isatty() and (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        webbrowser.open(f"{address}#setup={said}")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="aether", description="AETHER control plane")
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("serve", help=f"run the control plane on port {API_PORT}")
    commands.add_parser("setup", help="show the address that makes the first account")
    commands.add_parser("doctor", help="check what this machine can run")
    commands.add_parser("image", help="download the published AetherOS guest image")
    commands.add_parser("backup", help="back up and verify the job database")
    restore = commands.add_parser("restore", help="replace the job database; stop the service first")
    restore.add_argument("file")
    tests = commands.add_parser("qualify", help="test this computer's real hardware, or check a report")
    doing = tests.add_subparsers(dest="action", required=True)
    testing = doing.add_parser("run", help="test this computer and save a signed report")
    testing.add_argument("--quick", action="store_true", help="skip the kernels and the live guest")
    testing.add_argument("--out", help="where to save the report")
    doing.add_parser("verify", help="check a report from a computer or the phone app").add_argument("file")
    attest = commands.add_parser("attest", help="prove what a machine booted, using its TPM")
    steps = attest.add_subparsers(dest="step", required=True)
    steps.add_parser("challenge", help="print a random nonce")
    for step, text, files in (
        ("quote", "sign this machine's boot measurements; needs root", ()),
        ("enrol", "record a quote from a known good machine as the policy", ("quote",)),
        ("verify", "check a quote against an enrolled policy", ("quote", "policy")),
    ):
        parsed = steps.add_parser(step, help=text)
        parsed.add_argument("--nonce", required=True, help="the challenge, in hexadecimal")
        for name in files:
            parsed.add_argument(name)
    node = commands.add_parser("node", help="pair this machine with others")
    pairing = node.add_subparsers(dest="action", required=True)
    pairing.add_parser("certificate", help="print this machine's certificate, to add on the other machine")
    pairing.add_parser("list", help="show paired machines and whether they answer")
    pair = pairing.add_parser("add", help="trust another machine")
    pair.add_argument("name")
    pair.add_argument("address", help="for example studio.local:8790")
    pair.add_argument("certificate", help="file holding the other machine's certificate")
    pairing.add_parser("remove", help="stop trusting a machine").add_argument("name")
    machine = commands.add_parser("machine", help="make a guest from one small file")
    made = machine.add_subparsers(dest="action", required=True)
    made.add_parser("plan", help="show what would happen; changes nothing").add_argument("file")
    made.add_parser("up", help="create or update the guest and start it").add_argument("file")
    made.add_parser("draft", help="have the local AI write a file from a description").add_argument("request")
    system = commands.add_parser("os", help="operating systems and disk images")
    disks = system.add_subparsers(dest="action", required=True)
    disks.add_parser("list", help="show the systems and the images already here")
    disks.add_parser("get", help="download a system from its publisher and check it").add_argument("name")
    bring = disks.add_parser("import", help="use a disk, disc or OVA from the images/incoming folder")
    bring.add_argument("file")
    bring.add_argument("--name", required=True)
    bring.add_argument("--raw", action="store_true", help="a raw disk without a partition table")
    book = commands.add_parser("ledger", help="the signed history of every guest")
    pages = book.add_subparsers(dest="action", required=True)
    pages.add_parser("head", help="print the signed head; keep a copy on another computer")
    pages.add_parser("history", help="show what happened to a guest").add_argument("name")
    pages.add_parser("verify", help="check it, against a head you kept if given").add_argument("head", nargs="?")
    look = commands.add_parser("watch", help="count what each process asks of the kernel, with eBPF; needs root")
    look.add_argument("--seconds", type=float, default=5)
    look.add_argument("--top", type=int, default=15)
    fence = commands.add_parser("fence", help="cut a running guest off every network, in the kernel; needs root")
    fence.add_argument("guest")
    fence.add_argument("state", choices=("on", "off"))
    delay = commands.add_parser("latency", help="measure how late the kernel wakes real-time tasks; needs root")
    delay.add_argument("--seconds", type=float, default=10)
    delay.add_argument("--budget-us", type=float, help="fail if the worst delay is above this")
    host = commands.add_parser("host", help="give host hardware to guests; changes need root")
    actions = host.add_subparsers(dest="action", required=True)
    actions.add_parser("list", help="show devices that can be given to guests")
    assign = actions.add_parser("assign", help="detach a device from the host for a guest")
    assign.add_argument("address")
    assign.add_argument("--screen", action="store_true", help="allow the GPU that drives this computer's screen")
    actions.add_parser("release", help="give a device back to the host").add_argument("address")
    split = actions.add_parser("slice", help="split an SR-IOV device into virtual functions")
    split.add_argument("address")
    split.add_argument("count", type=int)
    mig = actions.add_parser("mig", help="show or set NVIDIA MIG partitions")
    mig.add_argument("--gpu", type=int)
    mig.add_argument("profiles", nargs="*", help="for example 3g.20gb 3g.20gb; none turns MIG off")
    args = parser.parse_args(argv)
    try:
        if args.command == "serve":
            from .api import main as serve

            serve()
        elif args.command == "setup":
            return setup()
        elif args.command == "doctor":
            return doctor()
        elif args.command == "qualify":
            from . import qualify

            return qualify.main(args)
        elif args.command == "attest":
            from . import attestation

            return attestation.main(args)
        elif args.command in ("machine", "os", "ledger"):
            print(json.dumps(service_command(args), indent=2, ensure_ascii=False))
        elif args.command == "node":
            print(node_command(args))
        elif args.command in ("watch", "fence", "latency"):
            result = observe_command(args)
            print(json.dumps(result, indent=2))
            return int(result.get("microseconds", {}).get("within_budget") is False)
        elif args.command == "host":
            print(json.dumps(host_command(args), indent=2))
        elif args.command == "image":
            fetch_image()
        elif args.command == "backup":
            print(JobStore(DB_PATH, Ledger(DATA_DIR / "ledger.sqlite3")).backup()["file"])
        elif args.command == "restore":
            if _service_running():
                raise ValueError("the control plane is running; stop it first")
            if Path(args.file).name.startswith("ledger-"):
                Ledger(args.file).verify()
                target, table = DATA_DIR / "ledger.sqlite3", "entries"
            else:
                target, table = DB_PATH, "jobs"
            previous = restore_database(args.file, target, table)
            print(f"Restored {target}." + (f" The database it replaced is {previous}." if previous else ""))
    except (OSError, ValueError, RuntimeError, sqlite3.Error) as error:
        print(f"aether: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
