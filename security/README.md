# Security plane

Implemented: loopback-only API binding, request-size limit, fixed job allowlist, no shell execution, bounded VM parameters and refusal to overwrite existing disks.

Missing for production: user authentication, role-based authorization, TLS, CSRF protection, signed artifacts, TPM measured boot, Secure Boot, dm-verity, LUKS policy, SELinux/AppArmor policy and OPA enforcement. Do not expose the API to untrusted networks.
