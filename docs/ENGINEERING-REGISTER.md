# Engineering register

What exists, how it was checked and what is left. Update it with every milestone so that work can resume from evidence. The dashboard's coverage table lists individual features.

Last updated: 23 December 2026, version 0.5.0 (not yet published).

## Readiness by subsystem

| Subsystem | Status | Evidence | Not verified |
|---|---|---|---|
| QEMU guest lifecycle | Integration verified | AetherOS boots in CI on x86_64 and ARM64, in emulation | KVM on real hardware |
| Timelines (checkpoint, fork, trial, promote, rewind) | Integration verified | `scripts/timeline-acceptance.py` in both OS builds | KVM, guests above 512 MiB |
| Job queue and workers | Integration verified | `tests/test_job_engine.py`, including competing processes and a killed worker | Long-running load |
| Workspace | Automated test verified | `tests/test_workspace.py`, including link and race attempts | Independent security review |
| Agent token and approvals | Automated test verified | `tests/test_job_api.py` | Independent security review |
| Commands in branches | Integration verified | `scripts/timeline-acceptance.py` in both OS builds | KVM |
| Control Center | Integration verified | Browser suites in CI | Screen-reader testing |
| Linux package | See `package.yml` | `packaging/test-install.sh` on a clean machine | Distributions other than Ubuntu 24.04 |
| Android app and Termux launcher | Build verified | APK built, unit-tested and linted in CI | Any physical phone |
| Desktop ISO | Integration verified | Booted in CI | Physical hardware |
| Release pipeline | Implemented | `release.yml` | Has never run |
| Kubernetes, KubeVirt, Cloud Hypervisor, Firecracker | Implemented | Unit tests with stand-ins | A real cluster or KVM host |
| GPU passthrough, SR-IOV, real-time kernel | Blocked | Launchers and checks only | Needs suitable hardware |

Status words, weakest first: unimplemented, implemented, build verified, automated test verified, integration verified, hardware verified, release candidate, production verified. Blocked means it cannot progress without something outside the repository. **Nothing is production verified yet.**

## Decisions

| Decision | Reason | Would change if |
|---|---|---|
| Keep SQLite as the only queue | Measured 434 jobs a second on 2 CPUs; needs no other service | Several machines must share a queue |
| At-least-once delivery with repeatable jobs | Exactly-once cannot be promised once a job touches a file or guest | No |
| Commands run in VM branches, not on the host | Reuses an existing hardware-style boundary and leaves nothing behind | No |
| Two fixed roles, operator and agent | One local operator today; full role management has no user yet | Several people operate one installation |
| Python control plane, no Rust rewrite | QEMU does the performance-critical work; no measurement shows the API as a bottleneck | Profiling shows otherwise |
| No custom hypervisor or microkernel | QEMU/KVM is mature; a replacement would take years and be less safe | No |

## Next, in order

1. Publish v0.5.0 and check every download.
2. Test on a physical ARM64 phone and on one KVM machine.
3. Resize disks, and import and export guest images.
4. Live console and streaming job output in the dashboard.
5. Agent planner that submits workflows with the agent token, using a local model.
6. Bridged guest networking with recovery if the host loses its connection.
7. Several hosts, only once one host is proven on hardware.

## Known limits

- An installation has one operator. There are no user accounts.
- A host shell for agents is deliberately absent.
- Guest disks are not encrypted and are not included in job backups.
- Package files are not signed. Releases carry checksums and GitHub build provenance.
