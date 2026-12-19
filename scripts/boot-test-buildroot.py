#!/usr/bin/env python3
"""Boot the Buildroot image under QEMU TCG and verify its AETHER control plane assets."""
import argparse
import shutil
import subprocess
import tempfile
import time
from pathlib import Path


ROOTFS_ASSETS = (
    "/usr/bin/aether-control",
    "/usr/share/aether/index.html",
    "/usr/share/aether/stochastica/index.html",
)


def verify_rootfs_assets(rootfs, required=False):
    debugfs = shutil.which("debugfs")
    if not debugfs:
        if required:
            raise SystemExit("debugfs is required to verify AetherOS rootfs UI assets")
        print("WARN: debugfs unavailable; skipping rootfs asset inspection.")
        return False
    missing = []
    for asset in ROOTFS_ASSETS:
        result = subprocess.run(
            [debugfs, "-R", "stat " + asset, str(rootfs)],
            text=True, capture_output=True, check=False,
        )
        if result.returncode != 0 or "Inode:" not in result.stdout:
            missing.append(asset)
    if missing:
        raise SystemExit("AetherOS rootfs is missing required assets: " + ", ".join(missing))
    print("PASS: rootfs contains the AETHER service, dashboard and STOCHASTICA entrypoint.")
    return True


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("kernel", nargs="?", default="build/buildroot/output/images/bzImage")
    parser.add_argument("rootfs", nargs="?", default="build/buildroot/output/images/rootfs.ext4")
    parser.add_argument("--timeout", type=int, default=180)
    parser.add_argument("--require-assets", action="store_true")
    args = parser.parse_args()
    kernel, rootfs = Path(args.kernel), Path(args.rootfs)
    if not kernel.is_file() or not rootfs.is_file():
        parser.error("kernel and rootfs.ext4 must both exist")
    verify_rootfs_assets(rootfs, required=args.require_assets)
    qemu = shutil.which("qemu-system-x86_64")
    if not qemu:
        parser.error("qemu-system-x86_64 is required for the TCG boot test")
    with tempfile.TemporaryDirectory(prefix="aether-boot-") as temp:
        log = Path(temp) / "serial.log"
        qemu_log = Path(temp) / "qemu.stderr.log"
        cmd = [
            qemu, "-name", "aether-buildroot-boot-test", "-machine", "q35",
            # PREEMPT_RT requires a stable virtual TSC under TCG. Keep KVM guest
            # modules disabled: this is software-emulation acceptance, not KVM.
            "-accel", "tcg", "-cpu", "max,+constant_tsc", "-m", "1024", "-smp", "2", "-kernel",
            str(kernel.resolve()), "-append",
            "root=/dev/vda rootwait rw console=ttyS0,115200n8 earlycon=uart,io,0x3f8,115200 loglevel=4 module_blacklist=kvm,kvm_intel,kvm_amd modprobe.blacklist=kvm,kvm_intel,kvm_amd",
            "-drive", "file={0},if=virtio,format=raw".format(rootfs.resolve()),
            "-nic", "none", "-display", "none", "-serial", "file:{0}".format(log),
            "-monitor", "none", "-no-reboot",
        ]
        with qemu_log.open("w", encoding="utf-8") as qemu_stderr:
            process = subprocess.Popen(
                cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=qemu_stderr, start_new_session=True,
            )
        deadline = time.monotonic() + max(30, min(args.timeout, 600))
        success = False
        try:
            while time.monotonic() < deadline:
                if log.exists() and "AETHER control plane at http://127.0.0.1:8787" in log.read_text(errors="replace"):
                    success = True
                    break
                if process.poll() is not None:
                    break
                time.sleep(.5)
            if not success:
                tail = log.read_text(errors="replace")[-12000:] if log.exists() else "(no serial output)"
                qemu_tail = qemu_log.read_text(errors="replace")[-12000:] if qemu_log.exists() else "(no QEMU diagnostics)"
                raise SystemExit(
                    "AetherOS TCG boot/service acceptance failed.\n"
                    "QEMU diagnostics:\n" + qemu_tail + "\n"
                    "Guest serial log tail:\n" + tail
                )
            print("PASS: Buildroot kernel booted and AETHER control service announced its loopback API.")
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
