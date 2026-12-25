#!/usr/bin/env bash
# Install every language the Studio offers in a fresh Debian, then build and run each sample.
set -euo pipefail
cd "$(dirname "$0")/.."
packages="$(PYTHONPATH=src python3 -c 'from aether.languages import developer; print(*developer()["packages"])')"
docker run --rm -v "$PWD/src/aether/languages.py:/languages.py:ro" "${AETHER_DEBIAN:-debian:13}" bash -c "
  set -e; export DEBIAN_FRONTEND=noninteractive
  apt-get update -q >/dev/null && apt-get install -qy --no-install-recommends $packages >/dev/null 2>/tmp/log || { tail -20 /tmp/log; exit 1; }
  python3 /languages.py"
