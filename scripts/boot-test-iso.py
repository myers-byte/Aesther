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
            continue
        client.settimeout(max(0.1, deadline - time.monotonic()))
        chunk = client.recv(65536)
        if not chunk:
            raise RuntimeError("guest-agent closed the channel")
        buffer += chunk
        if len(buffer) > 1024 * 1024:
            raise RuntimeError("guest-agent response exceeded 1 MiB")
    raise TimeoutError("timed out waiting for QGA command response")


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


def wait_for_guest_agent(socket_path, timeout):
    """Require a real QGA ping and guest-info response from the booted ISO."""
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


def run_guest_command(socket_path, path, arguments, timeout=12):
    """Run one bounded command inside the guest and return its QGA exit status."""
    result = qga_request(
        socket_path,
        "guest-exec",
        {
            "path": path,
            "arg": arguments,
            "capture-output": True,
        },
    )
    pid = result.get("pid") if isinstance(result, dict) else None
    if not isinstance(pid, int):
        raise RuntimeError("guest-exec did not return a process identifier")

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        status = qga_request(socket_path, "guest-exec-status", {"pid": pid}, timeout=5)
        if status.get("exited") is True:
            return status
        time.sleep(0.25)
    raise TimeoutError(f"guest command did not finish within {timeout}s: {path}")


def _guest_command_detail(status):
    return str(status.get("err-data") or status.get("out-data") or "exitcode={}".format(status.get("exitcode")))


def _wait_guest_command(socket_path, label, path, arguments, deadline):
    """Retry a quick, isolated command until it succeeds or the shared deadline expires."""
    last_error = "command has not succeeded"
    while time.monotonic() < deadline:
        try:
            status = run_guest_command(
                socket_path,
                path,
                arguments,
                timeout=max(2, min(12, int(deadline - time.monotonic()))),
            )
            if status.get("exitcode") == 0:
                return
            last_error = _guest_command_detail(status)
        except (OSError, ValueError, RuntimeError, TimeoutError) as error:
            last_error = str(error)
        time.sleep(1)
    raise TimeoutError(f"{label} did not become ready: {last_error}")


def verify_desktop_runtime(socket_path, timeout=180):
    """Verify LightDM, the live API and Firefox through separate bounded QGA calls."""
    deadline = time.monotonic() + timeout
    _wait_guest_command(
        socket_path,
        "LightDM",
        "/usr/bin/systemctl",
        ["is-active", "--quiet", "lightdm"],
        deadline,
    )
    _wait_guest_command(
        socket_path,
        "AETHER API health endpoint",
        "/usr/bin/timeout",
        [
            "8s",
            "/usr/bin/curl",
            "--fail",
            "--silent",
            "--show-error",
            "--connect-timeout",
            "2",
            "--max-time",
            "5",
            "http://127.0.0.1:8787/api/health",
        ],
        deadline,
    )
    # Debian may expose the running browser under either executable name.
    _wait_guest_command(
        socket_path,
        "Firefox desktop process",
        "/bin/sh",
        ["-c", "pgrep -x firefox-esr >/dev/null || pgrep -x firefox >/dev/null"],
        deadline,
    )


def wait_for_serial_marker(serial_log, marker, timeout=30):
    """Require the guest's systemd desktop acceptance unit to emit its readiness marker."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            output = serial_log.read_text(encoding="utf-8", errors="replace")
        except OSError:
            output = ""
        if marker in output:
            return
        time.sleep(0.25)
    tail = ""
    try:
        tail = serial_log.read_text(encoding="utf-8", errors="replace")[-4000:]
    except OSError:
        pass
    raise TimeoutError(f"desktop readiness marker was not emitted: {marker}. Serial tail:\\n{tail}")


def build_qemu_command(qemu, iso, agent_socket, serial_log, qemu_debug, args, temp_dir):
    """Build BIOS/UEFI commands; isolate writable UEFI variables for each boot."""
    firmware_args = []
    if args.firmware == "uefi":
        code = Path(args.ovmf_code).resolve()
        vars_template = Path(args.ovmf_vars).resolve()
        vars_dir = Path(temp_dir) / "uefi-vars"
        vars_dir.mkdir(parents=True, exist_ok=True)
        vars_copy = vars_dir / "OVMF_VARS_4M.fd"
        if vars_template == vars_copy:
            vars_copy = vars_dir / "OVMF_VARS_4M.private.fd"
        shutil.copyfile(vars_template, vars_copy)
        firmware_args = [
            "-drive",
            f"if=pflash,format=raw,unit=0,readonly=on,file={code}",
            "-drive",
            f"if=pflash,format=raw,unit=1,file={vars_copy}",
        ]
    return [
        qemu,
        "-machine",
        f"pc,accel={args.accel}",
        "-cpu",
        "max",
        "-m",
        "4096",
        "-smp",
        "2",
        *firmware_args,
        "-drive",
        f"file={iso},media=cdrom,if=ide,readonly=on",
        "-boot",
        "order=d,strict=on",
        "-display",
        "none",
        "-serial",
        f"file:{serial_log}",
        "-monitor",
        "none",
        "-chardev",
        f"socket,path={agent_socket},server=on,wait=off,id=qga0",
        "-device",
        "virtio-serial-pci,id=aether-virtio-serial,max_ports=16",
        "-device",
        "virtserialport,bus=aether-virtio-serial.0,nr=1,chardev=qga0,name=org.qemu.guest_agent.0",
        "-nic",
        "none",
        "-d",
        "guest_errors",
        "-D",
        str(qemu_debug),
        "-no-reboot",
    ]


def main():
    parser = argparse.ArgumentParser(description="Boot-test the AetherOS desktop ISO with QEMU TCG or KVM")
    parser.add_argument("iso", help="path to the AetherOS desktop ISO")
    parser.add_argument("--accel", choices=("tcg", "kvm"), default=os.environ.get("AETHER_ACCEL", "tcg"))
    parser.add_argument("--firmware", choices=("bios", "uefi"), default="bios")
    parser.add_argument("--ovmf-code", default="/usr/share/OVMF/OVMF_CODE_4M.fd")
    parser.add_argument("--ovmf-vars", default="/usr/share/OVMF/OVMF_VARS_4M.fd")
    args = parser.parse_args()
    if args.accel == "kvm":
        kvm = Path("/dev/kvm")
        if not kvm.is_char_device() or not os.access(kvm, os.R_OK | os.W_OK):
            parser.error("KVM requested but /dev/kvm is unavailable or inaccessible")
    if args.firmware == "uefi" and (not Path(args.ovmf_code).is_file() or not Path(args.ovmf_vars).is_file()):
        parser.error("UEFI mode requires matching OVMF_CODE_4M.fd and OVMF_VARS_4M.fd files")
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
        qemu_debug = Path(temp) / "qemu.debug.log"
        agent_socket = Path(temp) / "qga.sock"
        command = build_qemu_command(qemu, iso, agent_socket, serial_log, qemu_debug, args, temp)
        diagnostics_path = qemu_stderr.open("wb")
        process = subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=diagnostics_path,
        )
        last_error = "guest-agent socket has not appeared"
        try:
            deadline = time.monotonic() + timeout
            guest_info = None
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    break
                try:
                    guest_info = wait_for_guest_agent(agent_socket, min(10, timeout))
                    break
                except (OSError, ValueError, RuntimeError, TimeoutError) as error:
                    last_error = str(error)
                    time.sleep(1)
            if guest_info is None:
                diagnostics_path.flush()
                error = (
                    qemu_stderr.read_text(encoding="utf-8", errors="replace")[-8000:] if qemu_stderr.exists() else ""
                )
                serial = (
                    serial_log.read_text(encoding="utf-8", errors="replace")[-12000:] if serial_log.exists() else ""
                )
                guest_errors = (
                    qemu_debug.read_text(encoding="utf-8", errors="replace")[-8000:]
                    if qemu_debug.exists()
                    else "(no QEMU guest-error log)"
                )
                raise RuntimeError(
                    f"AetherOS desktop QGA did not start (QEMU exit={process.poll()}; last QGA error={last_error}).\n"
                    f"QEMU diagnostics:\\n{error}\\nQEMU guest-error log:\\n{guest_errors}\\nGuest serial:\\n{serial}"
                )
            verify_desktop_runtime(agent_socket, timeout=min(timeout, 180))
            wait_for_serial_marker(serial_log, "AETHER_DESKTOP_UI_READY", timeout=min(timeout, 210))
            print(
                "PASS: desktop ISO booted via {}; QGA, LightDM, AETHER API, Firefox and readiness marker passed (QGA {}).".format(
                    args.firmware.upper(), guest_info["version"]
                )
            )
        finally:
            diagnostics_path.close()
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)


if __name__ == "__main__":
    main()
