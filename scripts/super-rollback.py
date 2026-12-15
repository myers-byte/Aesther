#!/usr/bin/env python3
"""Safely stop only the SUPER process recorded in its own state directory."""
import os
import select
import shutil
import signal
from pathlib import Path

state = Path(os.environ.get("SUPER_STATE_DIR", "/run/super"))
pidfile = state / "super.pid"
if not pidfile.exists():
    shutil.rmtree(state, ignore_errors=True)
    raise SystemExit(0)

try:
    pid = int(pidfile.read_text(encoding="ascii").strip())
except (OSError, ValueError):
    raise SystemExit("refusing rollback: invalid SUPER PID file")
if pid <= 1:
    raise SystemExit("refusing rollback: PID 1 and low PIDs are never signalled")
if not hasattr(os, "pidfd_open") or not hasattr(signal, "pidfd_send_signal"):
    raise SystemExit("refusing rollback: Linux pidfd support is required")

try:
    pidfd = os.pidfd_open(pid)
except ProcessLookupError:
    shutil.rmtree(state, ignore_errors=True)
    raise SystemExit(0)

try:
    cmdline = Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
    if b"-m" not in cmdline or b"super_integration" not in cmdline:
        raise SystemExit("refusing rollback: PID is not the SUPER module process")
    signal.pidfd_send_signal(pidfd, signal.SIGTERM)
    poller = select.poll()
    poller.register(pidfd, select.POLLIN)
    if not poller.poll(5000):
        raise SystemExit("SUPER did not exit within 5 seconds; state retained for inspection")
finally:
    os.close(pidfd)

shutil.rmtree(state, ignore_errors=False)
print("SUPER stopped; state directory removed")
