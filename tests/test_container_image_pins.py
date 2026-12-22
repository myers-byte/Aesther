from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHECKER = ROOT / "scripts" / "check-image-pins.py"


def test_external_container_images_are_digest_pinned():
    result = subprocess.run(
        [sys.executable, str(CHECKER)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "digest-pinned base images" in result.stdout


def test_dockerfile_from_parser_handles_platform_and_multistage_aliases():
    import runpy

    parse_from_image = runpy.run_path(str(CHECKER))["parse_from_image"]
    assert (
        parse_from_image("FROM --platform=$BUILDPLATFORM golang:1.27.5-alpine3.25@sha256:" + "a" * 64 + " AS build")
        == "golang:1.27.5-alpine3.25@sha256:" + "a" * 64
    )
    assert parse_from_image("FROM grafana/loki:3.7.11@sha256:" + "b" * 64) == "grafana/loki:3.7.11@sha256:" + "b" * 64


def test_image_scan_list_contains_only_immutable_references():
    result = subprocess.run(
        [sys.executable, str(CHECKER), "--list"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    images = result.stdout.splitlines()
    assert images
    assert all("@sha256:" in image for image in images)
    assert all("\\n" not in image for image in images)
    assert len(images) == len(set(images))


def test_devcontainer_uses_pinned_wolfi_vm_toolchain():
    import json

    config = json.loads((ROOT / ".devcontainer/devcontainer.json").read_text(encoding="utf-8"))
    dockerfile = (ROOT / ".devcontainer/Dockerfile").read_text(encoding="utf-8")
    assert "image" not in config
    assert config["build"]["dockerfile"] == "Dockerfile"
    assert config["remoteUser"] == "vscode"
    assert (
        "chainguard/wolfi-base:latest@sha256:08fde33c72c0d405d41a7176291e445d12572ce9adc8fe494aa0be6e92f826a5"
        in dockerfile
    )
    assert "qemu-system-x86_64" in dockerfile
    assert "qemu-utils" in dockerfile
    assert "python-3.12" in dockerfile


def test_supply_chain_builds_developer_container_for_scanning():
    workflow = (ROOT / ".github/workflows/supply-chain.yml").read_text(encoding="utf-8")
    assert "build_and_record aether-devcontainer:security-scan -f .devcontainer/Dockerfile .devcontainer" in workflow
    assert "build_and_record aether-grafana:security-scan -f grafana/Dockerfile grafana" in workflow


def test_supply_chain_concurrency_deduplicates_same_commit_without_cancelling_newer_commits():
    workflow = (ROOT / ".github/workflows/supply-chain.yml").read_text(encoding="utf-8")
    assert "group: aether-supply-chain-${{ github.event.pull_request.head.sha || github.sha }}" in workflow
    assert "cancel-in-progress: true" in workflow
