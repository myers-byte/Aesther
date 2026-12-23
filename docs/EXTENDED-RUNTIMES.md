# Extended runtime integrations

Seven bounded integrations are now represented by executable host tooling. These helpers are opt-in and do not install host packages, alter boot parameters, provision secrets, or silently mutate storage.

1. **Cloud Hypervisor:** `bash scripts/platform-runtime.sh cloud-hypervisor KERNEL DISK [VCPUS] [MEM_MIB]`. Requires installed Cloud Hypervisor and accessible KVM; no TCG fallback.
2. **Firecracker:** the Control Center manages one microVM; see [the virtual machine](VIRTUAL-MACHINE.md). The older launcher is `bash scripts/platform-runtime.sh firecracker KERNEL ROOTFS [VCPUS] [MEM_MIB]`. Uses a local API socket and requires Firecracker, curl, jq and KVM. TAP/network setup is external.
3. **Virtio-fs:** `bash scripts/platform-runtime.sh virtiofs DIRECTORY SOCKET`. Starts virtiofsd with chroot sandboxing. Guest mount and VM vhost-user wiring are operator-configured.
4. **cgroup v2 enforcement:** `sudo python scripts/cgroup_run.py --profile balanced -- COMMAND ARGS...`. Creates a per-process leaf with CPU, memory and PID limits; requires delegated/root controller access and does not modify parent limits.
5. **AI model registry:** `python scripts/model_registry.py`. Local-only manifest, mandatory SHA-256 and path/format checks. No remote downloads or model-serving claim.
6. **Transactional updates:** `bash scripts/platform-runtime.sh update-status`, `ostree-stage REMOTE REF`, `rauc-info BUNDLE` or `rauc-install BUNDLE`. Requires a provisioned OSTree/RAUC target; reboot is never automatic.
7. **Secure boot/integrity:** `secure-boot-check`, `build-uki KERNEL INITRD CMDLINE OUTPUT KEY CERT` or `verity-format DATA HASH`. UKI signing requires operator-owned key/certificate. dm-verity formatting is destructive and requires `AETHER_CONFIRM_DESTRUCTIVE=YES`.

## Validation boundary

Portable CI can test input policy, model digest verification and script syntax. Cloud Hypervisor boot, virtiofs guest mounts, actual cgroup controller enforcement, and OSTree/RAUC rollback still require target-host validation. Firecracker, signed boot, dm-verity and TPM quotes are tested in CI; see [trusted boot](TRUSTED-BOOT.md). Never commit signing keys or production model files.
