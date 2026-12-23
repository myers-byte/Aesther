"""Fail-closed model registry verifier and local artifact registration CLI."""

import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "ai/model-registry.json"
APPROVED_FORMATS = {"onnx", "gguf", "safetensors"}


def _load(manifest):
    data = json.loads(Path(manifest).read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("schema_version") != 1:
        raise ValueError("unsupported registry schema")
    policy = data.get("policy")
    if not isinstance(policy, dict) or policy.get("allow_remote_downloads") is not False:
        raise ValueError("registry policy must disable remote downloads")
    if policy.get("require_sha256", True) is not True:
        raise ValueError("registry policy must require SHA-256")
    allowed = policy.get("allowed_formats")
    if (
        not isinstance(allowed, list)
        or not allowed
        or any(not isinstance(x, str) or x.lower() not in APPROVED_FORMATS for x in allowed)
    ):
        raise ValueError("allowed_formats must be a non-empty subset of approved formats")
    model_root = Path(policy.get("root", "ai/models"))
    if model_root.is_absolute() or ".." in model_root.parts:
        raise ValueError("model root must be a confined relative path")
    return data, model_root


def _digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verify(manifest=MANIFEST, root=ROOT, allow_empty=False):
    data, configured_root = _load(manifest)
    root_base = Path(root).resolve()
    model_root = (root_base / configured_root).resolve()
    if model_root != root_base and root_base not in model_root.parents:
        raise ValueError("model root escapes the registry root")
    models = data.get("models")
    if not isinstance(models, list):
        raise ValueError("models must be a list")
    if not models and not allow_empty:
        raise ValueError(
            "registry is empty: no model entries are registered; add an approved local model before deployment"
        )
    allowed = {x.lower() for x in data["policy"]["allowed_formats"]}
    names, paths, results = set(), set(), []
    for item in models:
        if not isinstance(item, dict):
            raise ValueError("each model entry must be an object")
        name, rel, expected = item.get("name"), item.get("path"), item.get("sha256")
        if not isinstance(name, str) or not name.strip() or not isinstance(rel, str) or not rel:
            raise ValueError("each model requires a non-empty name and relative path")
        if name in names or rel in paths:
            raise ValueError("model names must be unique and paths must be unique")
        names.add(name)
        paths.add(rel)
        pure = PurePosixPath(rel)
        if pure.is_absolute() or ".." in pure.parts or chr(92) in rel:
            raise ValueError(f"unsafe model path rejected: {rel}")
        lexical = model_root
        for part in pure.parts:
            lexical = lexical / part
            if lexical.is_symlink():
                raise ValueError(f"symlink model artifacts are not accepted: {name}")
        path = lexical.resolve()
        if model_root not in path.parents or path.suffix.lstrip(".").lower() not in allowed:
            raise ValueError(f"model path/format rejected: {rel}")
        if (
            not isinstance(expected, str)
            or len(expected) != 64
            or any(c not in "0123456789abcdef" for c in expected.lower())
        ):
            raise ValueError(f"SHA-256 required for {name}")
        if not path.is_file():
            results.append({"name": name, "status": "missing"})
            continue
        actual = _digest(path)
        results.append(
            {"name": name, "status": "verified" if actual == expected.lower() else "digest_mismatch", "sha256": actual}
        )
    return results


def register(manifest=MANIFEST, root=ROOT, name=None, path=None):
    if not isinstance(name, str) or not name.strip() or not path:
        raise ValueError("registration requires --name and --path")
    data, configured_root = _load(manifest)
    base = Path(root).resolve()
    model_root = (base / configured_root).resolve()
    candidate = Path(path).absolute()
    try:
        relative = candidate.relative_to(model_root)
    except ValueError:
        raise ValueError("model must be beneath the configured model root") from None
    source_path = model_root
    for part in relative.parts:
        source_path = source_path / part
        if source_path.is_symlink():
            raise ValueError("symlink model artifacts are not accepted")
    source = source_path.resolve()
    if model_root not in source.parents or not source.is_file():
        raise ValueError("model must be a regular local file beneath the configured model root")
    suffix = source.suffix.lstrip(".").lower()
    if suffix not in {x.lower() for x in data["policy"]["allowed_formats"]}:
        raise ValueError(f"unsupported model format: {suffix}")
    rel = source.relative_to(model_root).as_posix()
    if any(x.get("name") == name.strip() or x.get("path") == rel for x in data["models"]):
        raise ValueError("model name or path already registered")
    data["models"].append({"name": name.strip(), "path": rel, "sha256": _digest(source)})
    Path(manifest).write_text(json.dumps(data, indent=2) + chr(10), encoding="utf-8")
    return data["models"][-1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", default=str(MANIFEST))
    parser.add_argument("--root", default=str(ROOT))
    parser.add_argument("--allow-empty", action="store_true", help="policy-only CI validation; not deployment proof")
    sub = parser.add_subparsers(dest="command")
    reg = sub.add_parser("register", help="register an existing local model file")
    reg.add_argument("--name", required=True)
    reg.add_argument("--path", required=True)
    args = parser.parse_args()
    try:
        if args.command == "register":
            result = register(args.manifest, args.root, args.name, args.path)
            print(json.dumps({"registered": result}, indent=2))
            return 0
        result = verify(args.manifest, args.root, args.allow_empty)
    except (OSError, ValueError, json.JSONDecodeError) as error:
        parser.error(str(error))
    empty = not result
    all_verified = bool(result) and all(x["status"] == "verified" for x in result)
    print(
        json.dumps(
            {"models": result, "all_verified": all_verified, "registry_empty": empty, "policy_valid": True}, indent=2
        )
    )
    return 0 if all_verified or (empty and args.allow_empty) else 1


if __name__ == "__main__":
    raise SystemExit(main())
