# Engineering register

What exists, how it was checked and what is left. Update it with every milestone so that work can resume from evidence. The dashboard's coverage table lists individual features.

Last updated: 23 December 2026, version 0.5.0 (not yet published).

## Readiness by subsystem

| Subsystem | Status | Evidence | Not verified |
|---|---|---|---|
| QEMU guest lifecycle | Hardware verified, x86_64 | `tests/test_kvm.py`; AetherOS boots in both OS builds | KVM on ARM64 |
| Timelines | Hardware verified, x86_64 | `tests/test_kvm.py`, `scripts/timeline-acceptance.py` | Guests above 1 GiB |
| Guest hardware, live controls | Integration verified | `tests/test_guest_features.py`, live checks in both OS builds | Host-GPU rendering |
| Firecracker | Hardware verified, x86_64 | `scripts/firecracker-acceptance.py` | Guest networking, ARM64 |
| Trusted boot, attestation | Integration verified | `scripts/trusted-boot-acceptance.py`, `tests/test_attestation.py` | A physical TPM or motherboard |
| Microkernel | Integration verified | `tests/test_microkernel.py` | A physical board; more than one processor |
| AI engine | Integration verified on CPU and software Vulkan | `tests/test_inference.py` with real llama.cpp | CUDA, ROCm, any physical GPU |
| Paired machines | Automated test verified | `tests/test_federation.py` | Separate computers on a network |
| eBPF watch and fence | Hardware verified, x86_64 | `tests/test_observe.py` as root | Load over days |
| Studio | Integration verified | `tests/browser/studio-smoke.mjs`; the guest screen was used by hand on ARM64 | Screen-reader testing |
| Job queue, workers, workspace, agent token | Integration verified | `tests/test_job_engine.py`, `test_workspace.py`, `test_job_api.py` | Independent security review |
| Linux package | Integration verified | `packaging/test-install.sh` on clean machines | Distributions other than Ubuntu 24.04 |
| Android app and Termux launcher | Build verified | APK built, unit-tested and linted in CI | Any physical phone |
| Desktop ISO | Integration verified | Booted in CI | Physical hardware |
| Release pipeline | Implemented | `release.yml` | Has never run |
| Kubernetes, KubeVirt, Cloud Hypervisor | Implemented | Unit tests with stand-ins | A real cluster or KVM host |
| GPU passthrough, SR-IOV, MIG | Implemented | `tests/test_hostctl.py` with stand-ins | The hardware |
| Real-time delays | Implemented | `aether latency` runs in CI and in AetherOS | A tuned physical machine |

Status words, weakest first: unimplemented, implemented, build verified, automated test verified, integration verified, hardware verified, release candidate, production verified. Blocked means it cannot progress without something outside the repository. **Nothing is production verified yet.** Hardware verified means it ran on GitHub's machines with real virtualisation.**

## Decisions

| Decision | Reason | Would change if |
|---|---|---|
| Keep SQLite as the only queue | Measured 434 jobs a second on 2 CPUs; needs no other service | Machines must share one queue instead of passing jobs |
| At-least-once delivery with repeatable jobs | Exactly-once cannot be promised once a job touches a file or guest | No |
| Commands run in VM branches, not on the host | Reuses an existing hardware-style boundary and leaves nothing behind | No |
| Two fixed roles, operator and agent | One local operator today; full role management has no user yet | Several people operate one installation |
| Python control plane, no Rust rewrite | QEMU does the performance-critical work; no measurement shows the API as a bottleneck | Profiling shows otherwise |
| QEMU/KVM stays the hypervisor | It is mature, and a processor loop already runs within 5% of host speed | A measured need it cannot meet |
| The microkernel is separate from AetherOS | It cannot run Linux programs or drivers | It gains drivers and a use |
| Paired machines have no central server | One machine failing should not stop the rest | Fleets grow past about 60 machines |
| Outgoing work has its own workers | Two machines sharing workers could wait for each other for ever | No |

## What software alone cannot deliver

| Requested | Position |
|---|---|
| Hardware enclave (TEE) | Blocked. Needs an AMD SEV-SNP or Intel TDX server to build and test. |
| Hardware-rooted attestation | Works with a software TPM. A physical TPM, and a check of its maker's certificate, are still needed. |
| Production-grade real-time guarantee | A guarantee belongs to one tuned computer and its workload. `aether latency` measures it; nobody can promise it in code. |
| "Production qualified" security | Means independent review and time in real use. Tests in this repository are not that. |
| Certified entropy source | Needs a noise circuit and an accredited laboratory. |
| Energy harvesting | Needs a physical device. |
| CPU mining | Left out on purpose. It earns less than the electricity costs, wears out hardware, and breaks the rules of app stores and hosted test machines. |

## Next, in order

1. Publish v0.5.0 and check every download.
2. Test on a physical ARM64 phone, a computer with a GPU, and one with a TPM.
3. Pair two computers over a real network.
4. Networking for Firecracker guests and bridged networking for QEMU guests.
5. Import and export guest images.
6. Agent planner that submits workflows with the agent token, using a local model.

## Known limits

- An installation has one operator. There are no user accounts.
- A host shell for agents is deliberately absent.
- Guest disks are encrypted only if you choose it, and the key is stored on the same host. Job backups do not include guest disks.
- Package files are not signed. Releases carry checksums and GitHub build provenance.
