#!/usr/bin/env python3
"""Boot the Buildroot image under QEMU TCG and verify its AETHER control plane assets."""

import argparse
import json
import shutil
import socket
import subprocess
import tempfile
import time
from pathlib import Path

ROOTFS_ASSETS = (
    "/usr/bin/aether-control",
    "/usr/bin/qemu-ga",
    "/etc/systemd/system/qemu-guest-agent.service",
    "/etc/systemd/system/multi-user.target.wants/qemu-guest-agent.service",
    "/usr/share/aether/ui/index.html",
    "/usr/share/aether/ui/app.js",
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
            text=True,
            capture_output=True,
            check=False,
        )
        if result.returncode != 0 or "Inode:" not in result.stdout:
            missing.append(asset)
    if missing:
        raise SystemExit("AetherOS rootfs is missing required assets: " + ", ".join(missing))
    print("PASS: rootfs contains the AETHER service, dashboard and STOCHASTICA entrypoint.")
    return True


def _read_qga_response(client, timeout=10):
    """Read one QGA response while safely ignoring its connection greeting."""
    deadline = time.monotonic() + timeout
    buffer = b""
    while time.monotonic() < deadline:
        if b"\n" in buffer:
            line, buffer = buffer.split(b"\n", 1)
            if not line.strip():
                continue
            response = json.loads(line.decode("utf-8"))
            if isinstance(response, dict) and ("return" in response or "error" in response):
                return response
            continue
        client.settimeout(max(0.1, deadline - time.monotonic()))
        chunk = client.recv(65536)
        if not chunk:
            raise RuntimeError("guest-agent closed the channel")
        buffer += chunk
        if len(buffer) > 1024 * 1024:
            raise RuntimeError("guest-agent response exceeded 1 MiB")
    raise TimeoutError("timed out waiting for QGA response")


def qga_request(socket_path, command, arguments=None, timeout=5):
    payload = {"execute": command}
    if arguments is not None:
        payload["arguments"] = arguments
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.settimeout(timeout)
        client.connect(str(socket_path))
        client.sendall(json.dumps(payload).encode("utf-8") + b"\r\n")
        response = _read_qga_response(client, timeout=timeout)
    if "error" in response or "return" not in response:
        raise RuntimeError("guest-agent rejected " + command + ": " + str(response))
    return response["return"]


def wait_for_guest_agent(socket_path, timeout):
    """Require a real QGA ping and guest-info response from the booted image."""
    deadline = time.monotonic() + max(10, min(int(timeout), 180))
    last_error = "guest-agent socket has not appeared"
    while time.monotonic() < deadline:
        try:
            qga_request(socket_path, "guest-ping", timeout=5)
            info = qga_request(socket_path, "guest-info", timeout=5)
            if not isinstance(info, dict) or not isinstance(info.get("version"), str):
                raise RuntimeError("guest-info response did not include a version")
            return info
        except (OSError, ValueError, RuntimeError, TimeoutError) as error:
            last_error = str(error)
            time.sleep(0.5)
    raise TimeoutError("QEMU Guest Agent handshake failed: " + last_error)


def verify_control_api(socket_path, timeout=60):
    """Probe the live AETHER HTTP health endpoint from inside the guest via QGA."""
    command = (
        "import socket; s = socket.create_connection(('127.0.0.1', 8787), timeout=4); "
        "s.sendall(b'GET /api/health HTTP/1.0\\r\\nHost: 127.0.0.1\\r\\nConnection: close\\r\\n\\r\\n'); "
        "data = s.recv(4096); s.close(); "
        "assert b' 200 ' in data.split(b'\\r\\n', 1)[0], data"
    )
    result = qga_request(
        socket_path,
        "guest-exec",
        {
            "path": "/usr/bin/python3",
            "arg": ["-c", command],
            "capture-output": True,
        },
    )
    pid = result.get("pid") if isinstance(result, dict) else None
    if not isinstance(pid, int):
        raise RuntimeError("guest-exec did not return a process identifier")
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        status = qga_request(socket_path, "guest-exec-status", {"pid": pid})
        if status.get("exited") is True:
            if status.get("exitcode") != 0:
                raise RuntimeError("AETHER API health probe failed: " + str(status.get("err-data", "")))
            return
        time.sleep(0.5)
    raise TimeoutError("AETHER API health probe did not finish")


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
            qemu,
            "-name",
            "aether-buildroot-boot-test",
            "-machine",
            "q35",
            "-accel",
            "tcg",
            "-cpu",
            "max",
            "-m",
            "1024",
            "-smp",
            "2",
            "-kernel",
            str(kernel.resolve()),
            "-append",
            "root=/dev/vda rootwait rw console=ttyS0,115200n8 earlycon=uart,io,0x3f8,115200 loglevel=4 module_blacklist=kvm,kvm_intel,kvm_amd modprobe.blacklist=kvm,kvm_intel,kvm_amd",
            "-drive",
            f"file={rootfs.resolve()},if=virtio,format=raw",
            "-chardev",
            f"socket,path={agent_socket},server=on,wait=off,id=qga0",
            "-device",
            "virtio-serial-pci",
            "-device",
            "virtserialport,chardev=qga0,name=org.qemu.guest_agent.0",
            "-nic",
            "none",
            "-display",
            "none",
            "-serial",
            f"file:{log}",
            "-monitor",
            "none",
            "-no-reboot",
        ]
        with qemu_log.open("w", encoding="utf-8") as diagnostics:
            process = subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=diagnostics,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
        deadline = time.monotonic() + max(30, min(args.timeout, 600))
        last_error = "guest-agent socket has not appeared"
        try:
            while time.monotonic() < deadline and process.poll() is None:
                try:
                    guest_info = wait_for_guest_agent(agent_socket, min(15, args.timeout))
                    verify_control_api(agent_socket, timeout=min(60, args.timeout))
                    print(
                        "PASS: Buildroot kernel booted; QGA guest-ping/guest-info and the in-guest AETHER HTTP health probe succeeded (version {}).".format(
                            guest_info["version"]
                        )
                    )
                    break
                except (OSError, ValueError, RuntimeError, TimeoutError) as error:
                    last_error = str(error)
                    time.sleep(1)
            else:
                tail = log.read_text(errors="replace")[-12000:] if log.exists() else "(no serial output)"
                qemu_tail = (
                    qemu_log.read_text(errors="replace")[-12000:] if qemu_log.exists() else "(no QEMU diagnostics)"
                )
                raise SystemExit(
                    f"AetherOS TCG boot/service acceptance failed (QEMU exit status: {process.poll()}).\n"
                    f"Last QGA error: {last_error}\nQEMU diagnostic tail:\n{qemu_tail}\nGuest serial log tail:\n{tail}"
                )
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
