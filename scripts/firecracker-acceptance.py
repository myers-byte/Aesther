#!/usr/bin/env python3
"""Run a real Firecracker microVM on KVM through its whole managed life, and time each step."""

import os
import signal
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from aether.firecracker import FirecrackerError, FirecrackerManager


def require(condition, message):
    if not condition:
        raise SystemExit("FAIL: " + message)
    print("ok:", message, flush=True)


def wait_for(vm, text, timeout=60):
    begun = time.monotonic()
    while text not in vm.console(1 << 20)["log"]:
        if time.monotonic() - begun > timeout:
            raise SystemExit(f"FAIL: the guest never printed {text!r}\n" + vm.console(4000)["log"])
        time.sleep(0.01)
    return time.monotonic() - begun


def main():
    with tempfile.TemporaryDirectory(prefix="fc-", dir="/tmp") as folder:
        vm = FirecrackerManager(folder)
        require(vm.preflight()["available"], f"prerequisites are present: {vm.preflight()['checks']}")
        try:
            vm.start(256, 1)
            booted = wait_for(vm, "Run /sbin/init")
            print(f"ok: a real guest kernel reached its init in {booted * 1000:.0f} ms", flush=True)
            require(vm.pause()["status"] == "paused" and vm.resume()["status"] == "running", "pause and resume")
            again = FirecrackerManager(folder)
            require(again.status()["pid"] == vm.status()["pid"], "a restarted control plane still manages the guest")
            saved = vm.snapshot("one")
            require(vm.status()["status"] == "running", f"snapshot taken with a {saved['pause_ms']} ms pause")
            require(vm.stop()["status"] == "stopped", "stop")
            try:
                vm.restore("one", "yes")
                raise SystemExit("FAIL: restore ran without confirmation")
            except FirecrackerError:
                pass
            restored = vm.restore("one", "RESTORE:one")
            time.sleep(1)
            require(vm.status()["status"] == "running", f"restored to a running guest in {restored['ready_ms']} ms")
            require(vm._request("GET", "/")["state"] == "Running", "its own API agrees")
            os.kill(vm.status()["pid"], signal.SIGKILL)
            os.waitpid(restored["pid"], 0)
            require(vm.status()["status"] == "stopped", "a crashed microVM is reported as stopped")
        finally:
            vm.stop()
    print("PASS: managed Firecracker lifecycle on KVM")


if __name__ == "__main__":
    main()
