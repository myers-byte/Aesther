#!/usr/bin/env python3
"""Headless boot acceptance test for the AetherOS live ISO using QEMU TCG or KVM."""
import argparse
import json
import os
import shutil
import socket
import subprocess
import tempfile
import time
from pathlib import Path

READY_MARKERS = ("AETHER_DESKTOP_UI_READY",)


def _read_qga_response(client, timeout=10):
    """Read a QGA reply, ignoring the protocol greeting sent on connect."""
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
            # Ignore the QGA protocol greeting before the command response.
            continue
        client.settimeout(max(0.1, deadline - time.monotonic()))
        chunk = client.recv(65536)
        if not chunk:
            raise RuntimeError("guest-agent closed the channel")
        buffer += chunk
        if len(buffer) > 1024 * 1024:
            raise RuntimeError("guest-agent response exceeded 1 MiB")
    raise TimeoutError("timed out waiting for QGA command response")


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
                    client.sendall(json.dumps({"execute": command}).encode("utf-8") + b"\r\n")
                    response = _read_qga_response(client, timeout=5)
                    if "error" in response or "return" not in response:
                        raise RuntimeError("guest-agent rejected " + command + ": " + str(response))
                    responses.append(response["return"])
                info = responses[1]
                if not isinstance(info, dict) or not isinstance(info.get("version"), str):
                    raise RuntimeError("guest-info response did not include a version")
                return info
        except (OSError, ValueError, RuntimeError, TimeoutError) as error:
            last_error = str(error)
            time.sleep(0.5)
    raise TimeoutError("QEMU Guest Agent handshake failed: " + last_error)


def qga_request(socket_path, command, arguments=None, timeout=5):
    payload = {"execute": command}
    if arguments is not None:
        payload["arguments"] = arguments
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.settimeout(timeout)
        client.connect(str(socket_path))
        client.sendall(json.dumps(payload).encode("utf-8") + b"\r\n")
        response = _read_qga_response(client, timeout=timeout)
        if not isinstance(response, dict) or "error" in response or "return" not in response:
            raise RuntimeError("guest-agent rejected " + command + ": " + str(response))
        return response["return"]


def verify_desktop_runtime(socket_path, timeout=180):
    """Verify the actual graphical session and API from inside the running guest."""
    result = qga_request(socket_path, "guest-exec", {
        "path": "/bin/sh",
        "arg": ["-lc", "systemctl is-active --quiet lightdm && curl --fail --silent http://127.0.0.1:8787/api/health >/dev/null && (pgrep -x firefox-esr >/dev/null || pgrep -x firefox >/dev/null)"],
        "capture-output": True,
    })
    pid = result.get("pid") if isinstance(result, dict) else None
    if not isinstance(pid, int):
        raise RuntimeError("guest-exec did not return a process identifier")
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        status = qga_request(socket_path, "guest-exec-status", {"pid": pid})
        if status.get("exited") is True:
            if status.get("exitcode") != 0:
                raise RuntimeError("desktop runtime verification failed: " + str(status.get("err-data", "")))
            return
        time.sleep(1)
    raise TimeoutError("desktop runtime verification command did not finish")


def main():
    parser = argparse.ArgumentParser(description="Boot-test the AetherOS desktop ISO with QEMU TCG or KVM")
    parser.add_argument("iso", help="path to the AetherOS desktop ISO")
    parser.add_argument("--accel", choices=("tcg", "kvm"),
                        default=os.environ.get("AETHER_ACCEL", "tcg"))
    args = parser.parse_args()
    if args.accel == "kvm":
        kvm = Path("/dev/kvm")
        if not kvm.is_char_device() or not os.access(kvm, os.R_OK | os.W_OK):
            parser.error("KVM requested but /dev/kvm is unavailable or inaccessible")
    iso = Path(args.iso).resolve()
    if not iso.is_file() or iso.stat().st_size < 64 * 1024 * 1024:
        raise SystemExit(f"ISO is missing or implausibly small: {iso}")
    qemu = shutil.which(os.environ.get("AETHER_QEMU", "qemu-system-x86_64"))
    if not qemu:
        raise SystemExit("qemu-system-x86_64 is required")
    timeout = max(60, min(int(os.environ.get("AETHER_BOOT_TIMEOUT", "300")), 900))
    with tempfile.TemporaryDirectory(prefix="aether-iso-boot-") as temp:
        serial_log = Path(temp) / "serial.log"
        qemu_stderr = Path(temp) / "qemu.stderr.log"
        agent_socket = Path(temp) / "qga.sock"
        command = [
            qemu,
            "-machine", "q35,accel={0}".format(args.accel),
            "-cpu", "max",
            "-m", "4096",
            "-smp", "2",
            "-cdrom", str(iso),
            "-boot", "order=d",
            "-display", "none",
            "-serial", f"file:{serial_log}",
            "-monitor", "none",
            "-chardev", f"socket,path={agent_socket},server=on,wait=off,id=qga0",
            "-device", "virtio-serial-pci,id=aether-virtio-serial",
            "-device", "virtserialport,bus=aether-virtio-serial.0,chardev=qga0,name=org.qemu.guest_agent.0",
            "-nic", "none",
            "-no-reboot",
        ]
        process = subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=qemu_stderr.open("wb"),
        )
        try:
            deadline = time.monotonic() + timeout
            guest_info = None
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    error = qemu_stderr.read_text(encoding="utf-8", errors="replace")[-6000:] if qemu_stderr.exists() else ""
                    tail = serial_log.read_text(encoding="utf-8", errors="replace")[-6000:] if serial_log.exists() else ""
                    raise RuntimeError(
                        f"QEMU exited before guest-agent startup ({process.returncode}). "
                        f"stderr={error[-3000:]} serial={tail}"
                    )
                try:
                    guest_info = wait_for_guest_agent(agent_socket, min(10, timeout))
                    break
                except TimeoutError:
                    time.sleep(2)
            if guest_info is None:
                tail = serial_log.read_text(encoding="utf-8", errors="replace")[-8000:] if serial_log.exists() else ""
                error = qemu_stderr.read_text(encoding="utf-8", errors="replace")[-8000:] if qemu_stderr.exists() else ""
                raise TimeoutError(
                    f"AetherOS QEMU Guest Agent did not start within {timeout}s. "
                    f"QEMU stderr:\\n{error}\\nLast serial output:\\n{tail}"
                )
            verify_desktop_runtime(agent_socket, timeout=min(timeout, 180))
            print("PASS: AetherOS desktop guest booted with {0}; LightDM, Control Center API and Firefox verified from inside the guest; QGA version {1}.".format(args.accel.upper(), guest_info["version"]))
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
