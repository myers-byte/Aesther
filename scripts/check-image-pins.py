#!/usr/bin/env python3
"""Validate immutable image references and print external images for scanning."""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCKERFILES = (ROOT / "Dockerfile", ROOT / "agents/Dockerfile", ROOT / "workers/cpu/Dockerfile")
MANIFESTS = (ROOT / "compose.yaml", ROOT / "k8s/base/nats.yaml", ROOT / "k8s/base/control-center.yaml", ROOT / "k8s/base/workers.yaml")
DIGEST = re.compile(r"@sha256:[0-9a-f]{64}$")


def external_image(image: str) -> bool:
    return not (image == "scratch" or image.endswith(":local") or image.startswith("$"))


def collect() -> tuple[set[str], list[str]]:
    images: set[str] = set()
    errors: list[str] = []

    for path in DOCKERFILES:
        for number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            line = raw.strip()
            if not line or line.startswith("#") or not line.upper().startswith("FROM "):
                continue
            fields = line.split()
            image = fields[-1]
            if external_image(image):
                images.add(image)
                if not DIGEST.search(image):
                    errors.append(f"{path.relative_to(ROOT)}:{number}: unpinned base image {image}")

    for path in MANIFESTS:
        for number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            line = raw.strip()
            if not line.startswith("image:"):
                continue
            image = line.split(":", 1)[1].strip().strip("'\\\"")
            if external_image(image):
                images.add(image)
                if not DIGEST.search(image):
                    errors.append(f"{path.relative_to(ROOT)}:{number}: unpinned image {image}")

    return images, errors


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--list", action="store_true", help="print pinned external images")
    args = parser.parse_args()
    images, errors = collect()
    if errors:
        print("\\n".join(errors), file=sys.stderr)
        return 1
    if args.list:
        print("\\n".join(sorted(images)))
    else:
        print(f"validated {len(images)} immutable external image references")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
