# Jobs, workers and agents

The Control Center runs background work through a SQLite queue on the same machine. It needs no other service.

## What a job may do

| Level | Allows | Kinds |
|---|---|---|
| 0 | Observe | `host_snapshot`, `vm_preflight`, `capacity_estimate`, `gaming_preflight`, `meta_observe`, `workspace_list`, `workspace_read` |
| 1 | Change the private workspace, or back up the queue | `workspace_write`, `workspace_delete`, `workspace_restore`, `queue_backup` |
| 2 | Run a command in a disposable copy of a checkpointed guest | `branch_command` |
| 3 | Change a guest or the host | `vm_checkpoint`, `os_build_request` |

Commands run as root inside the copy, which has no network and is erased afterwards. No kind runs a command on the host. `os_build_request` only records a request; its operator runs `os/build-os.sh`.

`GET /api/jobs/kinds` returns every kind with its fields.

## Two tokens

| | Operator token | Agent token |
|---|---|---|
| Set with | `AETHER_OPERATOR_TOKEN` | `AETHER_AGENT_TOKEN`, at least 16 characters and different from the operator's |
| Submit jobs and workflows | Yes | Yes, up to 100 unfinished |
| Level 3 jobs | Run directly | Wait for the operator to approve |
| Read or cancel a job | Any | Only its own |
| Approve, retry, control guests | Yes | No |

An agent cannot approve its own work or raise its own level.

## API

| Request | Body |
|---|---|
| `POST /api/jobs` | `{"kind":"workspace_write","payload":{"path":"notes.txt","content":"hello"}}` |
| `POST /api/workflows` | `{"jobs":{"a":{"kind":"…"},"b":{"kind":"…","after":["a"]}}}` |
| `GET /api/jobs` | The newest 100 jobs. File contents and commands are hidden |
| `GET /api/jobs/<id>` | One job with its payload, result and history. Needs a token |
| `POST /api/jobs/cancel`, `/approve`, `/retry` | `{"id":"<id>"}` |
| `GET /api/workers` | Workers, their heartbeat and current job |

Optional fields for a job:

| Field | Meaning |
|---|---|
| `priority` | -10 to 10. A waiting job gains one point a minute, so low priorities still run |
| `delay_s` | Do not start before this many seconds |
| `deadline_s` | Fail if not finished within this many seconds |
| `max_attempts` | 1 to 10; the default is 3 |
| `after` | Job ids that must complete first. If one fails or is cancelled, this job is cancelled |
| `idempotency_key` | Repeating a request with the same key returns the first job |

## Guarantees

- **Accepted jobs survive a crash or power loss.** Each is written to disk before the API answers.
- **Delivery is at least once.** A worker holds a job through a lease that it renews. If the worker dies, the lease expires (120 seconds by default) and the job runs again.
- **A worker that lost its lease cannot record a result.** The next holder's result stands.
- **Built-in jobs are safe to repeat.** A repeated write changes nothing, and a repeated command starts from a fresh branch.
- Temporary failures retry with increasing delays. Invalid requests and commands that exit with an error do not retry.
- Failed jobs keep their error, result and history until you retry them or 5,000 newer jobs finish.
- Stopping the service hands running jobs back to the queue without using up an attempt.

## Workspace

File jobs work only inside `$AETHER_DATA_DIR/workspace/files`. Paths cannot leave it, and links are never followed.

- Writes replace the whole file atomically.
- `expected_sha256` makes a write or delete fail if the file changed. Use `absent` to require a new file.
- Replaced and deleted versions are kept, up to 256 MiB. `workspace_restore` brings one back by its digest.
- The workspace holds up to 1 GiB in 10,000 files.
- Files are UTF-8 text up to 1 MiB. A request, including its content, is limited to 16 KiB.

## Backup and restore

`queue_backup` or `aether backup` writes a verified copy to `$AETHER_DATA_DIR/backups` and keeps the newest ten. This covers jobs and the audit trail, not guest disks.

```bash
sudo systemctl stop aether-control
sudo aether restore /var/lib/aether/backups/jobs-<time>.sqlite3
sudo systemctl start aether-control
```

The replaced database is kept beside the new one. When an older database is upgraded, a copy is saved first as `jobs.sqlite3.v0.bak`.

## Performance

Measured with `python scripts/bench-jobs.py` on a 2-CPU x86_64 cloud VM, Python 3.13, SQLite 3.55, 900 jobs and 2 worker processes:

| | p50 | p95 | p99 | Maximum |
|---|---|---|---|---|
| Submit | 2.1 ms | 2.7 ms | 3.7 ms | 5.1 ms |
| Claim | 0.8 ms | 1.4 ms | 10.0 ms | 431 ms |
| Complete | 1.4 ms | 2.2 ms | 10.1 ms | 335 ms |

Throughput was 434 jobs a second. The maximums are two processes waiting for SQLite's single writer. Run the script on your own machine before relying on these figures.

SQLite serves one machine well at this rate. A second backend would only be justified by sharing one queue between machines, which AETHER does not do.
