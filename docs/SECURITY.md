# Security model

The API is loopback-only and exposes no arbitrary shell command. Before network exposure add authentication, authorization, CSRF protection, TLS, rate limiting and audit logs. Threats include malicious guest images, compromised models, agent tool injection, container escape, VFIO reset faults and supply-chain compromise. Future agents require low privilege, namespaces/seccomp or microVM isolation, signed policy, tamper-evident logs and human approval for privileged operations.

Secure Boot, TPM attestation, dm-verity, LUKS, SELinux/AppArmor, Sigstore and SLSA are not implied by a green CI run; configure and verify each independently.
