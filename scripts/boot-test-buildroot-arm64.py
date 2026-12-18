#!/usr/bin/env python3
"""Boot AetherOS ARM64 under QEMU TCG and verify serial service + QGA."""
import argparse
import json
import shutil
import socket
import subprocess
import tempfile
import time
from pathlib import Path

ASSETS = (
    "/usr/bin/aether-control",
    "/usr/bin/qemu-ga",
    "/etc/systemd/system/qemu-guest-agent.service",
    "/etc/systemd/system/multi-user.target.wants/qemu-guest-agent.service",
    "/usr/share/aether/index.html",
    "/usr/share/aether/stochastica/index.html",
)

def verify_assets(rootfs):
    debugfs = shutil.which("debugfs")
    if not debugfs:
        raise SystemExit("debugfs is required for ARM64 rootfs asset verification")
    missing = []
    for asset in ASSETS:
        result = subprocess.run([debugfs, "-R", "stat " + asset, str(rootfs)],
                                text=True, capture_output=True, check=False)
        if result.returncode or "Inode:" not in result.stdout:
            missing.append(asset)
    if missing:
        raise SystemExit("ARM64 rootfs missing: " + ", ".join(missing))

def _read_qga_response(client, timeout=10):
    """Ignore the QGA greeting and return the next command response."""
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
        client.settimeout(max(.1, deadline - time.monotonic()))
        chunk = client.recv(65536)
        if not chunk:
            raise RuntimeError("QGA closed channel")
        buffer += chunk
        if len(buffer) > 1024 * 1024:
            raise RuntimeError("QGA response exceeded 1 MiB")
    raise TimeoutError("timed out waiting for QGA response")


def wait_qga(path, timeout):
    deadline = time.monotonic() + timeout
    last = "socket unavailable"
    while time.monotonic() < deadline:
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
                client.settimeout(1)
                client.connect(str(path))
                values = []
                for command in ("guest-ping", "guest-info"):
                    client.sendall(json.dumps({"execute": command}).encode() + b"\r\n")
                    response = _read_qga_response(client, timeout=5)
                    if "error" in response or "return" not in response:
                        raise RuntimeError("QGA rejected " + command + ": " + str(response))
                    values.append(response["return"])
                if not isinstance(values[1], dict) or not isinstance(values[1].get("version"), str):
                    raise RuntimeError("guest-info lacks version")
                return values[1]
        except (OSError, ValueError, RuntimeError, TimeoutError) as error:
            last = str(error)
            time.sleep(.5)
    raise TimeoutError("ARM64 QGA handshake failed: " + last)

def qga_request(path, command, arguments=None, timeout=5):
    payload = {"execute": command}
    if arguments is not None:
        payload["arguments"] = arguments
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.settimeout(timeout)
        client.connect(str(path))
        client.sendall(json.dumps(payload).encode("utf-8") + b"\r\n")
        response = _read_qga_response(client, timeout=timeout)
    if "error" in response or "return" not in response:
        raise RuntimeError("QGA rejected " + command + ": " + str(response))
    return response["return"]


def verify_control_api(socket_path, timeout=60):
    """Require a live in-guest HTTP health response, not just a boot banner."""
    command = "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8787/api/health', timeout=4).read()"
    result = qga_request(socket_path, "guest-exec", {
        "path": "/usr/bin/python3",
        "arg": ["-c", command],
        "capture-output": True,
    })
    pid = result.get("pid") if isinstance(result, dict) else None
    if not isinstance(pid, int):
        raise RuntimeError("QGA guest-exec did not return a process identifier")
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        status = qga_request(socket_path, "guest-exec-status", {"pid": pid})
        if status.get("exited") is True:
            if status.get("exitcode") != 0:
                detail = status.get("err-data") or status.get("out-data") or ""
                raise RuntimeError("AETHER API health probe failed: " + str(detail))
            return
        time.sleep(0.5)
    raise TimeoutError("AETHER API health probe did not finish")


def verify_systemd_resolved(socket_path, timeout=60):
    """Require systemd-resolved to be active inside the ARM64 guest."""
    result = qga_request(socket_path, "guest-exec", {
        "path": "/usr/bin/systemctl",
        "arg": ["is-active", "systemd-resolved"],
        "capture-output": True,
    })
    pid = result.get("pid") if isinstance(result, dict) else None
    if not isinstance(pid, int):
        raise RuntimeError("QGA guest-exec did not return a systemd-resolved process identifier")
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        status = qga_request(socket_path, "guest-exec-status", {"pid": pid})
        if status.get("exited") is True:
            if status.get("exitcode") != 0:
                detail = status.get("err-data") or status.get("out-data") or "systemd-resolved is not active"
                raise RuntimeError("systemd-resolved service is not active: " + str(detail))
            return
        time.sleep(0.5)
    raise TimeoutError("systemd-resolved service-state probe did not finish")

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--kernel", default="build/buildroot-arm64/output/images/Image")
    parser.add_argument("--rootfs", default="build/buildroot-arm64/output/images/rootfs.ext4")
    parser.add_argument("--timeout", type=int, default=300)
    args = parser.parse_args()
    kernel, rootfs = Path(args.kernel), Path(args.rootfs)
    if not kernel.is_file() or not rootfs.is_file():
        parser.error("ARM64 Image and rootfs.ext4 are required")
    verify_assets(rootfs)
    qemu = shutil.which("qemu-system-aarch64")
    if not qemu:
        parser.error("qemu-system-aarch64 is required")
    with tempfile.TemporaryDirectory(prefix="aether-arm64-boot-") as temp:
        log, qga = Path(temp)/"serial.log", Path(temp)/"qga.sock"
        cmd = [
            qemu, "-name", "aether-arm64-boot-test", "-machine", "virt",
            "-accel", "tcg", "-cpu", "cortex-a55", "-m", "1024", "-smp", "2",
            "-kernel", str(kernel.resolve()), "-append",
            "root=/dev/vda rootwait rw console=ttyAMA0 loglevel=4",
            "-drive", "file={0},if=none,id=hd0,format=raw".format(rootfs.resolve()),
            "-device", "virtio-blk-device,drive=hd0",
            "-chardev", "socket,path={0},server=on,wait=off,id=qga0".format(qga),
            "-device", "virtio-serial-device",
            "-device", "virtserialport,chardev=qga0,name=org.qemu.guest_agent.0",
            "-nic", "none", "-display", "none", "-serial", "file:{0}".format(log),
            "-monitor", "none", "-no-reboot",
        ]
        proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.STDOUT, start_new_session=True)
        try:
            deadline = time.monotonic() + max(30, min(args.timeout, 600))
            last_error = "QGA socket has not appeared"
            info = None
            while time.monotonic() < deadline and proc.poll() is None:
                try:
                    info = wait_qga(qga, timeout=min(10, max(2, int(deadline - time.monotonic()))))
                    verify_control_api(qga, timeout=min(args.timeout, 120))
                    verify_systemd_resolved(qga, timeout=min(args.timeout, 60))
                    break
                except (OSError, ValueError, RuntimeError, TimeoutError) as error:
                    last_error = str(error)
                    time.sleep(.5)
            if info is None:
                tail = log.read_text(errors="replace")[-12000:] if log.exists() else "(no serial output)"
                raise SystemExit("AetherOS ARM64 TCG boot/service acceptance failed: " + last_error + ". Serial tail:\\n" + tail)
            print("PASS: ARM64 guest booted; AETHER API health, systemd-resolved, QGA guest-ping and guest-info succeeded (" + info["version"] + ").")
        finally:
            if proc.poll() is None:
                proc.terminate()
                try: proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
