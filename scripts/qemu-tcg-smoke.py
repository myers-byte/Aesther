#!/usr/bin/env python3
"""QEMU TCG/KVM QMP smoke test. Starts no guest OS and makes no host changes."""

import json
import os
import shutil
import socket
import subprocess
import tempfile
import time
from pathlib import Path


def read_qmp(stream, process, deadline):
    while time.monotonic() < deadline:
        line = stream.readline()
        if line:
            message = json.loads(line)
            if "event" not in message:
                return message
        elif process.poll() is not None:
            raise RuntimeError(f"QEMU exited early with status {process.returncode}")
    raise TimeoutError("QMP response timed out")


def command(stream, process, name, identifier):
    stream.write((json.dumps({"execute": name, "id": identifier}) + "\r\n").encode())
    response = read_qmp(stream, process, time.monotonic() + 5)
    if response.get("id") != identifier or "error" in response:
        raise RuntimeError(f"QMP command {name} failed: {response}")
    return response.get("return")


def main():
    qemu = shutil.which(os.environ.get("AETHER_QEMU", "qemu-system-x86_64"))
    if not qemu:
        raise SystemExit("qemu-system-x86_64 is required for this smoke test")
    accel = os.environ.get("AETHER_ACCEL", "tcg").lower()
    if accel not in {"tcg", "kvm"}:
        raise SystemExit("AETHER_ACCEL must be tcg or kvm")
    if accel == "kvm" and not (Path("/dev/kvm").exists() and os.access("/dev/kvm", os.R_OK | os.W_OK)):
        raise SystemExit("KVM requested but /dev/kvm is unavailable or inaccessible")
    with tempfile.TemporaryDirectory(prefix="aether-qmp-") as directory:
        qmp_path = str(Path(directory) / "qmp.sock")
        process = subprocess.Popen(
            [
                qemu,
                "-machine",
                f"q35,accel={accel}",
                "-cpu",
                "max",
                "-m",
                "128",
                "-nodefaults",
                "-display",
                "none",
                "-S",
                "-qmp",
                f"unix:{qmp_path},server=on,wait=off",
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        try:
            deadline = time.monotonic() + 15
            while not Path(qmp_path).exists():
                if process.poll() is not None:
                    error = process.stderr.read().decode(errors="replace")
                    raise RuntimeError(f"QEMU failed to start: {error}")
                if time.monotonic() >= deadline:
                    raise TimeoutError("QEMU QMP socket was not created")
                time.sleep(0.05)
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
                connection.settimeout(5)
                connection.connect(qmp_path)
                stream = connection.makefile("rwb", buffering=0)
                greeting = read_qmp(stream, process, time.monotonic() + 5)
                if "QMP" not in greeting:
                    raise RuntimeError(f"Invalid QMP greeting: {greeting}")
                command(stream, process, "qmp_capabilities", "caps")
                paused = command(stream, process, "query-status", "paused")
                if paused.get("running") is not False:
                    raise RuntimeError(f"QEMU did not start paused: {paused}")
                command(stream, process, "cont", "continue")
                running = command(stream, process, "query-status", "running")
                if running.get("running") is not True:
                    raise RuntimeError(f"QEMU did not enter running state: {running}")
                command(stream, process, "quit", "quit")
                stream.close()
            process.wait(timeout=5)
            if process.returncode != 0:
                raise RuntimeError(f"QEMU exited with status {process.returncode}")
            print(f"PASS: QEMU {accel.upper()} launched, QMP negotiated, paused/resumed, and quit cleanly")
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=3)


if __name__ == "__main__":
    main()
