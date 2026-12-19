# AestherOS and AETHER-VM Ω³ Operations Manual

This guide covers the software and operational paths currently present in the repository. Run commands from the repository root unless a section says otherwise. Consult the linked component documents for detailed contracts and hardware gates.

## 1. Product map and status

- **AestherOS** is the operating-system and platform project.
- **AETHER-VM Ω³** provides the VMFleet, host control plane and orchestration.
- **Control Center** is the local Python API and browser dashboard.
- **VMFleet** manages AETHER-owned QEMU guests. It does not adopt libvirt or KubeVirt guests.
- **AetherOS Buildroot** is the compact development/appliance guest; **Debian/XFCE Live** is a separate graphical image workflow.
- **STOCHASTICA Ω v19** is the temporal-cognition and engineering workspace.
- **Android companion** is an app hosted by Android, not a replacement OS or hypervisor.

Use `GET /api/coverage` and the Control Center's **Integration audit** for status. “Implemented” means repository code and tests exist; it does not prove deployment or hardware qualification. “Partial”, “hardware_gated” and “not_implemented” must remain distinct.

## 2. Host requirements

A Linux 64-bit development host is recommended, with Python 3, Bash, Git, GNU Make and adequate free disk space. Install QEMU system tools and `qemu-img` for VM operation. Docker Engine plus the Compose plugin is needed only for Compose profiles. Buildroot and Debian Live have additional build dependencies.

Check KVM availability:

```bash
test -c /dev/kvm && ls -l /dev/kvm
grep -Eoc '(vmx|svm)' /proc/cpuinfo
lsmod | grep -E '^kvm'
```

These are preliminary checks. Firmware virtualisation, kernel support, permissions and the execution environment must all permit access to `/dev/kvm`. Run `make host-check` for the repository preflight. QEMU TCG is the portable fallback when KVM is unavailable; it is slow and not a gaming accelerator.

## 3. Install and run the Control Center

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install --upgrade pip
make install
make verify
export AETHER_OPERATOR_TOKEN="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
make api
```

Open http://127.0.0.1:8787. Keep the token private and in the API process environment. The API binds to loopback by default. Do not expose it publicly without a reviewed TLS and authentication deployment.

Useful read-only API surfaces:

| Endpoint | Function |
|---|---|
| `GET /api/health` | Service health |
| `GET /api/host` | Host telemetry |
| `GET /api/capabilities` | Capability evidence |
| `GET /api/resources` | cgroup-v2 resource observations |
| `GET /api/topology` | CPU topology, capacity and locality |
| `GET /api/cpu/features` | ISA features common to the allowed CPU set |
| `GET /api/hypervisors` | Versioned backend inventory |
| `GET /api/realm-fabric` | Backend candidate and admission observations |
| `GET /api/coverage` | Evidence-based implementation matrix |
| `POST /api/placement/plan` | Authenticated simulation-only placement proposal |

Placement proposals do not change affinity, cgroups, IRQ routing, governors or guest vCPU pinning. The API does not provide arbitrary shell execution.

## 4. Optional Docker Compose services

Create a local environment file and generate independent credentials:

```bash
cp .env.example .env
python3 -c 'import secrets; print(secrets.token_hex(32))'
```

Set `AETHER_OPERATOR_TOKEN` to one value and `NATS_TOKEN` to a different value. Set a unique `GRAFANA_ADMIN_PASSWORD` before enabling observability. Never commit `.env`.

```bash
make compose-config
make compose-up
make compose-agents
make compose-workers
make compose-ai
make compose-observability
```

Start only the profiles you need. Agents and workers require NATS authentication. The agent toolset is allowlisted and read-only; privileged requests are audit/approval events, not executed host actions. CPU workers perform bounded SHA-256, integer-sum and ONNX tasks using `CPUExecutionProvider`; there is no GPU inference worker.

For local language generation, set `AETHER_OLLAMA_MODEL` in `.env`, start `make compose-ai`, then pull the selected model, e.g.:

```bash
docker compose exec ollama ollama pull qwen2.5:1.5b
```

The model name must match the configured local model. Ollama is optional and local; this integration does not use cloud inference. Stop services with `make compose-down`. Named data volumes are retained.

All published service ports are loopback-bound. Do not expose NATS, Ollama, Grafana, Prometheus, Loki, Tempo or the Control Center directly to the public internet.

## 5. VM operations

### Create and boot a guest

```bash
make host-check
make vm-disk
make vm-run
```

`make vm-disk` creates a blank 16 GiB QCOW2 disk at `build/aether-guest.qcow2`. It is not bootable until an operating system is installed. The launcher selects KVM when accessible and otherwise uses TCG. Check disk architecture, firmware and permissions if boot fails.

### Multi-architecture launch

```bash
make vm-multiarch
```

QEMU system-emulator selection supports x86_64, AArch64 and RISC-V64. The disk must already contain a compatible bootable OS and firmware. This is emulator support, not proof that native AetherOS images exist for all three architectures.

### Snapshot and restore

```bash
make vm-snapshot-list
make vm-snapshot-create NAME=before-change
make vm-snapshot-restore NAME=before-change
```

Stop the guest before offline snapshot operations. Restore replaces the current disk state; make an independent backup first. Verify the restored guest before using it. A QCOW2 snapshot is not a deterministic replay of guest execution.

### Cloud-init provisioning

Prepare a directory with reviewed `user-data` and optional `meta-data` / `network-config` files:

```bash
make cloud-init-seed DIR=./cloud-init
AETHER_DISK=build/aether-guest.qcow2 AETHER_CLOUD_INIT_DIR=./cloud-init make vm-run
```

The guest must already contain cloud-init with NoCloud enabled. A seed ISO does not install an OS. Use a unique instance ID for each VMFleet guest. Never commit private keys or passwords. See [Cloud-init details](CLOUD-INIT.md).

### Hypervisor boundaries

- QEMU VMFleet owns lifecycle for AETHER-managed local guests.
- libvirt is a read-only external observer.
- KubeVirt remains controlled by Kubernetes and its scoped adapter.
- Cloud Hypervisor has an optional limited single-instance adapter requiring KVM, executable, kernel and raw rootfs; networking, snapshots and migration are not provided by that adapter.
- Firecracker remains a standalone preflight/launcher path, not a VMFleet-managed backend.

Inventory does not imply adoption, cross-backend migration or shared lifecycle authority. See [Hypervisor contract](HYPERVISOR-CONTRACT.md).

## 6. Build AetherOS

### Buildroot x86_64 and ARM64

```bash
make os
make os-arm64
```

The x86_64 Buildroot target builds the compact appliance/development image and runs QEMU TCG boot acceptance. The ARM64 target builds a separate guest and runs its boot acceptance. Neither is a device-flashable Android replacement. The Linux 6.12.y PREEMPT_RT fragment requires final merged-config inspection and target measurements before any RT claim.

### Debian/XFCE desktop Live ISO

On a Debian-family build host:

```bash
sudo apt update
sudo apt install live-build debootstrap squashfs-tools xorriso isolinux syslinux-common e2fsprogs
make desktop-image
```

The GitHub Actions **AetherOS desktop ISO** workflow is a separate build path. Verify the ISO checksum, BIOS/UEFI assets and QEMU/TCG boot behavior. Test desktop startup, networking, storage and persistence. A persistent Live ISO is not an installed Debian system. Physical hardware acceptance is an additional gate.

## 7. Gaming and VFIO

```bash
make gaming
make gaming-vm
```

The gaming guest must have a bootable OS. TCG is not suitable for high-performance gaming.

GPU passthrough requires firmware/kernel IOMMU support, safe complete IOMMU groups, device reset support, vfio-pci preparation and explicit PCI IDs. Inspect every function in the group and ensure no host-critical display, storage or network device is detached. Prepare a host recovery route first. The launcher validates configuration but does not automatically unbind drivers or change boot parameters. SR-IOV, MIG and vGPU orchestration are not implemented. See [Gaming VM](GAMING-VM.md).

## 8. Real-time and CPU topology

CPU topology, NUMA/cache observations and ISA intersections are read-only. Placement remains simulation-only.

A PREEMPT_RT fragment or boot argument alone does not provide hard real-time behavior. Boot a compatible kernel, record kernel/firmware/topology/IRQ/power details, reserve housekeeping resources, run cyclictest under representative load and record latency distributions and maximum latency. Run:

```bash
sudo make rt-bench
```

only on a prepared target. Do not copy Intel-specific flags to AMD or ARM. Bound real-time priorities to avoid starving the host. Hard real-time claims require driver, firmware and hardware analysis. See [Real-time engineering](REALTIME.md).

## 9. Kubernetes and KubeVirt

### K3s base deployment

The reference deployment is self-hosted K3s with containerd. It requires systemd, root access for bootstrap, registry/release network access, kubectl, OpenSSL, Buildah or Docker as an image builder and a StorageClass.

```bash
sudo make k3s-bootstrap
sudo install -d -m 0700 "$HOME/.kube"
sudo cp /etc/rancher/k3s/k3s.yaml "$HOME/.kube/config"
sudo chown "$(id -u):$(id -g)" "$HOME/.kube/config"
chmod 0600 "$HOME/.kube/config"
export KUBECONFIG="$HOME/.kube/config"
export AETHER_OPERATOR_TOKEN="$(python3 -c 'import secrets; print(secrets.token_urlsafe(48))')"
sudo -E bash scripts/k8s-deploy.sh
kubectl -n aether-system get pods,services,pvc
```

The deployment creates credentials and internal TLS material, applies restricted workloads and waits for rollouts. It does not expose public Ingress or grant pods host KVM/VFIO access. The supplied single-node etcd profile is not HA; export and test off-host backups.

### KubeVirt desktop guest

KubeVirt requires eligible x86_64 KVM nodes, CDI, storage and a compatible guest artifact:

```bash
make kubevirt-install
make virtctl-install
export PATH="$HOME/.local/bin:$PATH"
make desktop-image
make kubevirt-guest
make kubevirt-verify
```

Use `virtctl vnc aetheros-desktop -n aether-vms` for local VNC access and `virtctl console aetheros-desktop -n aether-vms` for serial console. Browser-embedded VNC is not implemented. Do not publish VNC, SSH or CDI upload endpoints.

Live migration is disabled by default and requires at least two eligible KVM nodes, shared RWX storage, compatible CPU/machine settings and node-to-node migration networking. Single-node clusters cannot meet this gate. See [Kubernetes](KUBERNETES.md) and [KubeVirt](KUBEVIRT.md).

## 10. STOCHASTICA Ω v19

STOCHASTICA uses a shared 32-state temporal reservoir and a 33-parameter RLS readout (bias plus 32 state weights). It retains a bounded 4,096-sample window, uses monotonic sample IDs, persists model state and reports UNTRAINED, WARMING or TRAINED_UNQUALIFIED. Training count is not an accuracy guarantee.

Feature ingestion uses same-origin `POST /stochastica/features`. Cognition endpoints are:
- `GET /stochastica/cognition/status`
- `POST /stochastica/cognition/train`
- `POST /stochastica/cognition/chat`

The optional chat calls a configured local Ollama model with bounded context and compute settings. Its evidence/contradiction review is finite, not unbounded recursion; it does not execute tools or control the host.

**Entropy boundary:** clock, compute, microphone, motion, touch, camera and magnetometer observations are model inputs only and receive zero cryptographic entropy credit. Fortuna reseed credit is supplied by the operating-system CSPRNG only. No SP 800-90B, FIPS or physical-entropy certification is claimed. See [STOCHASTICA cognition](STOCHASTICA-COGNITION.md).

## 11. Android companion

Requirements: JDK 17, Android SDK platform 35, NDK 27.0.12077973 and CMake 3.22.1.

```bash
cd android
gradle assembleDebug
adb install -r app/build/outputs/apk/debug/app-debug.apk
adb shell am start -n com.aether.device.debug/com.aether.device.MainActivity
```

Verify WebGL 2 context/renderer, refresh telemetry and run the native CPU self-test. Record device build, WebView version and renderer. Android remains the host kernel and controls scheduling, memory and thermals. The app's native capsule is cooperative in-process execution, not a VM/container. The APK does not bundle QEMU, OCI or WASM. See [Android README](../android/README.md).

## 12. Observability, backups and security

Start observability with `make compose-observability`. The local profile includes Prometheus (9090), Grafana (3000), Loki (3100), Tempo (3200) and OTLP (4317/4318). Confirm services and data sources before relying on dashboards.

Before upgrades, stop affected guests/services and back up QCOW2 disks, SQLite state, STOCHASTICA model files, NATS data and Kubernetes etcd snapshots as applicable. Verify backup checksums and test restoration. Snapshots are not independent backups.

Security rules:
1. Keep the API loopback-only unless remote access has been explicitly designed.
2. Remote binding requires operator authentication, TLS 1.2+, certificate/key files and exact allowed hosts.
3. Keep all secrets independent; never commit `.env`, tokens or private keys.
4. Do not publicly expose NATS, Ollama, dashboards, VNC or CDI upload proxy.
5. Treat guest images, cloud-init configuration and models as untrusted.
6. Preserve container non-root/read-only/capability restrictions and network policies.
7. Do not enable VFIO or host-affecting configuration without a tested recovery path.
8. Do not claim Secure Boot, TPM attestation, dm-verity, LUKS, SELinux/AppArmor, signed OS updates or FIPS/entropy certification unless separately configured and evidenced.

The OSTree transaction commands are integration surfaces; production signed remotes and health-confirmed rollback are not claimed complete. See [Security model](SECURITY.md).

## 13. Troubleshooting

| Problem | First checks |
|---|---|
| API fails to start | Activate venv, run `make install`, check port 8787 and token environment |
| Unauthorized response | Ensure the client token matches the API process token; restart after changing it |
| QEMU launch fails | Run `make host-check`; check QEMU binary, disk path, permissions and guest architecture |
| KVM unavailable | Check firmware, kernel modules and `/dev/kvm`; use TCG for smoke tests |
| Guest will not boot | Confirm disk is not blank and firmware/architecture match the guest |
| Compose service exits | Run `make compose-config`, inspect `.env` and review `docker compose logs` |
| Ollama chat unavailable | Confirm AI profile, model download and exact configured model name |
| ISO build/boot failure | Inspect live-build dependencies, xorriso assets, checksum and QEMU boot logs |
| KubeVirt VM pending | Inspect KVM schedulable nodes, DataVolume/PVC phases, storage events and RBAC |
| Android WebGL unavailable | Check WebView provider/version and WebGL 2 support; record renderer |
| RT latency unstable | Record kernel, IRQ routing, power/thermal state and representative workload |

## 14. Technology inventory and maturity

| Technology | Repository status and qualification boundary |
|---|---|
| Linux, Buildroot, Debian Live, systemd | Buildroot and Debian Live paths; Yocto remains a product-distro candidate |
| QEMU, KVM, TCG, QMP, QCOW2, virtio | Primary VM path; KVM host-dependent |
| AArch64, RISC-V64 | QEMU emulator selection; native AetherOS image availability is separate |
| K3s, Kubernetes, containerd, KubeVirt, CDI | Optional self-hosted deployment; KubeVirt requires KVM and storage |
| NATS JetStream | Optional authenticated task bus with bounded consumers |
| Ollama, ONNX Runtime | Optional local Ollama and CPU-only ONNX worker |
| Prometheus, Grafana, Loki, Tempo, OpenTelemetry | Optional local observability stack |
| PREEMPT_RT, cyclictest, cgroup v2, NUMA | RT measurement and read-only host discovery; no automatic placement actuation |
| VFIO, IOMMU, Vulkan, CUDA, ROCm, SR-IOV, MIG, vGPU | Platform-dependent; no GPU inference or MIG/SR-IOV orchestration |
| Cloud Hypervisor, Firecracker, libvirt | Limited Cloud Hypervisor adapter, standalone Firecracker path, read-only libvirt observer |
| OSTree, RAUC, dm-verity, UKI, Secure Boot, TPM, LUKS | Integration/architecture work; production provisioning and attestation gates remain |
| seccomp, Landlock, SELinux, AppArmor, eBPF | Selective security integration and architecture; do not assume all are enabled |
| Fortuna, OS CSPRNG, SHA-3, temporal reservoir, RLS | STOCHASTICA integration; no formal entropy/cryptographic certification |
| Android, JNI, ARM64, WebView, WebGL 2 | Companion app; not a replacement OS or packaged VM |
| SPDX SBOM and GitHub provenance | CI artifacts when exact-head workflow succeeds; verify attestation independently |

## 15. Related documentation

[Main README](../README.md) · [Architecture](ARCHITECTURE.md) · [Next-generation architecture](AETHER-NEXT-GEN-ARCHITECTURE.md) · [Adaptive Realm Fabric](ADAPTIVE-REALM-FABRIC.md) · [Integration matrix](INTEGRATION-MATRIX.md) · [Function catalogue](FUNCTION-CATALOG.md) · [Engine registry](ENGINE-REGISTRY.md) · [Real-time](REALTIME.md) · [Gaming VM](GAMING-VM.md) · [Multi-architecture](MULTIARCH.md) · [Kubernetes](KUBERNETES.md) · [KubeVirt](KUBEVIRT.md) · [Cloud-init](CLOUD-INIT.md) · [STOCHASTICA](STOCHASTICA-COGNITION.md) · [Android](../android/README.md)
