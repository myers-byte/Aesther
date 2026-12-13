# AETHER guest-side integration

This integration is additive and disabled by default. It runs inside the existing
Aesther guest/control-plane process; it is not a hypervisor and never invokes QEMU,
libvirt, cgroup mutation, device assignment, or host scheduling APIs.

## Phase 1 — ECHO shadow (only phase implemented in this change)

Enable inside the guest by copying `/etc/aether/aether.env.example` to
`/etc/aether/aether.env`, uncommenting `AETHER_ENABLED=1` and
`AETHER_ECHO_SHADOW=1`, then restarting `aether-control` with
`systemctl restart aether-control`. Set `AETHER_ECHO_JOURNAL` to a new,
private file path. The systemd unit reads this optional environment file;
it is disabled by default. The API server uses the
`EchoHTTPServer` subclass, which records lifecycle/dispatch observations and
never replays side effects. Request bodies, query strings, and peer IP addresses are
not journalled. If journal I/O fails, the observer disables itself and the existing
server continues unchanged.

Run the one-hour gate after a live server has been running and producing requests:

```bash
PYTHONPATH=src python scripts/aether_echo_soak.py /path/to/echo-shadow.jsonl --duration-seconds 3600
```

Expected stdout:

```text
ECHO_MODE=shadow
SOAK_SECONDS=3600
REPLAY_EVENTS=<positive integer>
LIVE_SHA256=<64 hexadecimal characters>
REPLAY_SHA256=<64 hexadecimal characters>
REPLAY_IDENTICAL=true
GATE=PASS
```

Rollback: set `AETHER_ENABLED=0` in `/etc/aether/aether.env` and run
`systemctl restart aether-control`, or remove the file; the original server path
is restored. Then revert this phase commit. The default configuration
uses the original `ThreadingHTTPServer` unchanged.

Open risk (HIGH): synchronous fsync per event can add latency under high request
rates. Mitigation: measure p95/p99 during the one-hour shadow run; do not advance to
active enforcement until overhead is accepted and a bounded asynchronous journal
writer is separately reviewed.

## Remaining phases

Phases 2–7 are intentionally not activated or claimed complete. They must be added
in order after Phase 1 passes, with separate commits, tests, rollback procedures,
and host-specific integration evidence. The supplied `aether_cognition.py`
source in the initiating request ends at an incomplete `def.` and is not a
valid Python module; no missing implementation is fabricated here.
