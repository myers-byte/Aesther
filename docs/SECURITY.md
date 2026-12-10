# Security model

The control API binds to loopback by default. A non-loopback bind is refused unless the operator explicitly sets `AETHER_ALLOW_REMOTE_BIND=1`, supplies a non-empty `AETHER_OPERATOR_TOKEN`, and provides existing TLS certificate and private-key files through `AETHER_TLS_CERT` and `AETHER_TLS_KEY`. Remote API sockets are wrapped in TLS 1.2 or newer. Set `AETHER_ALLOWED_HOSTS` to the exact DNS names or IP addresses accepted in the HTTP Host header.

All remote `/api/*` and `/metrics` GET requests require the same Bearer token as POST operations. POST operations also enforce same-origin checks when an Origin header is present. The SQLite operator queue is bounded (default 1,000 active jobs) and rejects overflow with HTTP 429; the audit table retains the latest 10,000 events by default. Operators can tune `AETHER_MAX_ACTIVE_JOBS` and `AETHER_MAX_AUDIT_EVENTS` within hard upper bounds. Keep TLS private keys outside the repository, restrict their filesystem permissions, rotate operator tokens, and terminate remote access at a trusted reverse proxy or VPN where possible. Do not expose NATS, Redis, Ollama, Grafana or other internal service ports directly.

The API exposes no arbitrary shell command. Privileged host actions remain disabled; queued actions are not equivalent to executed actions. Threats include malicious guest images, compromised models, agent tool injection, container escape, VFIO reset faults and supply-chain compromise. Future agents require low privilege, namespaces/seccomp or microVM isolation, signed policy, tamper-evident logs and human approval for privileged operations.

Secure Boot, TPM attestation, dm-verity, LUKS, SELinux/AppArmor, Sigstore and SLSA are not implied by a green CI run; configure and verify each independently.
