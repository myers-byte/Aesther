# AestherOS and AETHER-VM Ω³

A local control plane for QEMU/KVM virtual machines, with a browser dashboard, buildable Linux images and optional services around it.

- **Control Center:** a Python API and dashboard for guests, jobs, audit history and host telemetry.
- **[The virtual machine](docs/VIRTUAL-MACHINE.md):** 34 technologies for guests, from live branching and self-healing to microVMs that restore in milliseconds.
- **Studio:** write pages, games and scripts with a live preview, run code in a throwaway copy of a guest, use a guest's screen, and chat with a local AI model.
- **[Trusted boot](docs/TRUSTED-BOOT.md):** an AetherOS image that starts only if nobody has changed it, and can prove what it started.
- **[Any operating system](docs/MACHINE-FILES.md):** one small file describes a guest. AETHER downloads the system, checks it and starts it.
- **[Signed history](docs/LEDGER.md):** every change to a guest is recorded, and rewriting the past can be proved.
- **[Lattice](docs/LATTICE.md):** a new ARM64 hypervisor in Rust, in which a running computer can fork itself.
- **[Microkernel](microkernel/README.md):** a standalone ARM64 kernel in Rust, with drivers that recover from crashes.
- **AetherOS:** Buildroot appliance images (x86_64, AArch64) and a Debian/XFCE live desktop ISO.
- **STOCHASTICA Ω v19:** a browser workspace with a small time-series model and local LLM chat.
- **Optional services:** NATS task queue, CPU worker, agent orchestrator, Ollama, observability, Kubernetes and KubeVirt.
- **Android and ARM64:** run the Control Center and an ARM64 guest on a phone, with a companion app.

**Status: in development, not production-qualified.** The [status table](#status) separates what has been tested from what depends on your hardware.

## Quick start

You need Linux, Python 3.11 or newer, and Make. Install `qemu-system-x86` and `qemu-utils` to run guests.

```bash
python3 -m venv .venv
source .venv/bin/activate
make install
make verify

export AETHER_OPERATOR_TOKEN="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
echo "$AETHER_OPERATOR_TOKEN"   # paste this into the dashboard
make api
```

Open **http://127.0.0.1:8787**. Reading works without the token on loopback. Every action needs it.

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

The Control Center runs in [Termux](https://termux.dev) without root. Install Termux from F-Droid, then:

```bash
pkg install -y git
git clone https://github.com/myers-byte/Aesther && cd Aesther
bash scripts/android-termux.sh setup
bash scripts/android-termux.sh image    # needs a published release
bash scripts/android-termux.sh token    # paste this into the dashboard
bash scripts/android-termux.sh start
bash scripts/android-termux.sh test     # check everything on this phone
```

Open **http://127.0.0.1:8787** and choose **Boot AetherOS**. The optional [companion app](android/README.md) tests the phone's real hardware and opens the same page. [Test your phone](docs/PHONE-TEST.md) has the steps.

Android does not give apps access to hardware virtualisation, so guests run in software emulation. Expect a slow boot, and allow about 2 GB of free memory.

On ARM64 Linux, use the quick start above with `qemu-system-arm`, `qemu-efi-aarch64` and `qemu-utils` installed. Guests use the host architecture by default; set `AETHER_VM_ARCH` to choose another.

## Technologies

Everything here is in the code and can be switched on. The [status table](#status) says how each was tested.

| Area | What you can use |
|---|---|
| Guest control | Live checkpoint, copy, trial, promote and rewind; self-healing; find when it broke; CPU hot-add; memory balloon; live disk growth; incremental backup; virtual network cable |
| Guest hardware | virtio-gpu screen, host-GPU rendering, random numbers, generation ID, watchdog, crash notice, shared folder, dedicated disk thread, TRIM |
| Guest security | TPM 2.0, Secure Boot, encrypted disks, isolated network, eBPF network fence |
| [Operating systems](docs/MACHINE-FILES.md) | Eleven from their own publishers, installers for others, compatible hardware for Windows, import from six disk formats and OVA |
| [Trust](docs/LEDGER.md) | Signed ledger, lineage, policies checked against the running process, usage budgets, post-quantum signatures |
| [For developers](sdk/README.md) | OpenAPI 3.1; Python, TypeScript, Go and Rust libraries; Ansible module |
| Resource slicing | CPU caps and pinning, disk speed limits, GPU and PCI passthrough, SR-IOV, NVIDIA MIG |
| MicroVMs | Managed Firecracker: start, pause, snapshot, restore, recover |
| Trusted boot | Signed kernel image, dm-verity root, measured boot, remote attestation |
| [AI](docs/AI-ENGINE.md) | Local models on CPU, NVIDIA CUDA, AMD ROCm or Vulkan, with measured automatic choice |
| Development and games | Studio with 2D and 3D starters, live preview, code runs in guest copies, live guest screen |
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
| API, dashboard, Studio, job queue, workspace, audit | Automated tests against a live server and browser | |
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
| Microkernel | Boots in QEMU, contains six attacks, restarts four crashed drivers | A physical board |
| Lattice | Real Linux forked six times on three emulated processor types | A physical board |
| Buildroot and desktop images | CI build and boot | Real hardware |
| GPU passthrough, SR-IOV, MIG | Checks tested against stand-ins | The hardware itself |
| Real-time delays | The tool works; cloud machines are not a fair test | A tuned physical machine |
| NATS queue, agent, CPU worker | Automated tests against live NATS | Your models |
| Observability | CI builds and scans the images | Dashboards and alerting |
| Kubernetes, KubeVirt | Manifests and client tests only | A live cluster with KVM |
| Android app and Termux setup | App tested on emulated Android 14; launcher and its tests run on Linux | **Testing on your phone** |
| Release signing | Real keys, signed app, altered files refused | Your keys |

**Not provided:** memory encryption (AMD SEV-SNP, Intel TDX), certified real-time guarantees, a certified entropy source, energy from thermal noise (physics does not allow it), an independent security review, and CPU mining. The [engineering register](docs/ENGINEERING-REGISTER.md) explains each. A guest cannot be faster than the computer it runs on. STOCHASTICA sensor data earns zero cryptographic entropy credit.

`GET /api/coverage` lists the status of every feature.

## Repository layout

| Path | Contents |
|---|---|
| `src/aether/` | Control plane: HTTP API, guests, Timelines, jobs, AI engine, pairing, attestation, observation |
| `ui/`, `stochastica/` | Dashboard, Studio and STOCHASTICA workspace |
| `microkernel/` | Standalone ARM64 kernel, its drivers and the Lattice hypervisor |
| `os/` | Buildroot and Debian image definitions |
| `agents/`, `workers/` | JetStream services |
| `k8s/`, `compose.yaml` | Deployment |
| `grafana/`, `loki/`, `nats/`, `ollama/`, `prometheus/`, `tempo/` | Patched container images |
| `android/` | Companion app |
| `scripts/`, `tests/`, `docs/` | Tooling, tests and [documentation](docs/README.md) |

## Contributing

Run `make verify` before opening a pull request. It checks lint, formatting, shell syntax, tests, documentation links and documented commands. State any hardware you tested on. Never commit credentials, guest disks or model weights.

Report security issues as described in [SECURITY.md](SECURITY.md).

## Licence

[MIT](LICENSE). Published system images also contain third-party software under its own licences; see [third-party software](docs/THIRD-PARTY-SOFTWARE.md).
