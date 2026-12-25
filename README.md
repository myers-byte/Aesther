# AestherOS and AETHER-VM Ω³

A local control plane for QEMU/KVM virtual machines, with a browser console, a phone app, buildable Linux images and optional services around it.

- **[The console](docs/CONSOLE.md):** a working page for every part, on a computer or a phone, with live terminals and screens, accounts, settings and links that give a guest one machine.
- **[In your pocket](android/README.md):** one Android app carries the whole system and starts it in seconds.
- **[The virtual machine](docs/VIRTUAL-MACHINE.md):** live branching, self-healing, and microVMs that restore in milliseconds.
- **[Any operating system](docs/MACHINE-FILES.md):** one small file describes a guest. AETHER downloads the system, checks it and starts it.
- **Studio:** 43 languages, from assembly and C to Common Lisp and Python, run inside a machine of your own.
- **[Microkernel](microkernel/README.md):** a standalone ARM64 kernel in Rust, with files, a network, WebAssembly programs and drivers that recover from crashes.
- **[Lattice](docs/LATTICE.md):** a new ARM64 hypervisor in Rust, in which a running computer can fork itself.
- **[Signed history](docs/LEDGER.md)** and **[trusted boot](docs/TRUSTED-BOOT.md):** rewriting the past, or the system, can be proved.
- **As code:** a [Terraform provider](terraform/README.md), a [Kubernetes operator](docs/KUBERNETES.md#machines-as-cluster-objects), [seven client libraries](sdk/README.md) and Ansible.
- **AetherOS:** Buildroot appliance images (x86_64, AArch64) and a Debian/XFCE live desktop ISO.
- **STOCHASTICA Ω v19:** a browser workspace with a small time-series model and local LLM chat.

**Status: in development, not production-qualified.** The [status table](#status) separates what has been tested from what depends on your hardware.

## Quick start

You need Linux, Python 3.11 or newer, and Make. Install `qemu-system-x86` and `qemu-utils` to run guests.

```bash
python3 -m venv .venv
source .venv/bin/activate
make install
make api
```

In another terminal, `aether setup` prints the address that makes your account. Open it and you are in [the console](docs/CONSOLE.md).

### Run a guest

```bash
make host-check
make vm-disk     # blank 16 GiB disk; install an operating system on it first
make vm-run
```

QEMU uses KVM when `/dev/kvm` is accessible. Otherwise it falls back to software emulation, which is much slower.

## Install on Linux

Releases include a package that runs the Control Center as a service. See [Install on Linux](docs/INSTALL.md).

## Android and other ARM64 devices

Install the app from [Releases](https://github.com/myers-byte/Aesther/releases) and open it. The console opens by itself, signed in, and the microkernel starts from the first page. [Test your phone](docs/PHONE-TEST.md) has the steps.

Android does not give apps access to hardware virtualisation, so machines are emulated. The microkernel is quick; Linux takes minutes to start.

The control plane also runs in [Termux](https://termux.dev), for the [full test](docs/PHONE-TEST.md#3-the-full-test-in-termux-about-30-minutes) or your own changes.

On ARM64 Linux, use the quick start above with `qemu-system-arm`, `qemu-efi-aarch64` and `qemu-utils` installed. Guests use the host architecture by default; set `AETHER_VM_ARCH` to choose another.

## Technologies

Everything here is in the code and can be switched on. The [feature matrix](docs/FEATURE-MATRIX.md) also lists what is not built, and the [status table](#status) says how each was tested.

| Area | What you can use |
|---|---|
| Guest control | Live checkpoint, copy, trial, promote and rewind; self-healing; find when it broke; CPU hot-add; memory balloon; live disk growth; incremental backup; virtual network cable |
| Guest hardware | virtio-gpu screen, host-GPU rendering, random numbers, generation ID, watchdog, crash notice, shared folder, dedicated disk thread, TRIM |
| Guest security | TPM 2.0, Secure Boot, encrypted disks, isolated network, eBPF network fence |
| [Operating systems](docs/MACHINE-FILES.md) | Eleven from their own publishers, installers for others, compatible hardware for Windows, import from six disk formats and OVA |
| [Trust](docs/LEDGER.md) | Signed ledger, lineage, policies checked against the running process, usage budgets, post-quantum signatures |
| [For developers](sdk/README.md) | OpenAPI 3.1; libraries for C, C++, Common Lisp, Go, Python, Rust and TypeScript; Terraform, Kubernetes and Ansible; plugins in any language |
| [People](docs/CONSOLE.md) | Accounts with roles, access keys, guest links, shared consoles, audit trail |
| Networks | Private networks with rules in plain words; encrypted secrets for guests |
| Care | Vulnerability lookups, updates tried in a copy, alerts, OpenTelemetry traces, off-site backups locked against deletion, images in container registries |
| Resource slicing | CPU caps and pinning, disk speed limits, GPU and PCI passthrough, SR-IOV, NVIDIA MIG |
| MicroVMs | Managed Firecracker: start, pause, snapshot, restore, recover |
| Trusted boot | Signed kernel image, dm-verity root, measured boot, remote attestation |
| [AI](docs/AI-ENGINE.md) | Local models on CPU, NVIDIA CUDA, AMD ROCm or Vulkan, with measured automatic choice |
| Development and games | Studio with 43 languages, 2D and 3D starters, live preview, live guest screen |
| [Several machines](docs/SEVERAL-MACHINES.md) | Pairing over mutual TLS 1.3; jobs move when a machine disappears; running machines can be sent across; Intel, AMD and ARM64 mix |
| [Hardware tests](docs/PHONE-TEST.md) | `aether qualify` on computers and phones; reports signed by the phone's security chip; sensor noise and energy measured |
| Real time | PREEMPT_RT kernels, and `aether latency` to measure wake-up delays |
| Observation | `aether watch`: eBPF counters for every process |
| Planning | [Realm fabric](docs/ADAPTIVE-REALM-FABRIC.md) chooses a guest backend from what the host offers; [HYDRA](docs/AETHER-NATIVE-STACK.md) schedules small cooperative tasks |

## Optional services

```bash
cp .env.example .env    # set AETHER_OPERATOR_TOKEN, NATS_TOKEN and GRAFANA_ADMIN_PASSWORD
make compose-config
make compose-up
```

| Command | Starts |
|---|---|
| `make compose-agents` | Read-only, allowlisted agent tasks over NATS JetStream |
| `make compose-workers` | CPU worker: hashing, sums and ONNX inference |
| `make compose-ai` | Ollama on CPU |
| `make compose-observability` | Prometheus, Grafana, Loki, Tempo and OpenTelemetry |
| `make compose-down` | Stops everything and keeps the data volumes |

Published ports bind to loopback. Do not expose these services to the internet.

## Build the images

| Command | Result |
|---|---|
| `make os` | x86_64 Buildroot image, then a QEMU boot test |
| `make os-arm64` | AArch64 Buildroot image, then a QEMU boot test |
| `make desktop-image` | Debian/XFCE live ISO; needs sudo and Debian build tools |

## Status

| Area | Evidence | Still depends on you |
|---|---|---|
| Console, accounts, guest links, jobs, audit | Every page in a real browser on two sizes; a Linux machine made, used, copied and erased | Independent security review |
| Terraform provider, Kubernetes operator | Real OpenTofu; a real API server with a failover | Your cluster |
| Linux package | Installed, upgraded and removed on clean Ubuntu 24.04 machines, x86_64 and ARM64 | Other distributions |
| Guests on KVM | Booted, branched and promoted on x86_64; a processor loop ran within 5% of host speed | ARM64 KVM, your guest OS |
| Guest hardware and live controls | Real QEMU guests in CI | |
| Firecracker | Full lifecycle on KVM | Guest networking |
| Trusted boot and attestation | Real firmware and kernel, software TPM, five attacks | A physical TPM; your signing key |
| AI engine | Real model on CPU, and on Vulkan with a software driver | An NVIDIA, AMD or other GPU |
| Several machines | x86_64 and ARM64 nodes with separate network addresses, one emulated | Separate physical computers |
| Operating systems | Installed, copied and rewound on KVM: see the [feature matrix](docs/FEATURE-MATRIX.md) | Windows, with your licence |
| Faults | Killed, frozen, filled and corrupted while running | Power cuts on real disks |
| Self-healing | A real kernel crash, healed without a reboot | |
| Microkernel | Used in QEMU on four processors: files, network, programs, six attacks, crashed drivers | A physical board |
| Lattice | Real Linux forked six times on three emulated processor types | A physical board |
| Buildroot and desktop images | CI build and boot | Real hardware |
| GPU passthrough, SR-IOV, MIG | Checks tested against stand-ins | The hardware itself |
| Real-time delays | The tool works; cloud machines are not a fair test | A tuned physical machine |
| NATS queue, agent, CPU worker | Automated tests against live NATS | Your models |
| Observability | CI builds and scans the images | Dashboards and alerting |
| KubeVirt | Manifests and client tests only | A live cluster with KVM |
| Phone app | On emulated Android 14 with an Intel processor: started in 5 seconds; the microkernel used with both keyboards; Alpine Linux downloaded, started and online in 6 minutes | **Testing on your ARM64 phone** |
| Release signing | Real keys, signed app, altered files refused | Your keys |

**Not provided:** memory encryption (AMD SEV-SNP, Intel TDX), certified real-time guarantees, a certified entropy source, energy from thermal noise (physics does not allow it), an independent security review, and CPU mining. The [engineering register](docs/ENGINEERING-REGISTER.md) explains each. A guest cannot be faster than the computer it runs on. STOCHASTICA sensor data earns zero cryptographic entropy credit.

`GET /api/coverage` lists the status of every feature.

## Repository layout

| Path | Contents |
|---|---|
| `src/aether/` | Control plane: HTTP API, guests, Timelines, jobs, AI engine, pairing, attestation, observation |
| `ui/`, `stochastica/` | Console and STOCHASTICA workspace |
| `microkernel/` | Standalone ARM64 kernel, its drivers and the Lattice hypervisor |
| `os/` | Buildroot and Debian image definitions |
| `agents/`, `workers/` | JetStream services |
| `k8s/`, `compose.yaml` | Deployment and the Kubernetes operator |
| `grafana/`, `loki/`, `nats/`, `ollama/`, `prometheus/`, `tempo/` | Patched container images |
| `android/` | Phone app and the packer for its programs |
| `sdk/`, `terraform/` | Client libraries and Terraform provider |
| `scripts/`, `tests/`, `docs/` | Tooling, tests and [documentation](docs/README.md) |

## Contributing

Run `make verify` before opening a pull request. It checks lint, formatting, shell syntax, tests, documentation links and documented commands. State any hardware you tested on. Never commit credentials, guest disks or model weights.

Report security issues as described in [SECURITY.md](SECURITY.md).

## Licence

[MIT](LICENSE). Published system images also contain third-party software under its own licences; see [third-party software](docs/THIRD-PARTY-SOFTWARE.md).
