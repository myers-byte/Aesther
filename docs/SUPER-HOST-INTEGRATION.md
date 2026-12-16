# SUPER additive host integration

SUPER is an opt-in synthetic guest runtime. It does not install kernel modules,
modify host configuration, attach host syscall hooks, change PID 1, or manage
host services. The package only writes its own status file under
`SUPER_STATE_DIR` (default `/run/super`).

## Observer

```sh
export SUPER_STATE_DIR=/run/super
PYTHONPATH="$PWD/src" PYTHONDONTWRITEBYTECODE=1 SUPER_SOAK_SECONDS=86400 python -B -m super_integration
```

The observer samples process RSS and CPU and requires an external filesystem
write-audit callback. Without that independent audit it fails closed. A
process-local Python check cannot prove that every host filesystem write is
confined to one directory.

## Per-step rollback and risk controls\n\n| Step | Rollback command | Risk (severity) | Mitigation |\n|---|---|---|---|\n| 0 Observer | `PYTHONDONTWRITEBYTECODE=1 python -B scripts/super-rollback.py` | Medium: observer overhead or untracked writes | 128 MiB / 2% budgets; `-B`; external write auditor; fail closed. |\n| 1 Arm | `PYTHONDONTWRITEBYTECODE=1 python -B scripts/super-rollback.py` | Critical: syscall escape from host process | ARM refuses unless independent syscall and filesystem isolation verifier passes. |\n| 2 Fork | Same owned-PID stop + state-directory removal | High: forged or broken lineage | Verify the full chain before fork; reject widened capability scope. |\n| 3 Time market | Same owned-PID stop + state-directory removal | Medium: quota/accounting abuse | TIME capability, virtual-only clock, deterministic journal. |\n| 4 Watchdog | `SUPER_KILL=1` at launch, or `PYTHONDONTWRITEBYTECODE=1 python -B scripts/super-rollback.py` | High: SIGKILL/power loss can skip cleanup | Graceful signal + `atexit`; `/run` is volatile; explicit cleanup after abnormal exit. |\n\nThe PID file and an exclusive `.super-owner` marker are written only inside `/run/super`. SUPER refuses to claim a non-empty unowned state directory. Shutdown and rollback remove only files carrying the current instance's ownership token; they never recursively delete the directory or unrelated operator data. The rollback helper uses a Linux pidfd, verifies the command line, refuses PID 1, and sends SIGTERM only to the owned SUPER process. If pidfd support is unavailable or identity does not match, it refuses to signal anything.\n\n## State ownership and cleanup

The state directory must be owned by the effective user and must not be group/world writable or a symlink. A pre-existing non-empty directory is rejected. Normal shutdown removes only `super.pid`, `status.json`, its token-named temporary status file, and its own marker; if unrelated files remain, the directory is deliberately retained. Rollback follows the same non-recursive rule.

## Arm boundary

`arm()` requires a completed passing soak, an external write-audit callback,
and an independent isolation verifier. No verifier is bundled: a normal Python
process cannot prove that arbitrary code is unable to invoke host syscalls.
Therefore this patch intentionally refuses ARM on an ordinary host install.
The synthetic kernel accepts only bounded data operations; it does not run
realm-supplied Python functions or expose a host syscall ABI.

## Tests

`pytest -q tests/test_super_integration.py`

The tests validate the five step gates and synthetic semantics. Test callbacks
are fixtures, not host-isolation evidence. They do not substitute for a real
24-hour soak or external syscall/filesystem auditing.

## Rollback

```sh
PYTHONDONTWRITEBYTECODE=1 SUPER_KILL=1 python -B -m super_integration
PYTHONDONTWRITEBYTECODE=1 python -B scripts/super-rollback.py
```

The command removes only SUPER's state directory. Use `-B` to prevent Python bytecode cache writes outside the state directory. The `atexit` cleanup handles normal interpreter exit; SIGKILL, power loss, or kernel failure cannot run cleanup, so remove the volatile directory at the next controlled start. It does not uninstall Python
or alter the host kernel, services, PID 1, environment, or system configuration.
