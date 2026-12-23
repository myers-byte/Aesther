#!/usr/bin/env python3
"""Safely stop only the SUPER process recorded in its own state directory."""

import os
import select
import signal
from pathlib import Path

state = Path(os.environ.get("SUPER_STATE_DIR", "/run/super"))
pidfile = state / "super.pid"
owner = state / ".super-owner"


def cleanup_owned_state():
    if state.is_symlink() or owner.is_symlink() or not owner.is_file():
        return
    if pidfile.is_symlink():
        raise SystemExit("refusing rollback: SUPER PID file is a symlink")
    for candidate in (pidfile, state / "status.json", *state.glob(".status.*.tmp")):
        if candidate.is_file() and not candidate.is_symlink():
            candidate.unlink()
    owner.unlink(missing_ok=True)
    try:
        state.rmdir()
    except OSError:
        # Unknown files are not SUPER-owned; leave them untouched.
        pass


# Check before exists()/read_text(): exists() follows symlinks and returns
# False for dangling links, while read_text() would follow a live link.
if pidfile.is_symlink():
    raise SystemExit("refusing rollback: SUPER PID file is a symlink")

if not pidfile.exists():
    cleanup_owned_state()
    raise SystemExit(0)

try:
    pid = int(pidfile.read_text(encoding="ascii").strip())
except (OSError, ValueError):
    raise SystemExit("refusing rollback: invalid SUPER PID file") from None
if pid <= 1:
    raise SystemExit("refusing rollback: PID 1 and low PIDs are never signalled")
if not hasattr(os, "pidfd_open") or not hasattr(signal, "pidfd_send_signal"):
    raise SystemExit("refusing rollback: Linux pidfd support is required")

try:
    pidfd = os.pidfd_open(pid)
except ProcessLookupError:
    cleanup_owned_state()
    raise SystemExit(0) from None

try:
    cmdline = Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\\0")
    if b"-m" not in cmdline or b"super_integration" not in cmdline:
        raise SystemExit("refusing rollback: PID is not the SUPER module process")
    signal.pidfd_send_signal(pidfd, signal.SIGTERM)
    poller = select.poll()
    poller.register(pidfd, select.POLLIN)
    if not poller.poll(5000):
        raise SystemExit("SUPER did not exit within 5 seconds; state retained for inspection")
finally:
    os.close(pidfd)

cleanup_owned_state()
print("SUPER stopped; owned state files cleaned; unrelated files preserved")
