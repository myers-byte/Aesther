# Security model and limitations
The current local API binds to loopback. Keep it off untrusted networks. Add authentication, authorization, CSRF protections, TLS, rate limiting and audit storage before remote exposure.
Agent tools must be capability-scoped, allowlisted, sandboxed and logged. Privileged changes require explicit human approval. Secure Boot, TPM attestation, dm-verity, LUKS and signed update enforcement remain unimplemented until boot-chain and rollback tests pass.
