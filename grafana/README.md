# Grafana container builds

The Grafana security rebuild is pinned separately for each supported architecture:

- AMD64 (default): `Dockerfile`
- ARM64: set `GRAFANA_DOCKERFILE=arm64/Dockerfile` in the untracked Compose `.env` file.

Both images use the upstream 2026-12-18 Grafana 13.4.0 nightly build because the stable 13.4.0 image contained HIGH-severity Go standard-library and `golang.org/x/net` findings in the AETHER Trivy run. The nightly image references are pinned to their published platform manifest digests and are scanned by the supply-chain workflow.

This is a security rebuild, not a claim that the nightly tag is a stable release. Replace both platform references with the corresponding digest-pinned stable Grafana release as soon as upstream publishes one containing the required Go and `x/net` fixes. Do not remove or lower the HIGH/CRITICAL Trivy gate.
