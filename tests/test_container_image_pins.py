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
