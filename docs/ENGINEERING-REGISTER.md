# Engineering register

What exists, how it was checked and what is left. Update it with every milestone so that work can resume from evidence. The dashboard's coverage table lists individual features.

Last updated: 25 December 2026, version 0.8.0 (not yet published; 0.5.0 is).

## Readiness by subsystem

| Subsystem | Status | Evidence | Not verified |
|---|---|---|---|
| QEMU guest lifecycle | Hardware verified, x86_64 | `tests/test_kvm.py`; AetherOS boots in both OS builds | KVM on ARM64 |
| Timelines | Hardware verified, x86_64 | `tests/test_kvm.py`, `scripts/timeline-acceptance.py` | Guests above 1 GiB |
| Self-healing, find when it broke | Integration verified, emulated ARM64 | `check_self_healing` in `scripts/timeline-acceptance.py`; `tests/test_guardian.py` | Long unattended runs |
| Teleport | Automated test verified | `tests/test_teleport.py`, `tests/test_fuzz.py` | A live guest between two physical computers |
| Guest hardware, live controls | Integration verified | `tests/test_guest_features.py`, live checks in both OS builds | Host-GPU rendering |
| Firecracker | Hardware verified, x86_64 | `scripts/firecracker-acceptance.py` | Guest networking, ARM64 |
| Trusted boot, attestation | Integration verified | `scripts/trusted-boot-acceptance.py`, `tests/test_attestation.py` | A physical TPM or motherboard |
| Microkernel | Integration verified | `tests/test_microkernel.py`, `tests/test_microkernel_live.py`: isolation, drivers and their recovery, four processors, files, network, programs | A physical board |
| Lattice hypervisor | Integration verified on emulated processors | `tests/test_lattice.py` with the AetherOS kernel | A physical board; independent review |
| Hardware tests (`aether qualify`, phone lab) | Integration verified | `tests/test_qualify.py`; `hardware-lab` in `android-device.yml` | Any physical phone |
| AI engine | Integration verified on CPU and software Vulkan | `tests/test_inference.py` with real llama.cpp | CUDA, ROCm, any physical GPU |
| Paired machines | Automated test verified | `tests/test_federation.py`; `scripts/federation-acceptance.sh` with x86_64 and emulated ARM64 | Separate physical computers |
| eBPF watch and fence | Hardware verified, x86_64 | `tests/test_observe.py` as root | Load over days |
| Console | Integration verified | `tests/browser/console.mjs`, `tests/test_console.py` | Screen-reader testing; independent security review |
| Accounts, guest links | Integration verified | `tests/test_access.py`, `tests/test_console.py` | Independent security review |
| Terraform provider | Integration verified | `scripts/check-terraform.sh` with OpenTofu | The public registry |
| Kubernetes operator | Integration verified | `scripts/check-kubernetes.py` against a real API server | A cluster of several computers |
| Job queue, workers, workspace, agent token | Integration verified | `tests/test_job_engine.py`, `test_workspace.py`, `test_job_api.py` | Independent security review |
| Linux package | Integration verified | `packaging/test-install.sh` on clean machines | Distributions other than Ubuntu 24.04 |
| Phone app with the whole system | Integration verified on emulated Android 14, Intel | `hardware-lab` in `android-device.yml` | Any physical phone; the ARM64 programs have only been built |
| Termux launcher | Integration verified on Linux | `tests/test_guest_arch.py`; its `test` command was run by hand | Termux on a phone |
| Desktop ISO | Integration verified | Booted in CI | Physical hardware |
| Release pipeline | Integration verified | `release.yml` published v0.5.0 with 16 files | Installing from those files on a clean phone |
| Ledger, policies, usage | Automated test verified | `tests/test_ledger.py`, `tests/test_warden.py`, `spec/Policy.tla` | Energy on a processor with counters |
| Operating systems, machine files | Integration verified on KVM | `operating-systems.yml` | Windows; ARM64 systems |
| Fault injection, formal models, client libraries, post-quantum | Integration verified | `chaos`, `models`, `libraries` and `post-quantum` in `platform.yml` | Longer runs |
| Release signing | Automated test verified | `tests/test_release_signing.py`; a real app signed by hand | The owner's keys do not exist yet |
| Automated security review | Integration verified | `security-review.yml`, `supply-chain.yml` | **Independent review: not done** |
| Kubernetes, KubeVirt, Cloud Hypervisor | Implemented | Unit tests with stand-ins | A real cluster or KVM host |
| GPU passthrough, SR-IOV, MIG | Implemented | `tests/test_hostctl.py` with stand-ins | The hardware |
| Real-time delays | Implemented | `aether latency` runs in CI and in AetherOS | A tuned physical machine |

Status words, weakest first: unimplemented, implemented, build verified, automated test verified, integration verified, hardware verified, release candidate, production verified. Blocked means it cannot progress without something outside the repository. **Nothing is production verified yet.** Hardware verified means it ran on GitHub's machines with real virtualisation.

## Decisions

| Decision | Reason | Would change if |
|---|---|---|
| Keep SQLite as the only queue | Measured 434 jobs a second on 2 CPUs; needs no other service | Machines must share one queue instead of passing jobs |
| At-least-once delivery with repeatable jobs | Exactly-once cannot be promised once a job touches a file or guest | No |
| Commands run in VM branches, not on the host | Reuses an existing hardware-style boundary and leaves nothing behind | No |
| Two fixed roles, operator and agent | One local operator today; full role management has no user yet | Several people operate one installation |
| Python control plane, no Rust rewrite | QEMU does the performance-critical work; no measurement shows the API as a bottleneck | Profiling shows otherwise |
| QEMU/KVM stays the hypervisor | It is mature, and a processor loop already runs within 5% of host speed | A measured need it cannot meet |
| The microkernel is separate from AetherOS | It cannot run Linux programs or drivers | It gains drivers for real boards |
| Lattice is separate from QEMU guests | It has no disk or network, and nobody has reviewed it | It gains devices and a review |
| Checkpoints from other machines are off by default | They place a whole guest on this computer | No |
| Noise is stirred into the kernel pool without credit | It can help and cannot weaken anything | A laboratory certifies one device |
| Paired machines have no central server | One machine failing should not stop the rest | Fleets grow past about 60 machines |
| Outgoing work has its own workers | Two machines sharing workers could wait for each other for ever | No |

## What software alone cannot deliver

| Requested | Position |
|---|---|
| Hardware enclave (TEE) | Blocked. Needs an AMD SEV-SNP or Intel TDX server to build and test. |
| Hardware-rooted attestation | Works with a software TPM. A physical TPM, and a check of its maker's certificate, are still needed. |
| Production-grade real-time guarantee | A guarantee belongs to one tuned computer and its workload. `aether latency` measures it; nobody can promise it in code. |
| "Production qualified" security | Means independent review and time in real use. Tests in this repository are not that. |
| Certified entropy source | Real sensor and timing noise is measured with NIST SP 800-90B tests. Certification needs an accredited laboratory and one exact device. |
| Energy from thermal noise | Impossible: a circuit at the same temperature as its source gains nothing. The app measures real battery power, and accepts signed readings from an external harvester. |
| Independent security review | Needs someone who did not build this. [The guide for them](SECURITY-REVIEW.md) is ready. |
| Zero latency | Every computer has delay. `aether latency` measures it. |
| CPU mining | Left out on purpose. It earns less than the electricity costs, wears out hardware, and breaks the rules of app stores and hosted test machines. |

## Next, in order

1. Create the release keys, publish v0.8.0 and check every download.
2. [Test a physical phone](PHONE-TEST.md) and record its signed report here. Then a computer with a GPU, and one with a TPM.
3. Pair two physical computers and send a running machine between them.
4. Networking for Firecracker guests and bridged networking for QEMU guests.
5. Import and export guest images.
6. Agent planner that submits workflows with the agent token, using a local model.

## Known limits

- Accounts share one AETHER. There are no separate tenants.
- Private networks join guests on one host only.
- A host shell for agents is deliberately absent.
- Guest disks are encrypted only if you choose it, and the key is stored on the same host. Job backups do not include guest disks.
- Releases are signed only once the owner has created keys. Until then they carry checksums and GitHub build provenance.
