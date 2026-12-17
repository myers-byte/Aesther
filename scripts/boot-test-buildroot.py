#!/usr/bin/env python3
"""Boot the Buildroot userspace with a TCG-compatible kernel and verify AETHER/QGA."""
import argparse
import json
import socket
import shutil
import subprocess
import tempfile
import time
from pathlib import Path


ROOTFS_ASSETS = (
    "/usr/bin/aether-control",
    "/usr/bin/qemu-ga",
    "/etc/systemd/system/qemu-guest-agent.service",
    "/etc/systemd/system/multi-user.target.wants/qemu-guest-agent.service",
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


def wait_for_guest_agent(socket_path, timeout):
    """Require a real QGA ping and guest-info response from the booted image."""
    deadline = time.monotonic() + max(10, min(int(timeout), 180))
    last_error = "guest-agent socket has not appeared"
    while time.monotonic() < deadline:
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
                client.settimeout(1.0)
                client.connect(str(socket_path))
                responses = []
                for command in ("guest-ping", "guest-info"):
                    client.sendall(json.dumps({"execute": command}).encode("utf-8") + b"\r\n")
                    buffer = b""
                    while b"\n" not in buffer:
                        chunk = client.recv(65536)
                        if not chunk:
                            raise RuntimeError("guest-agent closed the channel")
                        buffer += chunk
                        if len(buffer) > 1024 * 1024:
                            raise RuntimeError("guest-agent response exceeded 1 MiB")
                    response = json.loads(buffer.splitlines()[0].decode("utf-8"))
                    if not isinstance(response, dict) or "error" in response or "return" not in response:
                        raise RuntimeError("guest-agent rejected " + command + ": " + str(response))
                    responses.append(response["return"])
                info = responses[1]
                if not isinstance(info, dict) or not isinstance(info.get("version"), str):
                    raise RuntimeError("guest-info response did not include a version")
                return info
        except (OSError, ValueError, RuntimeError) as error:
            last_error = str(error)
            time.sleep(0.5)
    raise TimeoutError("QEMU Guest Agent handshake failed: " + last_error)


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
        agent_socket = Path(temp) / "qga.sock"
        cmd = [
            qemu, "-name", "aether-buildroot-boot-test", "-machine", "q35",
            # TCG cannot expose invariant TSC to the guest. This harness must
            # Keep software boot acceptance separate from physical KVM/RT qualification.
            # receive the separate non-RT, KVM-disabled CI kernel; the production
            # PREEMPT_RT/KVM kernel is preserved and qualified on real KVM hosts.
            "-accel", "tcg", "-cpu", "max", "-m", "1024", "-smp", "2", "-kernel",
            str(kernel.resolve()), "-append",
            "root=/dev/vda rootwait rw console=ttyS0,115200n8 earlycon=uart,io,0x3f8,115200 loglevel=4 module_blacklist=kvm,kvm_intel,kvm_amd modprobe.blacklist=kvm,kvm_intel,kvm_amd",
            "-drive", "file={0},if=virtio,format=raw".format(rootfs.resolve()),
            "-chardev", "socket,path={0},server=on,wait=off,id=qga0".format(agent_socket),
            "-device", "virtio-serial-pci", "-device", "virtserialport,chardev=qga0,name=org.qemu.guest_agent.0",
            "-nic", "none", "-display", "none", "-serial", "file:{0}".format(log),
            "-monitor", "none", "-no-reboot",
        ]
        # Keep QEMU diagnostics separate from the guest serial stream. A
        # QEMU startup error can otherwise look like a silent guest boot timeout
        # because stderr was discarded and the serial file remains empty.
        with qemu_log.open("w", encoding="utf-8") as diagnostics:
            process = subprocess.Popen(
                cmd, stdin=subprocess.DEVNULL, stdout=diagnostics,
                stderr=subprocess.STDOUT, start_new_session=True,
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
                exit_status = process.poll()
                raise SystemExit(
                    "AetherOS TCG boot/service acceptance failed "
                    "(QEMU exit status: {0}).\nQEMU diagnostic tail:\n{1}\nGuest serial log tail:\n{2}".format(
                        exit_status, qemu_tail, tail
                    )
                )
            guest_info = wait_for_guest_agent(agent_socket, min(args.timeout, 180))
            print("PASS: Buildroot kernel booted, AETHER control service announced its API, and QGA guest-ping/guest-info succeeded (version {0}).".format(guest_info["version"]))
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
