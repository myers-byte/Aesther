# AETHER guest-side integration

This integration is additive and disabled by default. It runs inside the existing
Aesther guest/control-plane process; it is not a hypervisor and never invokes QEMU,
libvirt, cgroup mutation, device assignment, or host scheduling APIs.

## Phase 1 — ECHO shadow

Enable inside the guest by copying `/etc/aether/aether.env.example` to
`/etc/aether/aether.env`, setting `AETHER_ENABLED=1`,
`AETHER_ECHO_SHADOW=1`, a new private `AETHER_ECHO_JOURNAL` path, and a unique
`AETHER_ECHO_HMAC_KEY` containing at least 32 random bytes. Keep the environment
file mode 0600, then restart `aether-control`. The systemd unit reads this optional
environment file; ECHO remains disabled by default.

The observer records only server lifecycle/dispatch metadata. It does not journal
request bodies, query strings, or peer IP addresses. If journal I/O fails, the
observer disables itself and the original request/control path continues.

At the end of a live run, stop the API cleanly so it can write the HMAC-authenticated
seal, then verify:

```bash
PYTHONPATH=src python scripts/aether_echo_soak.py /path/to/echo-shadow.jsonl --duration-seconds 3600
```

The verifier independently replays the hash chain and compares the replayed head
and entry count against a separate HMAC-SHA256 seal. Recomputing the journal chain
without the secret cannot make a modified journal pass. The monotonic timestamps
must span at least 3600 seconds and the journal must contain events.

Rollback: set `AETHER_ENABLED=0` (or remove the optional environment file) and
restart `aether-control`; the original `ThreadingHTTPServer` path is restored.
The observer has no VM, device, cgroup, or host-scheduling actuation.

Open risk (HIGH): synchronous fsync per event adds I/O latency. Measure p95/p99
during the one-hour shadow run; do not advance to active enforcement until the
overhead is accepted and a bounded asynchronous writer is separately reviewed.

## Remaining phases

Phases 2–7 are intentionally not activated or claimed complete. They require
separate implementation, tests, rollback procedures, and host-specific evidence.
