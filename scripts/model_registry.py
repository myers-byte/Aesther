"""Verify local model artifacts against the repository's model manifest."""
import argparse
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "ai/model-registry.json"


def verify(manifest=MANIFEST, root=ROOT, allow_empty=False):
    data = json.loads(Path(manifest).read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("schema_version") != 1:
        raise ValueError("unsupported registry schema")

    policy = data.get("policy")
    if not isinstance(policy, dict):
        raise ValueError("registry policy must be an object")
    if policy.get("allow_remote_downloads") is not False:
        raise ValueError("remote downloads must be disabled")

    root_base = Path(root).resolve()
    configured_root = Path(policy.get("root", "ai/models"))
    if configured_root.is_absolute():
        raise ValueError("model root must be relative to the registry root")
    model_root = (root_base / configured_root).resolve()
    if model_root != root_base and root_base not in model_root.parents:
        raise ValueError("model root escapes the registry root")

    allowed = policy.get("allowed_formats")
    if not isinstance(allowed, list) or not allowed or any(not isinstance(x, str) for x in allowed):
        raise ValueError("allowed_formats must be a non-empty list of strings")

    models = data.get("models")
    if not isinstance(models, list):
        raise ValueError("models must be a list")
    if not models and not allow_empty:
        raise ValueError("registry contains no model entries; register and verify an approved model")

    seen_names = set()
    seen_paths = set()
    results = []
    for item in models:
        if not isinstance(item, dict):
            raise ValueError("each model entry must be an object")
        name, rel, digest = item.get("name"), item.get("path"), item.get("sha256", "")
        if not isinstance(name, str) or not name.strip() or not isinstance(rel, str) or not rel:
            raise ValueError("unique model name and relative path required")
        relative = Path(rel)
        if relative.is_absolute():
            raise ValueError(f"absolute model path rejected: {rel}")
        if name in seen_names or rel in seen_paths:
            raise ValueError("model names and paths must be unique")
        seen_names.add(name)
        seen_paths.add(rel)

        path = (model_root / relative).resolve()
        if model_root not in path.parents or path.suffix.lstrip(".").lower() not in {
            item.lower() for item in allowed
        }:
            raise ValueError(f"model path/format rejected: {rel}")
        if not isinstance(digest, str) or len(digest) != 64 or any(
            char not in "0123456789abcdef" for char in digest.lower()
        ):
            raise ValueError(f"SHA-256 required for {name}")
        if not path.is_file():
            results.append({"name": name, "status": "missing"})
            continue

        # Model weights can be multiple gigabytes; file_digest streams the file
        # instead of loading the entire artifact into memory.
        with path.open("rb") as stream:
            actual = hashlib.file_digest(stream, "sha256").hexdigest()
        results.append({
            "name": name,
            "status": "verified" if actual == digest.lower() else "digest_mismatch",
            "sha256": actual,
        })
    return results


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", default=str(MANIFEST))
    parser.add_argument(
        "--allow-empty",
        action="store_true",
        help="validate manifest policy while explicitly accepting that no model artifacts are registered",
    )
    args = parser.parse_args()
    try:
        result = verify(args.manifest, allow_empty=args.allow_empty)
    except (OSError, ValueError, json.JSONDecodeError) as error:
        parser.error(str(error))

    empty = not result
    all_verified = bool(result) and all(item["status"] == "verified" for item in result)
    report = {
        "models": result,
        "all_verified": all_verified,
        "registry_empty": empty,
        "policy_valid": True,
    }
    print(json.dumps(report, indent=2))
    return 0 if all_verified or (empty and args.allow_empty) else 1


if __name__ == "__main__":
    raise SystemExit(main())
