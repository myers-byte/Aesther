#!/usr/bin/env python3
"""Headless boot acceptance test for the AetherOS live ISO using QEMU TCG."""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

READY_MARKERS = ("AETHER_DESKTOP_UI_READY",)


def wait_for_guest_agent(socket_path, timeout):
    """Require a real QGA ping and guest-info response from the booted ISO."""
    deadline = time.monotonic() + max(10, min(int(timeout), 180))
    last_error = "guest-agent socket has not appeared"
    while time.monotonic() < deadline:
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
                client.settimeout(1.0)
                client.connect(str(socket_path))
                responses = []
                for command in ("guest-ping", "guest-info"):
                    client.sendall(json.dumps({"execute": command}).encode("utf-8") + b"\\r\\n")
                    buffer = b""
                    while b"\\n" not in buffer:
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
    if len(sys.argv) != 2:
        raise SystemExit("usage: boot-test-iso.py PATH_TO_ISO")
    iso = Path(sys.argv[1]).resolve()
    if not iso.is_file() or iso.stat().st_size < 64 * 1024 * 1024:
        raise SystemExit(f"ISO is missing or implausibly small: {iso}")
    qemu = shutil.which(os.environ.get("AETHER_QEMU", "qemu-system-x86_64"))
    if not qemu:
        raise SystemExit("qemu-system-x86_64 is required")
    timeout = max(60, min(int(os.environ.get("AETHER_BOOT_TIMEOUT", "300")), 900))
    with tempfile.TemporaryDirectory(prefix="aether-iso-boot-") as temp:
        serial_log = Path(temp) / "serial.log"
        agent_socket = Path(temp) / "qga.sock"
        command = [
            qemu,
            "-machine", "q35,accel=tcg",
            "-cpu", "max",
            "-m", "4096",
            "-smp", "2",
            "-cdrom", str(iso),
            "-boot", "order=d",
            "-display", "none",
            "-serial", f"file:{serial_log}",
            "-monitor", "none",
            "-chardev", f"socket,path={agent_socket},server=on,wait=off,id=qga0",
            "-device", "virtio-serial-pci",
            "-device", "virtserialport,chardev=qga0,name=org.qemu.guest_agent.0",
            "-nic", "none",
            "-no-reboot",
        ]
        process = subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        try:
            deadline = time.monotonic() + timeout
            last_size = 0
            output = ""
            while time.monotonic() < deadline:
                if serial_log.exists():
                    output = serial_log.read_text(encoding="utf-8", errors="replace")
                    for marker in READY_MARKERS:
                        if marker in output:
                            guest_info = wait_for_guest_agent(agent_socket, min(timeout, 180))
                            print("PASS: AetherOS Control Center API and Firefox desktop UI launched; QGA guest-ping/guest-info succeeded (version {0}).".format(guest_info["version"]))
                            return
                    if serial_log.stat().st_size != last_size:
                        last_size = serial_log.stat().st_size
                if process.poll() is not None:
                    error = process.stderr.read().decode(errors="replace")
                    tail = output[-6000:] if serial_log.exists() else ""
                    raise RuntimeError(
                        f"QEMU exited before graphical startup ({process.returncode}). "
                        f"stderr={error[-3000:]} serial={tail}"
                    )
                time.sleep(2)
            tail = serial_log.read_text(encoding="utf-8", errors="replace")[-8000:] if serial_log.exists() else ""
            raise TimeoutError(
                f"AetherOS did not reach graphical startup within {timeout}s. "
                f"Last serial output:\n{tail}"
            )
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)


if __name__ == "__main__":
    main()
