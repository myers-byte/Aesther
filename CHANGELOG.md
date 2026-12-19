# Changelog

All notable changes to Aesther are documented here. Entries describe the integration candidate; a release is not considered published until its tagged release workflow and required verification gates pass.

## Unreleased — AETHER-VM Ω³ integration candidate

### Added
- STOCHASTICA Ω v19 cognition engineering UI, temporal cognition runtime, browser acceptance coverage, and integration with the AETHER runtime.
- AETHER-VM guest and fleet foundations for x86_64 and ARM64, QEMU/KVM with QEMU/TCG fallback, desktop ISO, KubeVirt/K3s deployment manifests, and operational documentation.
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
- For source deployments, redeploy the previous verified Git tag and retain persistent Compose/Kubernetes data volumes.
- For OSTree-managed guests, use the documented deployment rollback path and verify the prior deployment before removing it.
- Do not delete persistent volumes or overwrite the previous bootable deployment during rollback.
