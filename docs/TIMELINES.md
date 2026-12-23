# Timelines: branch a running VM

Timelines copies a running guest, tries changes in the copies, and moves the best result back into the original without a reboot.

It works with QEMU guests started by the Control Center, on x86_64 and ARM64. QEMU 8.2 or later transfers state directly; older versions pipe it through `cat`.

## Operations

| Operation | What happens |
|---|---|
| Checkpoint | Saves a running guest's memory, devices and disk. The guest pauses only while its state is written. |
| Fork | Resumes a checkpoint as a new fleet guest, called a branch. |
| Trial | Checkpoints a guest, forks one branch per candidate command, runs them in parallel and ranks them. |
| Promote | Moves a branch's live state into the guest it came from. |
| Rewind | Returns a running guest to a checkpoint. |
| Discard | Stops and erases a branch. |

Promote and rewind first checkpoint the guest's present state and return its name as `undo_checkpoint`. Rewind to that name to undo.

## API

Every change needs the operator token.

| Request | Body |
|---|---|
| `GET /api/timelines` | Lists checkpoints, branches with their memory and disk use, and the last 20 trials |
| `POST /api/vms/<id>/checkpoint` | `{"name":"before-upgrade"}` |
| `POST /api/timelines/fork` | `{"checkpoint":"before-upgrade","id":"b1"}` |
| `POST /api/vms/<id>/trial` | See below. Returns 202; read the result from `GET /api/timelines` |
| `POST /api/vms/<branch>/promote` | `{"confirmation":"PROMOTE:<branch>"}` |
| `POST /api/vms/<id>/rewind` | `{"checkpoint":"<name>","confirmation":"REWIND:<name>"}` |
| `POST /api/vms/<branch>/discard` | `{"confirmation":"DISCARD:<branch>"}` |
| `POST /api/timelines/delete` | `{"checkpoint":"<name>","confirmation":"DELETE:<name>"}` |

A trial takes up to four candidates. The optional check runs after each candidate; without one, the candidate's own exit code decides. The fastest passing candidate wins. Nothing is promoted automatically.

```json
{
  "candidates": {
    "low": ["/bin/sh", "-c", "sysctl -w vm.swappiness=10"],
    "high": ["/bin/sh", "-c", "sysctl -w vm.swappiness=60"]
  },
  "check": ["/usr/bin/systemctl", "is-system-running"],
  "timeout_s": 120
}
```

## How it works

1. QEMU writes the paused guest's state to a file, and its disk is copied at the same instant. The guest then continues.
2. A short-lived QEMU process loads that state into a memory image file and saves the device state separately.
3. Each branch maps the memory image privately, so the host shares unchanged pages between branches, and writes disk changes to its own QCOW2 overlay.
4. Files are checked against their SHA-256 digests before use. Each manifest records its parent's digest.

## Limits

- **Only branches run commands.** Original guests never do. Trial commands run as root inside the branch and need the QEMU guest agent, which AetherOS includes.
- **Branches start as exact copies**, including keys, machine identity and random-number state. Do not put two copies of the same guest into service.
- Each branch counts its full memory and vCPUs against the fleet budget, although it uses less. A trial needs capacity for the original and every candidate at once.
- Branches have no loopback port forwards. Promoting or rewinding restores the original guest's configured forwards. Open network connections do not survive.
- Checkpoints contain the guest's memory, including any secrets in it. They are stored under `$AETHER_DATA_DIR/vms/checkpoints`, readable only by the account running the Control Center.
- A checkpoint cannot be deleted while a guest or another checkpoint uses its disk.
- A checkpoint needs the QEMU version that made it. To use it on another computer, [send it](SEVERAL-MACHINES.md#move-a-running-machine).

## Test it

```bash
make os-arm64    # or make os
make timeline-verify
```

This boots AetherOS, runs a trial, promotes the winner and rewinds. It confirms from the guest's boot ID that the guest never restarted. It needs at least three host CPUs. Set `AETHER_KERNEL` and `AETHER_ROOTFS` to test other images.
