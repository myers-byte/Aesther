# AETHER Adaptive Realm Fabric (ARF)

Contract: `aether.realm.fabric.v1`

ARF is the device-side admission and backend-negotiation layer that joins AETHER's
existing VM and worker planes without transferring host-kernel authority to the
guest. It is an additive composition, not a replacement for QEMU, KVM, OCI,
WASM, Android's scheduler, or the existing VMFleet lifecycle manager.

## Operating model

1. Observe device evidence: logical CPU count, available/total memory, Android
   thermal status, native CPU capabilities and read-only `/dev/kvm` access.
2. Negotiate a backend only when its complete prerequisites are present:
   - KVM microVM: accessible KVM + KVM-enabled packaged QEMU + validated guest image.
   - TCG microVM: packaged QEMU + validated guest image.
   - OCI: an actual OCI runtime is present.
   - WASM: an actual WASM runtime is present.
   - Native capsule: bounded in-process fallback, only when allowed.
3. Apply admission ceilings to worker count, operation count and a declared
   memory envelope. Critical thermal status reduces execution to one worker.
4. Execute only the backend that has a real adapter. The current Android APK
   has a native capsule adapter; it does not bundle QEMU, OCI or WASM.
5. Record admission/start/completion decisions in a bounded, deterministic,
   in-memory ECHO hash chain and publish its verified head with execution state.
6. Publish the selected backend, isolation class, budget and execution result
   to the local WebView dashboard.

## Android safety and capability truth

- Android remains the host kernel and retains scheduling, memory, thermal,
  driver and process authority.
- The native capsule runs cooperatively inside the app process. It is not an
  OCI container, microVM, separate address space or kernel security boundary.
- `memoryCeilingMiB` is an admission envelope, not a reservation or hard RSS
  limit. The current compute capsule does not allocate a guest RAM image.
- WebGL 2 is a verified GPU-rendered visualisation path. It is not represented
  as CUDA, Vulkan compute, OpenCL or a GPU hypervisor. CPU work is dispatched
  through JNI to native ARM64 workers.
- KVM is selected only if device access, a packaged QEMU binary and a validated
  guest image are all present. The current APK deliberately reports the latter
  two as absent; a readable KVM device alone is insufficient.
- The mobile ECHO journal is bounded to 128 retained events by default and
  remains in process memory. It is a tamper-evident hash chain, not durable
  storage or full process replay.
- No cgroups, cpusets, governors, IRQ affinity, partitions, boot chain, firmware
  or host kernel settings are modified.

## Host VM integration

On Linux hosts, the same backend vocabulary maps to the existing AETHER VMFleet
(QEMU/KVM or TCG), Cloud Hypervisor adapter, KubeVirt, libvirt observer and
standalone Firecracker preflight. Their lifecycle authorities remain separate:
ARF must never adopt an externally owned libvirt or KubeVirt guest. The current
Android APK and Linux VMFleet are related control-plane implementations, not
a claim that an Android process can control or host all Linux backends.

## Gates before enabling a true Android guest

1. Cross-compile and package a maintained QEMU AArch64 build for Android.
2. Verify its licensing, ABI dependencies, subprocess policy and storage layout.
3. Validate KVM on the exact handset and Android build; otherwise benchmark TCG
   under strict foreground thermal and memory budgets.
4. Package and checksum the ARM64 guest kernel/rootfs, boot it in an isolated
   app-private directory, and prove clean stop/restart.
5. Test guest-agent control, lifecycle cancellation, memory pressure, thermal
   throttling, crash recovery and battery impact on the physical device.
6. Only then advertise a microVM backend as available.

## Host-side integration

The Linux control plane exposes `GET /api/realm-fabric`. It combines the existing read-only hypervisor inventory, host telemetry, cgroup-v2 evidence and the configured VM disk path. It reports candidate backends for QEMU/KVM, QEMU/TCG, Cloud Hypervisor, Firecracker (only with explicit kernel + rootfs artifacts), KubeVirt, Kata, gVisor, OCI and Wasmtime. Cloud Hypervisor must pass its existing adapter preflight; a generic QEMU disk is not treated as a Cloud Hypervisor or Firecracker boot image. A CLI binary alone is only a candidate signal; the OCI daemon/service is deliberately not probed. Plans are marked `candidate_only` and `execution=not_started`. This endpoint never creates, starts, stops, adopts or migrates a guest.

The Android Kotlin policy is a separate device-side implementation of the same capability-first idea. It selects only the native capsule on the current APK because QEMU, OCI and WASM binaries are not packaged. Both paths preserve each backend's existing lifecycle authority.

## Validation

- `RealmFabricTest.kt`: backend negotiation, KVM prerequisites, TCG fallback,
  runtime preference, thermal throttling, low-memory denial and invalid IDs.
- `RealmJournalTest.kt`: deterministic canonical hashes, event ordering, bounded
  retention and chain verification.
- `test_android_device_contract.py`: verifies Android wiring, capability truth,
  no-host-mutation claims and WebGL control exposure.
- GitHub Actions builds the ARM64 APK and runs Kotlin unit tests. CI cannot prove
  the physical handset's WebView renderer, KVM access or sustained thermal
  behavior; those remain device acceptance gates.
