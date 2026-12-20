# Changelog

All notable changes to Aesther are documented here. Entries describe the integration candidate; a release is not considered published until its tagged release workflow and required verification gates pass.

## Unreleased — AETHER-VM Ω³ integration candidate

### Added
- STOCHASTICA Ω v19 cognition engineering UI, temporal cognition runtime, browser acceptance coverage, and integration with the AETHER runtime.
- AETHER-VM guest and fleet foundations for x86_64 and ARM64, QEMU/KVM with QEMU/TCG fallback, an x86_64 Debian Live desktop ISO, and K3s/KubeVirt deployment manifests. The K3s base plane supports ARM64; the current KubeVirt guest profile is x86_64 only.
- NATS JetStream orchestration with bounded task payloads, retries, persisted dead-letter streams, and explicit operator-approval boundaries.
- Canonical `make verify` execution in CI, including Python compilation, shell syntax checks, and the complete test suite.
- Immutable SHA-256 image references, dependency/secret/container scanning, and SPDX SBOM provenance workflow.

### Security and reliability
- Require NATS credentials for every control-plane, agent, and CPU-worker client; Kubernetes clients use the internal CA for TLS.
- Default the API container to loopback binding; remote binding requires explicit operator authorization and TLS outside the loopback-published Compose mode.
- Keep Ollama on the internal Compose network and do not deploy Redis in the current runtime stack.
- Validate worker task payloads, bound message sizes, and reject malformed tasks rather than retrying them indefinitely.

### Validation status
- The integration candidate remains release-gated. Consult the exact-head GitHub Actions runs and the merge report before treating any feature or hardware path as verified.
- KVM, GPU/VFIO, Secure Boot, TPM measured boot, dm-verity, and physical-device behavior require validation on the target hardware. QEMU/TCG CI does not prove those hardware capabilities.

### Rollback
- For QCOW2 guests, stop the VM and use `make vm-snapshot-create NAME=before-upgrade`; verify the backup, then restore with `make vm-snapshot-restore NAME=before-upgrade`. See [the runbook](docs/RUNBOOK.md) for the confirmation and integrity checks.
- `scripts/ostree-transaction.py` is an integration helper only. Production signed remotes and health-confirmed OSTree rollback are not complete and must not be treated as a production recovery guarantee.
- Retain persistent Compose/Kubernetes data volumes. Do not delete volumes or overwrite the previous bootable deployment during rollback.
