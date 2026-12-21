# Grafana container builds

The Grafana security rebuild is pinned separately for each supported architecture:

- AMD64 (default): `Dockerfile`
- ARM64: set `GRAFANA_DOCKERFILE=arm64/Dockerfile` in the untracked Compose `.env` file.

Both images use the upstream 2026-12-18 Grafana uses the official `grafana/grafana:nightly-distroless-slim` image, pinned by platform-specific manifest digest. The AMD64 and ARM64 Dockerfiles are kept separate so the selected image matches the host architecture. This slim runtime omits optional bundled datasource plugin executables that were flagged in the previous image scan; the required Prometheus and Tempo datasource functionality is provided by Grafana's built-in integrations.
