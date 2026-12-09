#!/usr/bin/env python3
"""Headless boot acceptance test for the AetherOS live ISO using QEMU TCG."""
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

READY_MARKERS = (
    "Reached target Graphical Interface",
    "Started Light Display Manager",
    "lightdm.service - Light Display Manager",
)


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
                            print(f"PASS: AetherOS reached graphical startup ({marker})")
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
