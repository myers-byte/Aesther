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
