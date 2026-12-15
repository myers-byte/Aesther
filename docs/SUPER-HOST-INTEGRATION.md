# SUPER additive host integration

SUPER is an opt-in synthetic guest runtime. It does not install kernel modules,
modify host configuration, attach host syscall hooks, change PID 1, or manage
host services. The package only writes its own status file under
`SUPER_STATE_DIR` (default `/run/super`).

## Observer

```sh
export SUPER_STATE_DIR=/run/super
PYTHONDONTWRITEBYTECODE=1 python -B -c "from super_integration import SUPER; SUPER().boot_observer(soak_seconds=86400)"
```

The observer samples process RSS and CPU and requires an external filesystem
write-audit callback. Without that independent audit it fails closed. A
process-local Python check cannot prove that every host filesystem write is
confined to one directory.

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
PYTHONDONTWRITEBYTECODE=1 SUPER_KILL=1 python -B -c "from super_integration import SUPER; s=SUPER(); print(s.check_kill_switch())"
rm -rf -- /run/super
```

The command removes only SUPER's state directory. Use `-B` to prevent Python bytecode cache writes outside the state directory. The `atexit` cleanup handles normal interpreter exit; SIGKILL, power loss, or kernel failure cannot run cleanup, so remove the volatile directory at the next controlled start. It does not uninstall Python
or alter the host kernel, services, PID 1, environment, or system configuration.
