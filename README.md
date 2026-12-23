# AestherOS and AETHER-VM Ω³

A local control plane for QEMU/KVM virtual machines, with a browser dashboard, buildable Linux images and optional services around it.

- **Control Center:** a Python API and dashboard for guests, jobs, audit history and host telemetry.
- **[Timelines](docs/TIMELINES.md):** fork a running guest, try several changes at once, and promote the best one without a reboot.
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
```

Open **http://127.0.0.1:8787** and choose **Boot AetherOS**. The optional [companion app](android/README.md) reports device capabilities and opens the same page.

Android does not give apps access to hardware virtualisation, so guests run in software emulation. Expect a slow boot, and allow about 2 GB of free memory.

On ARM64 Linux, use the quick start above with `qemu-system-arm`, `qemu-efi-aarch64` and `qemu-utils` installed. Guests use the host architecture by default; set `AETHER_VM_ARCH` to choose another.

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
| API, dashboard, job queue, workspace, audit | Automated tests against a live server | |
| Linux package | Installed, upgraded and removed on clean Ubuntu 24.04 machines, x86_64 and ARM64 | Other distributions |
| VM create, start, pause, resume, stop, snapshot | Automated tests and QEMU emulation | KVM performance, your guest OS |
| Timelines: fork, trial, promote and rewind a running VM | Live AetherOS guests in emulation | KVM, large guests |
| Task queue, agent, CPU worker | Automated tests against live NATS | Your models |
| Buildroot and desktop images | CI build and emulated boot | Real hardware |
| ARM64 guests | AetherOS image booted through the VM manager, with networking, in emulation | A real phone; KVM on ARM64 hardware |
| Observability | CI builds and scans the images | Dashboards and alerting |
| Kubernetes, KubeVirt | Manifests and client tests only | A live cluster with KVM |
| GPU passthrough, real-time latency | Preflight checks only | Matching hardware |
| Secure Boot, TPM, dm-verity, LUKS, OSTree updates | Helpers only | Keys, devices and acceptance testing |
| Android app and Termux setup | App build, unit tests; launcher tested on Linux | Testing on your device |

Not provided: GPU inference, SR-IOV or MIG slicing, and managed Firecracker guests. STOCHASTICA sensor data earns zero cryptographic entropy credit, and no certification is claimed.

`GET /api/coverage` lists the status of every feature.

## Repository layout

| Path | Contents |
|---|---|
| `src/aether/` | Control plane: `api.py` (HTTP), `routes.py`, `vm.py`, `vmfleet.py`, `timelines.py`, `jobs.py`, `workers.py`, `workspace.py` |
| `ui/`, `stochastica/` | Dashboard and STOCHASTICA workspace |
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
