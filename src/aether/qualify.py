"""Test the real computer AETHER is running on, and write a signed report of what happened.

Every check ends as pass, fail or absent. "absent" means the hardware or permission is not
there; it is never counted as a pass. The same command runs on Intel and AMD computers, ARM64
computers and in Termux on a phone.
"""

import base64
import concurrent.futures
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from . import __version__, noise
from .config import DATA_DIR
from .guest_arch import guest_arch

REPO = Path(__file__).resolve().parents[2]
SCHEMA = "aether.host-report.v1"


class Absent(Exception):
    """The computer does not have, or does not offer, what a check needs."""


def _read(path):
    try:
        return Path(path).read_text().strip("\0\n ")
    except OSError:
        return ""


def _work(cpu):
    """The same sum on one chosen core. Runs in its own process."""
    try:
        os.sched_setaffinity(0, {cpu})
    except (AttributeError, OSError):
        return cpu, None, 0
    begun = time.perf_counter()
    digest = b"aether"
    for _ in range(200_000):
        digest = hashlib.sha256(digest).digest()
    value = 1
    for step in range(200_000):
        value = (value * 6364136223846793005 + step) % 2**64
    return cpu, digest.hex() + format(value, "x"), round(time.perf_counter() - begun, 3)


def processor():
    available = getattr(os, "sched_getaffinity", lambda _: range(os.cpu_count() or 1))(0)
    with concurrent.futures.ProcessPoolExecutor(max_workers=1) as pool:
        found = [item for item in pool.map(_work, sorted(available)) if item[1]]
    if not found:
        raise Absent("this system does not let a program choose its processor")
    expected = max({item[1] for item in found}, key=[item[1] for item in found].count)
    wrong = [cpu for cpu, answer, _ in found if answer != expected]
    if wrong:
        raise RuntimeError(f"cores {wrong} gave a different answer")
    return f"{len(found)} cores agree", {"seconds_by_core": {str(cpu): spent for cpu, _, spent in found}}


def storage():
    with tempfile.NamedTemporaryFile(dir=DATA_DIR) as file:
        content = os.urandom(1 << 20) * 64
        begun = time.perf_counter()
        file.write(content)
        file.flush()
        os.fsync(file.fileno())
        spent = time.perf_counter() - begun
        if hasattr(os, "posix_fadvise"):  # forget the copy in memory, so this really reads the disk
            os.posix_fadvise(file.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)
        file.seek(0)
        if hashlib.sha256(file.read()).digest() != hashlib.sha256(content).digest():
            raise RuntimeError("the disk returned different data")
        delays = []
        for _ in range(20):
            file.write(b"x")
            file.flush()
            begun = time.perf_counter()
            os.fsync(file.fileno())
            delays.append(time.perf_counter() - begun)
    facts = {"mebibytes_per_second": round(64 / spent), "sync_ms_worst": round(max(delays) * 1000, 2)}
    return f"64 MiB written and read back at {facts['mebibytes_per_second']} MiB/s", facts


def physical_noise():
    found = noise.gather()
    if not found["healthy"]:
        raise RuntimeError(found["problem"])
    return f"{found['bits_per_sample']} bits per sample from processor timing, not certified", found


def virtualisation():
    if not os.path.exists("/dev/kvm"):
        raise Absent("no /dev/kvm; guests are emulated and slower")
    if not os.access("/dev/kvm", os.R_OK | os.W_OK):
        raise Absent("/dev/kvm exists, but this user may not open it")
    arch = guest_arch()
    command = [arch.qemu() or "missing", "-accel", "kvm", "-machine", "none", "-display", "none", "-monitor", "stdio"]
    done = subprocess.run(command, input="quit\n", capture_output=True, text=True, timeout=30)
    if done.returncode:
        raise RuntimeError(done.stderr.strip()[-200:])
    return "KVM opened by QEMU", {}


def security_chip():
    chips = sorted(Path("/sys/class/tpm").glob("tpm*"))
    if not chips:
        raise Absent("no TPM")
    version = _read(chips[0] / "tpm_version_major")
    facts = {"version": version, "description": _read(chips[0] / "device/description")}
    if version != "2":
        raise RuntimeError("the TPM is older than 2.0")
    if not os.access("/dev/tpmrm0", os.R_OK | os.W_OK):
        raise Absent("a TPM 2.0 is present; run with sudo to test it")
    from . import attestation

    nonce = os.urandom(32)
    attestation.verify(attestation.quote(nonce), nonce)
    return "TPM 2.0 signed this computer's boot record", facts


def energy():
    """Real energy counters: Intel and AMD processors report joules, laptops and phones report battery power."""

    def counters():
        return {
            _read(item / "name"): int(_read(item / "energy_uj"))
            for item in Path("/sys/class/powercap").glob("*-rapl:?")
            if _read(item / "energy_uj")
        }

    before = counters()
    if before:
        begun = time.monotonic()
        time.sleep(3)
        rest = time.monotonic() - begun
        middle = counters()
        begun = time.monotonic()
        with concurrent.futures.ProcessPoolExecutor() as pool:
            list(pool.map(_work, range(os.cpu_count() or 1)))
        spent = time.monotonic() - begun
        after = counters()
        watts = {
            name: {
                "rest_watts": round((middle[name] - before[name]) / 1e6 / rest, 2),
                "work_watts": round((after[name] - middle[name]) / 1e6 / spent, 2),
            }
            for name in before
        }
        first = next(iter(watts.values()))
        return f"{first['rest_watts']} W at rest, {first['work_watts']} W working", watts
    for item in Path("/sys/class/power_supply").glob("*"):
        amps, volts = _read(item / "current_now"), _read(item / "voltage_now")
        if amps.lstrip("-").isdigit() and volts.isdigit() and int(volts):
            watts = abs(int(amps)) * int(volts) / 1e12
            return f"{watts:.2f} W through the battery", {"battery": item.name, "status": _read(item / "status")}
    if shutil.which("termux-battery-status"):
        state = json.loads(subprocess.run(["termux-battery-status"], capture_output=True, timeout=20).stdout or b"{}")
        if state.get("current"):
            return f"{state['current'] / 1000:.0f} mA through the battery", state
    raise Absent("no energy counter can be read; on a computer, try sudo")


def _script(name, *arguments, timeout):
    path = REPO / name
    if not path.exists():
        raise Absent("run this from a copy of the repository to include it")
    done = subprocess.run([sys.executable, str(path), *arguments], capture_output=True, text=True, timeout=timeout)
    lines = [line for line in (done.stdout + done.stderr).splitlines() if line.startswith(("ok:", "PASS", "FAIL"))]
    if done.returncode:
        raise RuntimeError((lines or [done.stderr.strip()[-300:]])[-1])
    return lines


def guest():
    """Boot AetherOS, then branch, promote and rewind it while it runs."""
    arch = guest_arch()
    if not arch.qemu():
        raise Absent("QEMU is not installed")
    kernel, rootfs = os.environ.get("AETHER_KERNEL", ""), os.environ.get("AETHER_ROOTFS", "")
    if not (os.path.exists(kernel) and os.path.exists(rootfs)):
        raise Absent("the AetherOS image is not installed")
    if (os.cpu_count() or 1) < 3:
        raise Absent("it runs three guests at once and needs at least 3 processors")
    begun = time.monotonic()
    lines = _script("scripts/timeline-acceptance.py", "--boot-timeout", "1800", timeout=7200)
    return f"{len(lines)} live checks passed", {"seconds": round(time.monotonic() - begun), "checks": lines}


def _own_kernel(name, *arguments, setting):
    """Start one of AETHER's own ARM64 kernels in QEMU and return what it printed."""
    qemu = shutil.which("qemu-system-aarch64")
    built = REPO / "microkernel/target/aarch64-unknown-none-softfloat/release" / name
    image = Path(os.environ.get(setting) or built)
    if not qemu or not image.is_file():
        raise Absent(f"needs qemu-system-aarch64 and {name}")
    command = [qemu, "-nographic", "-cpu", "cortex-a57", "-kernel", str(image), *arguments]
    done = subprocess.run(command, capture_output=True, text=True, timeout=900, stdin=subprocess.DEVNULL)
    lines = done.stdout.splitlines()
    if not lines or not lines[-1].startswith("PASS"):
        raise RuntimeError(f"it did not pass: {(lines or [done.stderr.strip()[-200:]])[-1]}")
    return lines


def microkernel():
    """The microkernel with a disk, a network and a random device; it crashes each driver on purpose."""
    with tempfile.TemporaryDirectory() as folder:
        disk = Path(folder) / "disk"
        disk.write_bytes(b"AETHER01".ljust(1 << 20, b"\0"))
        lines = _own_kernel(
            "aether-mk-kernel",
            *("-machine", "virt,gic-version=2", "-m", "128", "-global", "virtio-mmio.force-legacy=false"),
            *("-drive", f"file={disk},if=none,id=d,format=raw"),
            *("-device", "virtio-blk-device,drive=d,bus=virtio-mmio-bus.0"),
            *("-netdev", "user,id=n,restrict=on", "-device", "virtio-net-device,netdev=n,bus=virtio-mmio-bus.8"),
            *("-device", "virtio-rng-device,bus=virtio-mmio-bus.16"),
            setting="AETHER_MICROKERNEL",
        )
    healed = sum("driver crashed and was restarted" in line for line in lines)
    if healed != 4:
        raise RuntimeError(f"only {healed} of 4 drivers recovered")
    return (
        f"{sum(line.startswith('ok:') for line in lines)} of its own checks passed; 4 drivers crashed and recovered",
        {"output": lines},
    )


def hypervisor():
    """Lattice, with real Linux inside when the AetherOS kernel is installed."""
    arguments = ["-nic", "none", "-machine", "virt,virtualization=on,gic-version=2", "-m", "1024"]
    built = REPO / "microkernel/target/aarch64-unknown-none-softfloat/release/aether-lattice-guest"
    guest_program = Path(os.environ.get("AETHER_LATTICE_GUEST") or built)
    kernel = Path(os.environ.get("AETHER_KERNEL", ""))
    with tempfile.TemporaryDirectory() as folder:
        linux = kernel.is_file() and guest_program.is_file() and guest_arch().name == "aarch64"
        if linux:
            bundle = Path(folder) / "bundle"
            pack = [sys.executable, REPO / "microkernel/lattice/bundle.py", kernel, guest_program, bundle]
            subprocess.run([str(item) for item in pack], check=True, capture_output=True, timeout=120)
            arguments += ["-device", f"loader,file={bundle},addr=0x48000000,force-raw=on"]
        lines = _own_kernel("aether-lattice", *arguments, setting="AETHER_LATTICE")
    forks = [line for line in lines if " forked into " in line]
    found = f"Linux ran and was forked {len(forks)} times" if forks else "hostile machines were contained"
    return found, {"output": lines}


CHECKS = {
    "processor": processor,
    "storage": storage,
    "noise": physical_noise,
    "energy": energy,
    "virtualisation": virtualisation,
    "security chip": security_chip,
    "microkernel": microkernel,
    "hypervisor": hypervisor,
    "guest": guest,
}


def machine():
    """What this computer says it is, on x86_64, ARM64 boards and phones."""
    name = " ".join(filter(None, (_read("/sys/class/dmi/id/sys_vendor"), _read("/sys/class/dmi/id/product_name"))))
    name = name or _read("/proc/device-tree/model")
    if shutil.which("getprop"):  # Android
        facts = [subprocess.run(["getprop", key], capture_output=True, text=True).stdout.strip()
                 for key in ("ro.product.manufacturer", "ro.product.model")]  # fmt: skip
        name = " ".join(facts)
    chip = next(
        (line.split(":", 1)[1].strip() for line in _read("/proc/cpuinfo").splitlines()
         if line.lower().startswith(("model name", "hardware"))), "",
    )  # fmt: skip
    return {
        "name": name or "unknown",
        "processor": chip or platform.machine(),
        "arch": platform.machine(),
        "cores": os.cpu_count(),
        "kernel": platform.release(),
        "virtual": "hypervisor" in _read("/proc/cpuinfo"),
    }


def run(skip=(), report=print):
    results = []
    for name, check in CHECKS.items():
        if name in skip:
            continue
        begun = time.monotonic()
        try:
            summary, facts = check()
            state = "pass"
        except Absent as missing:
            state, summary, facts = "absent", str(missing), {}
        except Exception as error:  # one broken part must not hide the others
            state, summary, facts = "fail", f"{type(error).__name__}: {error}"[:400], {}
        results.append({"name": name, "state": state, "summary": summary, "facts": facts,
                        "seconds": round(time.monotonic() - begun, 1)})  # fmt: skip
        report(f"{state:<7} {name}: {summary}")
    return {
        "schema": SCHEMA,
        "version": __version__,
        "made": int(time.time()),
        "machine": machine(),
        "results": results,
    }


def sign(report):
    """Sign with this machine's own certificate, so later reports can be tied to the same computer."""
    from .federation import Federation

    node = Federation(DATA_DIR / "node")
    body = json.dumps(report, sort_keys=True)
    certificate = node.identity()
    done = subprocess.run(
        ["openssl", "dgst", "-sha256", "-sign", str(node.key)], input=body.encode(), capture_output=True, check=True
    )
    return {"report": body, "certificate": certificate, "signature": base64.b64encode(done.stdout).decode()}


def verify(path):
    """Check either kind of report: one made here, or one made by the phone app."""
    from . import device_report

    file = json.loads(Path(path).read_text())
    if "certificates" in file or json.loads(file["report"]).get("schema") != SCHEMA:
        return device_report.verify(path)
    with tempfile.TemporaryDirectory() as name:
        folder = Path(name)
        (folder / "certificate").write_text(file["certificate"])
        (folder / "signature").write_bytes(base64.b64decode(file["signature"]))
        key = subprocess.run(
            ["openssl", "x509", "-in", str(folder / "certificate"), "-noout", "-pubkey"], capture_output=True
        )
        (folder / "key").write_bytes(key.stdout)
        done = subprocess.run(
            ["openssl", "dgst", "-sha256", "-verify", str(folder / "key"), "-signature", str(folder / "signature")],
            input=file["report"].encode(),
            capture_output=True,
        )
    if done.returncode:
        raise device_report.ReportError("the signature does not match the report")
    der = base64.b64decode("".join(file["certificate"].split("-----")[2].split()))
    return {"signed_by_machine": hashlib.sha256(der).hexdigest(), "report": json.loads(file["report"])}


def main(args):
    if args.action == "verify":
        print(json.dumps(verify(args.file), indent=2))
        return 0
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    report = run(skip=("microkernel", "hypervisor", "guest") if args.quick else ())
    target = Path(args.out or f"aether-report-{int(time.time())}.json")
    target.write_text(json.dumps(sign(report)))
    print(f"Report saved to {target}")
    return int(any(item["state"] == "fail" for item in report["results"]))
