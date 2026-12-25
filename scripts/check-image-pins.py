#!/usr/bin/env python3
"""Validate immutable base/deployment images and list external images to scan."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCKERFILES = tuple(sorted(path for path in ROOT.rglob("Dockerfile") if ".git" not in path.parts))
MANIFESTS = tuple(
    sorted(
        path
        for path in ROOT.rglob("*")
        if path.is_file()
        and path.suffix in {".yaml", ".yml"}
        and ".git" not in path.parts
        and ".github" not in path.parts
    )
)
DEVCONTAINER = ROOT / ".devcontainer/devcontainer.json"
DEVCONTAINER_LOCK = ROOT / ".devcontainer/devcontainer-lock.json"
WORKFLOWS = tuple(
    sorted(set((ROOT / ".github/workflows").glob("*.yml")) | set((ROOT / ".github/workflows").glob("*.yaml")))
)
DIGEST = re.compile(r"@sha256:[0-9a-f]{64}$")


def external_image(image: str) -> bool:
    return not (image == "scratch" or image.endswith(":local") or image.startswith("$"))


def parse_from_image(line: str) -> str | None:
    """Return the image reference from a Dockerfile FROM instruction.

    Handles optional --platform flags and multi-stage aliases (AS name).
    """
    tokens = line.split()
    if not tokens or tokens[0].upper() != "FROM":
        return None
    index = 1
    while index < len(tokens) and tokens[index].startswith("--"):
        index += 1
    return tokens[index] if index < len(tokens) else None


def collect() -> tuple[set[str], set[str], list[str]]:
    base_images: set[str] = set()
    deployment_images: set[str] = set()
    errors: list[str] = []

    for path in DOCKERFILES:
        for number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            line = raw.strip()
            if not line or line.startswith("#") or not line.upper().startswith("FROM "):
                continue
            image = parse_from_image(line)
            if image is not None and external_image(image):
                base_images.add(image)
                if not DIGEST.search(image):
                    errors.append(f"{path.relative_to(ROOT)}:{number}: unpinned base image {image}")

    # Dev Container base images are production build inputs too: Codespaces and
    # local developer environments must resolve to the same immutable artifact.
    devcontainer = json.loads(DEVCONTAINER.read_text(encoding="utf-8"))
    devcontainer_image = devcontainer.get("image")
    if devcontainer_image and external_image(devcontainer_image):
        deployment_images.add(devcontainer_image)
        if not DIGEST.search(devcontainer_image):
            errors.append(f"{DEVCONTAINER.relative_to(ROOT)}: unpinned image {devcontainer_image}")

    # Features are OCI artifacts too. Require a generated lock entry for every
    # declared feature and verify its resolved reference and integrity digest.
    declared_features = set(devcontainer.get("features", {}))
    feature_lock = json.loads(DEVCONTAINER_LOCK.read_text(encoding="utf-8"))
    locked_features = feature_lock.get("features", {})
    if declared_features != set(locked_features):
        errors.append(f"{DEVCONTAINER_LOCK.relative_to(ROOT)}: feature lock entries do not match devcontainer.json")
    for feature, details in locked_features.items():
        resolved = details.get("resolved", "")
        integrity = details.get("integrity", "")
        if not DIGEST.search(resolved):
            errors.append(f"{DEVCONTAINER_LOCK.relative_to(ROOT)}: unpinned feature {feature}")
        if not DIGEST.search("@" + integrity):
            errors.append(f"{DEVCONTAINER_LOCK.relative_to(ROOT)}: invalid integrity for feature {feature}")
        if resolved.split("@", 1)[0] != feature.split(":", 1)[0]:
            errors.append(f"{DEVCONTAINER_LOCK.relative_to(ROOT)}: resolved feature mismatch for {feature}")

    # GitHub Actions are executable supply-chain dependencies. Require full
    # commit SHAs rather than movable major-version tags.
    action_ref = re.compile(r"^[^@]+@[0-9a-f]{40}$")
    for path in WORKFLOWS:
        for number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            match = re.match(r"^\s*(?:-\s*)?uses:\s*([^\s#]+)", raw)
            if not match:
                continue
            reference = match.group(1)
            if reference.startswith("./"):
                continue
            if not action_ref.fullmatch(reference):
                errors.append(
                    f"{path.relative_to(ROOT)}:{number}: action is not pinned to a full commit SHA: {reference}"
                )

    for path in MANIFESTS:
        for number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            line = raw.strip()
            if not line.startswith("image:"):
                continue
            image = line.split(":", 1)[1].strip().strip("'\\\"")
            if image and external_image(image):  # without a value it is a field called "image"
                deployment_images.add(image)
                if not DIGEST.search(image):
                    errors.append(f"{path.relative_to(ROOT)}:{number}: unpinned image {image}")

    return base_images, deployment_images, errors


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--list", action="store_true", help="print external deployment images for scanning")
    args = parser.parse_args()
    base_images, deployment_images, errors = collect()
    if errors:
        print("\n".join(errors), file=sys.stderr)
        return 1
    if args.list:
        print("\n".join(sorted(base_images | deployment_images)))
    else:
        print(
            f"validated {len(base_images)} digest-pinned base images and "
            f"{len(deployment_images)} external deployment images"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
