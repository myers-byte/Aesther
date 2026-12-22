# Grafana container builds

The Grafana runtime uses the official `grafana/grafana:nightly-distroless-slim` image, pinned by separate platform-specific manifest digests:

- AMD64 (default): `Dockerfile`
- ARM64: set `GRAFANA_DOCKERFILE=arm64/Dockerfile` in the untracked Compose `.env` file.

The distroless-slim distribution avoids the Alpine package-upgrade layer used by the previous image. The exact image is still subject to the repository's HIGH/CRITICAL Trivy gate; do not treat the upstream tag or its digest as proof that the image is clean until that scan passes.
