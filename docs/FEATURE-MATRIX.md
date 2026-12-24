# Feature matrix

Every technology asked of AETHER, and what has been shown. Made from `src/aether/program.py`; a test keeps them equal.

| Label | Meaning | Count |
|---|---|---|
| VERIFIED-HW | Seen working on the real hardware it is for | 0 |
| VERIFIED-TEST | An automated test runs the real thing | 26 |
| PARTIAL | Some of it works; the table says what is missing | 25 |
| UNVERIFIED | Written, but nobody has run it where it matters | 5 |
| SPEC-ONLY | Not built | 59 |

## Time

| Technology | Label | What was shown, or what is missing |
|---|---|---|
| Ask in plain words what happened to a guest | SPEC-ONLY | The history is there; no model reads it out |
| Second-by-second trace ring for each guest | SPEC-ONLY |  |
| Checkpoint pause under half a second | PARTIAL | 0.4 to 9 seconds measured on KVM with 2 GiB guests: memory and disk are copied while it is paused |
| Branch, fork, rewind and promote a whole running machine | VERIFIED-TEST | scripts/timeline-acceptance.py; eleven operating systems in operating-systems.yml |
| Merge and cherry-pick between branches | SPEC-ONLY | Two running memories cannot be merged safely in general. Promote takes one branch whole |
| Signed, tamper-evident history of every guest | VERIFIED-TEST | One ledger holds the audit trail, guest history, lineage, policies and usage; tests/test_ledger.py |
| Public transparency log for that history | PARTIAL | Signed heads can be kept elsewhere and prove a rewrite; no public log receives them |
| Timelines across hosts | PARTIAL | Checkpoints move between paired machines; not tried with a live guest on two physical computers |
| Lineage: what came from which image, and where it is | VERIFIED-TEST | /api/lineage; also answers for erased guests, on one host |
| Flight recorder for each guest | PARTIAL | /api/vms/ID/history lists actions, refusals, healing and unusual load; no trace of what ran inside |
| Bit-exact record and replay | SPEC-ONLY | QEMU can do it only for emulated single-CPU guests; not connected |
| Time-travel disk with a point every second | PARTIAL | Checkpoints as often as every 30 seconds |
| Guests that heal themselves | VERIFIED-TEST | A real kernel crash is healed without a reboot |
| Find when something broke; compare attempts in parallel copies | VERIFIED-TEST | vm_when_broken and trials, up to four copies |
| Fuzz a machine with a thousand forks | PARTIAL | Trials fork four at a time; the fleet limit is 64 guests |

## Trust

| Technology | Label | What was shown, or what is missing |
|---|---|---|
| Secure Boot with your own keys | PARTIAL | The trusted image is signed by a key made for it; enrolling yours is manual |
| Disk keys the host never sees | SPEC-ONLY | Follows from confidential guests; needs a server with this hardware |
| Keys that rotate by themselves | SPEC-ONLY |  |
| Integrity watch over AETHER's own files | SPEC-ONLY | Releases are signed; nothing checks the files afterwards |
| AMD SEV-SNP and Intel TDX guests | SPEC-ONLY | needs a server with this hardware |
| Arm CCA realms | SPEC-ONLY | needs Armv9 hardware that is not yet common |
| NVIDIA confidential computing | SPEC-ONLY | needs an H100-class GPU and a confidential CPU |
| Apple Virtualization.framework and Secure Enclave | SPEC-ONLY | needs a Mac; AETHER runs on Linux |
| Measured boot and TPM 2.0 attestation | VERIFIED-TEST | With a virtual TPM; `aether attest quote` on a physical TPM is UNVERIFIED |
| Secure Boot | VERIFIED-TEST | Standard keys. The trusted image uses its own signing key; key rotation is manual |
| Post-quantum signatures (ML-DSA) | VERIFIED-TEST | The ledger is signed with Ed25519 and ML-DSA-65 together where OpenSSL is 3.5 or later |
| Post-quantum key exchange (ML-KEM) | VERIFIED-TEST | Paired machines agree keys with X25519MLKEM768 where OpenSSL is 3.5 or later |
| Post-quantum identity inside a TPM | SPEC-ONLY | The TPM 2.0 emulator has no ML-DSA keys |
| Policies checked before start and while running | VERIFIED-TEST | Judged by the real process; tests/test_warden.py, spec/Policy.tla, scripts/chaos-acceptance.py |
| Policy sealed into a hardware attestation | PARTIAL | Its digest is sealed in the signed ledger, not in a TPM quote |
| HIPAA, PCI-DSS, SOC 2, GDPR and FedRAMP compliance | SPEC-ONLY | Software cannot be compliant by itself; auditors assess an organisation |
| Secrets broker, KMS, Vault and HSM | SPEC-ONLY | Disk keys are files on the host; a folder can be chosen for them |
| SPIFFE identities for guests | SPEC-ONLY | Paired machines use pinned certificates |
| Roles, tenants and quotas | PARTIAL | One operator and a limited agent token; per-guest limits. No tenants |

## Hardware

| Technology | Label | What was shown, or what is missing |
|---|---|---|
| Power, heat and carbon readings inside the guest, and eco mode | SPEC-ONLY | The host shows usage; the guest cannot see it |
| eBPF view of what processes ask of the kernel | VERIFIED-TEST | `aether watch`, on the host; tests/test_observe.py |
| GPU and PCI passthrough | UNVERIFIED | tests/test_hostctl.py uses stand-ins |
| SR-IOV and NVIDIA MIG | UNVERIFIED | tests/test_hostctl.py uses stand-ins |
| NVIDIA vGPU and CUDA MPS | SPEC-ONLY | needs licensed drivers and a data-centre GPU |
| NPU sharing (AMD, Intel, Apple, Qualcomm) | SPEC-ONLY | no vendor offers a way to divide one between guests |
| FPGA, DPU, IPU and SmartNIC offload | SPEC-ONLY | needs a server with this hardware |
| CXL memory pools and persistent memory | SPEC-ONLY | needs a server with this hardware |
| NVMe-oF and zoned storage | SPEC-ONLY | needs a storage network |
| Nested virtualisation | PARTIAL | Works where the host allows it, as GitHub's machines do; not hardened |
| Device hot-plug | PARTIAL | CPUs, memory, disk size and network cable; not PCI devices |
| Energy and usage of each guest | PARTIAL | Processor time is tested; energy needs a processor with counters, and was tested with stand-ins |
| Carbon- and heat-aware placement | SPEC-ONLY | Emissions are shown if you give the figure for your supply; nothing is moved for it |

## AI

| Technology | Label | What was shown, or what is missing |
|---|---|---|
| Copilot inside the guest | SPEC-ONLY |  |
| Guests that resize or move themselves | SPEC-ONLY | Guests heal themselves; you change their size |
| Fixing every descendant of a vulnerable image | SPEC-ONLY | Lineage lists them; nothing changes them |
| Describe a machine in words, get a machine file | PARTIAL | The draft is checked and never applied by itself; tested with a scripted model |
| Local AI offered to a guest as a device | PARTIAL | A per-guest gate reachable without a network, with a daily limit; not yet called from inside a real guest in CI |
| Firewall between a guest and the model | VERIFIED-TEST | Stops common secrets both ways; tests/test_modelgate.py. Encoded secrets get through |
| A sandbox for each agent action | VERIFIED-TEST | branch_command runs each command in a disposable copy without a network |
| Agents that rewind their own machine | VERIFIED-TEST | Through jobs with the agent token; dangerous kinds wait for the operator |
| Notice unusual behaviour | PARTIAL | Learns each guest's usual processor load only. A hint, never a reason to trust |
| Neural attestation | SPEC-ONLY | Guessing whether a machine is honest from its behaviour would weaken attestation, not strengthen it |
| Hardening from CVE feeds | SPEC-ONLY |  |
| Vector database, retrieval and federated inference | SPEC-ONLY |  |

## Storage

| Technology | Label | What was shown, or what is missing |
|---|---|---|
| Content-addressed images shared by guests | VERIFIED-TEST | Stored once under their SHA-256; guests keep only differences |
| Verified disk (Merkle tree) | VERIFIED-TEST | The trusted AetherOS image uses dm-verity |
| Incremental backup | VERIFIED-TEST | Changed blocks, while running |
| Backups that ransomware cannot change | SPEC-ONLY | needs storage that refuses deletion |
| Ceph, ZFS, LVM, iSCSI, NFS and S3 backends | SPEC-ONLY | Files on the host only |
| Import QCOW2, VMDK, VHDX, VHD, VDI, raw, ISO and OVA | VERIFIED-TEST | Hostile disks are refused; tests/test_images.py. One disk per OVA |

## Network

| Technology | Label | What was shown, or what is missing |
|---|---|---|
| Say what the network should do and have it built | SPEC-ONLY | A guest is isolated or behind NAT; nothing between |
| Isolated guests and a kernel fence | VERIFIED-TEST | restrict and eBPF |
| Encrypted mesh between guests | SPEC-ONLY | Guests cannot reach each other at all today |
| Open vSwitch, VXLAN, DPDK, P4 and Envoy | SPEC-ONLY | needs a network design and hardware to measure |
| Zero-copy memory between guests | SPEC-ONLY |  |
| QUIC transport | SPEC-ONLY | Paired machines use TLS 1.3 over TCP |

## Together

| Technology | Label | What was shown, or what is missing |
|---|---|---|
| Federation between organisations | SPEC-ONLY | Pairing trusts one machine completely, so pair only your own |
| Guests as artifacts in an OCI registry | SPEC-ONLY |  |
| Several guests or layers in one file | SPEC-ONLY | A machine file describes one guest |
| Paired machines share work, Intel, AMD and ARM64 mixed | VERIFIED-TEST | scripts/federation-acceptance.sh; the ARM64 one is emulated |
| Live migration | PARTIAL | Checkpoint and send; the original keeps running |
| Follow-the-VM across laptop, phone and headset | SPEC-ONLY | needs live migration and the devices |
| High availability with quorum and fencing | SPEC-ONLY | Jobs move when a machine disappears; guests do not |
| Peer-to-peer image distribution | PARTIAL | Content-addressed pieces between two paired machines |
| Wallets and billing | PARTIAL | Processor budgets are enforced and totals written to the ledger; no money |

## Systems

| Technology | Label | What was shown, or what is missing |
|---|---|---|
| Talos, AMI and Docker images | SPEC-ONLY | Not imported |
| Consoles and media centres with controllers | SPEC-ONLY | Controllers are not passed through |
| Debian, Ubuntu, Arch, Alpine and FreeBSD | VERIFIED-TEST | operating-systems.yml installs, copies and rewinds each on KVM |
| Fedora, openSUSE, Rocky, AlmaLinux and CentOS Stream | PARTIAL | Install, copy and rewind; SELinux refuses commands in copies, and AETHER does not switch it off |
| OpenBSD, NixOS and other installers | UNVERIFIED | Discs download and attach; you run the installer yourself |
| Windows 10, 11 and Server | UNVERIFIED | Compatible hardware, TPM and Secure Boot are ready. You bring the disc and licence |
| RHEL, ChromeOS Flex, Android and hobby systems | UNVERIFIED | You bring the disc |
| macOS | SPEC-ONLY | Apple's licence allows it only on Apple computers |
| Machine files: one small file for a whole guest | VERIFIED-TEST | Same file, same digest; safe to repeat |
| Clipboard, resizing, sound and USB sharing | SPEC-ONLY | The browser screen has keyboard and mouse only |

## Media

| Technology | Label | What was shown, or what is missing |
|---|---|---|
| C2PA marks on generated media | SPEC-ONLY |  |
| Several people in one session, each identified | SPEC-ONLY | The screen has one operator |
| VR and AR headsets | SPEC-ONLY | needs a headset |
| Games: frame-deadline scheduling, GPU time slices, encoder passthrough | SPEC-ONLY | needs a GPU |
| Anti-cheat attestation | SPEC-ONLY | No game's anti-cheat accepts one from us |
| Film, generative media, live collaboration | SPEC-ONLY | needs GPUs and studio equipment |
| Brain-computer interfaces | SPEC-ONLY | No standard exists to build on, so any interface would be invented |

## Engineering

| Technology | Label | What was shown, or what is missing |
|---|---|---|
| Service targets, alerts and runbooks | PARTIAL | Prometheus metrics and docs/OPERATIONS-MANUAL.md; no targets or alerts |
| Formal models, checked by machine | VERIFIED-TEST | Three TLA+ models in spec/, each also shown to fail without its safeguard |
| Proofs of the Rust kernel, and user-written properties | SPEC-ONLY | Policies are fixed rules, not a proof language |
| Fault injection | VERIFIED-TEST | scripts/chaos-acceptance.py kills, freezes, fills and corrupts a live system |
| Fuzzing | PARTIAL | Certificates, job requests, received machines, machine files, policies, attestation, ledger proofs and guest replies; not QMP, and not with AFL++ or libFuzzer |
| 72-hour soak test | PARTIAL | One hour in CI, which allows six at most |
| API description (OpenAPI 3.1) | VERIFIED-TEST | Made from the running routes; answers are not described in detail |
| Libraries for Python, TypeScript, Go and Rust; Ansible module | VERIFIED-TEST | scripts/check-sdks.sh runs each against a live server |
| Terraform provider and Kubernetes operator | SPEC-ONLY | KubeVirt manifests exist |
| Plugins from other people | SPEC-ONLY |  |
| Signed releases, SBOM and SLSA provenance | PARTIAL | GitHub build provenance (Sigstore), Level 2. Your keys are still needed; builds are not bit-for-bit reproducible |
| OpenTelemetry tracing | PARTIAL | Metrics and logs; no trace from the API into the guest |
| Benchmarks against Proxmox, Firecracker, Cloud Hypervisor, Incus and KubeVirt | SPEC-ONLY | Our own measurements only; a fair comparison needs one dedicated machine |
| Five reference computers | SPEC-ONLY | No physical computer has been recorded yet; docs/PHONE-TEST.md starts it |

## People

| Technology | Label | What was shown, or what is missing |
|---|---|---|
| Paid bug bounty | SPEC-ONLY | SECURITY.md says how to report |
| Independent audit and penetration test | SPEC-ONLY | Someone else must do it; docs/SECURITY-REVIEW.md is their guide |
| Several maintainers, long-term releases, users and a forum | SPEC-ONLY | GOVERNANCE.md says how it would work; it has one owner |
| Moving from Proxmox, ESXi, Incus or KubeVirt | PARTIAL | docs/MIGRATE.md; disks import, settings do not |
