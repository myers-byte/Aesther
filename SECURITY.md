# Security

## Default exposure

- The application container defaults to binding the control API to `127.0.0.1`. Remote binding is disabled unless an operator explicitly sets `AETHER_ALLOW_REMOTE_BIND=1`.
- A non-loopback bind requires a non-empty `AETHER_OPERATOR_TOKEN`. Outside the Docker Compose loopback-published mode, it also requires readable `AETHER_TLS_CERT` and `AETHER_TLS_KEY` files; the server enforces TLS 1.2 or newer.
- Docker Compose publishes the control API on host loopback only. The container's private interface is not a public exposure boundary: the Compose exception requires the loopback-published flag, an allowlisted Host header, and operator bearer authentication for protected actions.
- The API checks the Host header against `AETHER_ALLOWED_HOSTS`, validates request origins, and compares operator bearer tokens using constant-time comparison. If the operator token is absent, protected operator actions fail closed.
- Do not publish the control API on `0.0.0.0` or a public interface without a private network boundary, TLS, a strong operator token, and an explicit review of the allowed-host configuration.


## API and operator queue

- Remote `/api/*` and `/metrics` GET requests require the operator Bearer token. Mutating requests enforce same-origin checks when an `Origin` header is present.
- The SQLite job queue is bounded: 1,000 active jobs by default (hard maximum 10,000), 5,000 terminal records by default, and 10,000 audit events by default. The queue uses WAL mode and a bounded 10-second busy timeout.
- Queue limits are configurable through `AETHER_MAX_ACTIVE_JOBS`, `AETHER_MAX_TERMINAL_JOBS`, and `AETHER_MAX_AUDIT_EVENTS`, subject to hard upper bounds. Queue overflow is rejected rather than silently dropping active work.
- The API does not expose arbitrary shell execution. Queued privileged operations remain operator-controlled; queue acceptance is not proof that a host action has executed.

## Messaging and model services

- NATS authentication is mandatory. Compose and Kubernetes deployments provide the NATS credential through a secret/environment variable; NATS client traffic uses TLS in the Kubernetes deployment.
- Ollama is attached to the internal Compose network and has no host-published port. Ollama does not provide application-level authentication by default; keep it isolated and do not attach it to a public or untrusted network.
- Redis is not part of the current runtime stack. Do not add it unless a concrete consumer requires it; any future Redis deployment must use authentication and private network isolation.

## Supply-chain controls

- External container images in Dockerfiles and deployment manifests must be pinned by immutable SHA-256 digest. Local images built from this repository are exempt from registry digest references.
- The supply-chain workflow runs Python dependency auditing, secret detection, filesystem/configuration scanning, and vulnerability scans of the digest-pinned images, and produces an SPDX SBOM with provenance attestation.
- A scan is not a guarantee of absence of vulnerabilities. Review findings, update affected components, and document any accepted residual risk with a clear rationale and owner.

## Hardware and host security boundaries

- QEMU defaults to TCG. KVM requires explicit enablement and an accessible `/dev/kvm`; GPU/VFIO, Secure Boot, TPM measured boot, dm-verity, LUKS, and physical-device paths are hardware/firmware-dependent. They must be verified on the target hardware before being described as operational.
- The control plane does not grant arbitrary shell execution. Host-mutating actions remain operator-controlled; worker task payloads are validated at the service boundary.
- Never commit real credentials, private keys, access tokens, or production environment files. Use `.env.example` placeholders and deployment secret stores.

## Reporting a vulnerability

Please do not publish exploitable details in a public issue. Report suspected vulnerabilities privately to the repository maintainers and include the affected commit, reproduction conditions, impact, and any available mitigation. Do not include live credentials or personal data in a report.

## Open finding: Grafana data source plugins

`make compose-observability` uses Grafana 13.4.1 with every unused bundled plugin removed. The two that remain, Prometheus 13.3.2 and Tempo 13.5.1, are compiled by Grafana Labs with Go 1.27.3 and still carry HIGH findings fixed in Go 1.27.5 and `golang.org/x/net` 0.64.0. Grafana refuses plugins whose signature has been modified, so they cannot be rebuilt here.

The supply-chain gate therefore stays red until Grafana Labs publishes rebuilt plugins. The finding is not suppressed. Grafana is optional and published on loopback only.
