# Security

The API binds only to loopback. It has a fixed route set and allowlisted jobs; arbitrary shell execution is not exposed. QEMU defaults to TCG; KVM requires explicit opt-in and accessible /dev/kvm. This is a development scaffold, not a hardened multi-user hypervisor. Before network exposure add authentication, authorization, CSRF protection, TLS, rate limiting and audit logging. Secure Boot, TPM attestation, dm-verity, LUKS and agent sandboxing are not implemented.
