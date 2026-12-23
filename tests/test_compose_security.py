from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def test_compose_enforces_nats_auth_in_base_and_hardening_overlay_only_adds_network_isolation():
    base = yaml.safe_load((ROOT / "compose.yaml").read_text())
    hardening = yaml.safe_load((ROOT / "compose.hardening.yaml").read_text())
    assert "redis" not in base["services"]
    assert "ports" not in base["services"]["ollama"]
    ollama = base["services"]["ollama"]
    assert ollama["image"] == "aether-ollama:local"
    ollama_dockerfile = (ROOT / "ollama/Dockerfile").read_text(encoding="utf-8")
    assert (
        "chainguard/wolfi-base:latest@sha256:08fde33c72c0d405d41a7176291e445d12572ce9adc8fe494aa0be6e92f826a5"
        in ollama_dockerfile
    )
    assert "ollama-linux-amd64.tar.zst" in ollama_dockerfile
    assert "ollama-linux-arm64.tar.zst" in ollama_dockerfile
    assert "sha256sum --check --strict" in ollama_dockerfile
    assert "NVIDIA_VISIBLE_DEVICES=all" in ollama_dockerfile
    assert "ollama/ollama:" not in ollama_dockerfile
    assert ollama["build"]["context"] == "./ollama"
    assert ollama["depends_on"]["ollama-data-init"]["condition"] == "service_completed_successfully"
    assert base["services"]["ollama-data-init"]["user"] == "0:0"
    assert base["services"]["ollama-data-init"]["command"] == ["chown -R 10001:10001 /data"]
    assert base["services"]["ollama-data-init"]["volumes"] == ["ollama-models:/data"]
    assert base["services"]["control-center"]["cpus"] == "${AETHER_CONTROL_CPU_LIMIT:-2}"
    makefile = (ROOT / "Makefile").read_text(encoding="utf-8")
    assert (
        "compose-ai:\n\tdocker compose -f compose.yaml -f compose.hardening.yaml --profile ai-cpu up -d --build"
        in makefile
    )
    assert "OLLAMA_MODELS=/home/ollama/.ollama/models" in ollama_dockerfile
    assert "OLLAMA_HOST=0.0.0.0:11434" in ollama_dockerfile
    assert 'ENTRYPOINT ["/bin/ollama"]' in ollama_dockerfile
    assert 'CMD ["serve"]' in ollama_dockerfile
    assert "USER ollama" in ollama_dockerfile
    assert "apt-get" not in ollama_dockerfile
    grafana_dockerfile = (ROOT / "grafana/Dockerfile").read_text(encoding="utf-8")
    assert (
        "grafana/grafana:nightly-distroless-slim@sha256:69e3cbd6633def3b4e72f5d4d27eecbfd39113099cc446e3c9665522fc85ed6f"
        in grafana_dockerfile
    )
    assert "USER 472" in grafana_dockerfile
    grafana_arm64 = (ROOT / "grafana/arm64/Dockerfile").read_text(encoding="utf-8")
    assert (
        "grafana/grafana:nightly-distroless-slim@sha256:81e3b6e90fb17c3c772a8b5df34d2478bed88daa58e7a54b4e8701b1cccb61ac"
        in grafana_arm64
    )
    assert "USER 472" in grafana_arm64
    assert base["services"]["grafana"]["build"]["context"] == "./grafana"
    assert base["services"]["loki"]["build"]["context"] == "./loki"
    loki_dockerfile = (ROOT / "loki/Dockerfile").read_text(encoding="utf-8")
    assert (
        "chainguard/go:latest-dev@sha256:1c1d3794da25f441e757eedaf8257d54db1913aa2e7e6c8c80a91c2b7440b6f9"
        in loki_dockerfile
    )
    assert "mkdir -p /out" in loki_dockerfile
    assert "go mod edit -require=golang.org/x/net@v0.64.0" in loki_dockerfile
    assert "go build -mod=mod" in loki_dockerfile
    assert "FROM scratch" in loki_dockerfile
    assert "COPY --from=build /etc/ssl/certs/ca-certificates.crt" in loki_dockerfile
    assert "COPY --chown=10001:10001 local-config.yaml /etc/loki/local-config.yaml" in loki_dockerfile
    assert "COPY --chown=10001:10001 data/.keep /tmp/.keep" in loki_dockerfile
    assert "56f8c86a518e652c21f4d13db10e193b729115d8" in loki_dockerfile
    assert base["services"]["tempo"]["build"]["context"] == "./tempo"
    tempo_dockerfile = (ROOT / "tempo/Dockerfile").read_text(encoding="utf-8")
    assert (
        "chainguard/go:latest-dev@sha256:1c1d3794da25f441e757eedaf8257d54db1913aa2e7e6c8c80a91c2b7440b6f9"
        in tempo_dockerfile
    )
    assert "mkdir -p /out" in tempo_dockerfile
    # Tempo now builds from a pinned upstream revision whose go.mod carries
    # the coherent Collector v1.71.0 family and x/net v0.64.0 security fix.
    # Keep the module graph immutable during the image build.
    assert "59b16611ad1ae0574607d883f09cbba99137e210" in tempo_dockerfile
    assert "Collector v1.71.0" in tempo_dockerfile
    assert "golang.org/x/net v0.64.0" in tempo_dockerfile
    assert "go build -mod=readonly" in tempo_dockerfile
    assert "go mod edit" not in tempo_dockerfile
    assert base["services"]["prometheus"]["build"]["context"] == "./prometheus"
    prometheus_dockerfile = (ROOT / "prometheus/Dockerfile").read_text(encoding="utf-8")
    assert (
        "chainguard/go:latest-dev@sha256:1c1d3794da25f441e757eedaf8257d54db1913aa2e7e6c8c80a91c2b7440b6f9"
        in prometheus_dockerfile
    )
    assert "mkdir -p /out" in prometheus_dockerfile
    assert "golang.org/x/net@v0.64.0" in prometheus_dockerfile
    assert "make assets-compress" in prometheus_dockerfile
    assert "nodejs-22 npm" in prometheus_dockerfile
    assert "pnpm@10.26.0" in prometheus_dockerfile
    assert 'test "$(pnpm --version)" = "10.26.0"' in prometheus_dockerfile
    assert "FROM scratch" in prometheus_dockerfile
    assert "COPY --from=build /etc/ssl/certs/ca-certificates.crt" in prometheus_dockerfile
    assert "COPY --chown=65534:65534 data/.keep /prometheus/.keep" in prometheus_dockerfile
    assert "COPY --chown=65534:65534 data/.keep /tmp/.keep" in prometheus_dockerfile
    assert "09044a3c117f4690a75518ae0ef591a9c7181939" in prometheus_dockerfile

    # NATS uses its scratch runtime with native config interpolation. A bare
    # environment entry passes NATS_TOKEN only when supplied; an absent token
    # remains undefined and makes NATS config parsing fail closed.
    nats = base["services"]["nats"]
    assert nats["command"] == [
        "--config",
        "/etc/nats/nats-server.conf",
        "--jetstream",
        "--store_dir=/data",
        "--http_port=8222",
    ]
    assert nats["environment"] == ["NATS_TOKEN"]
    nats_config = (ROOT / "nats/nats-server.conf").read_text(encoding="utf-8")
    assert "authorization" in nats_config
    assert "token: $NATS_TOKEN" in nats_config
    nats_dockerfile = (ROOT / "nats/Dockerfile").read_text(encoding="utf-8")
    assert (
        "nats:2.15.4-scratch@sha256:0991889c3f87631b510ecdf0cd0a93cc119bd4107c07f992419a1bd9349c6f7f" in nats_dockerfile
    )
    assert "COPY --chown=1000:1000 nats-server.conf /etc/nats/nats-server.conf" in nats_dockerfile
    assert "USER 1000:1000" in nats_dockerfile
    assert "COPY --chown=1000:1000 data/.keep /tmp/.keep" in nats_dockerfile
    assert (
        'HEALTHCHECK --interval=5s --timeout=3s --retries=20 --start-period=5s CMD ["/nats-healthcheck"]'
        in nats_dockerfile
    )
    assert "healthcheck" not in nats
    assert base["services"]["control-center"]["environment"]["AETHER_NATS_TOKEN"] == "${NATS_TOKEN:-}"
    for service in ("agent-orchestrator", "cpu-worker"):
        assert base["services"][service]["environment"]["NATS_TOKEN"] == "${NATS_TOKEN:-}"

    # The overlay must not duplicate auth settings or silently replace them.
    assert "nats" not in hardening["services"]
    assert "NATS_TOKEN" not in hardening["services"]["control-center"].get("environment", {})
    for service in ("agent-orchestrator", "cpu-worker"):
        assert "NATS_TOKEN" not in hardening["services"].get(service, {}).get("environment", {})
    assert hardening["services"]["ollama"]["networks"] == ["ai-backend"]
    assert hardening["networks"]["ai-backend"]["driver"] == "bridge"
    assert "ai-backend" in hardening["services"]["control-center"]["networks"]


def test_python_services_use_pinned_wolfi_python_312_runtime():
    base = "chainguard/wolfi-base:latest@sha256:08fde33c72c0d405d41a7176291e445d12572ce9adc8fe494aa0be6e92f826a5"
    for path in ("Dockerfile", "agents/Dockerfile", "workers/cpu/Dockerfile"):
        content = (ROOT / path).read_text(encoding="utf-8")
        assert f"FROM {base}" in content
        assert "python-3.12" in content
        assert "py3.12-pip" in content
        assert "apt-get" not in content
        assert "python3.12 -m pip install --break-system-packages" in content
    root = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "qemu-system-x86_64" in root and "qemu-utils" in root
    cpu = (ROOT / "workers/cpu/Dockerfile").read_text(encoding="utf-8")
    assert "libstdc++" in cpu and "libgomp" in cpu


def test_supply_chain_builds_context_scoped_scratch_images():
    workflow = (ROOT / ".github/workflows/supply-chain.yml").read_text(encoding="utf-8")
    for service in ("nats", "loki", "tempo", "prometheus"):
        assert f"build_and_record aether-{service}:security-scan -f {service}/Dockerfile {service}" in workflow
