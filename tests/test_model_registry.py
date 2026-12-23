import hashlib
import json

import pytest

from scripts.model_registry import register, verify


def setup_registry(tmp_path):
    (tmp_path / "ai/models").mkdir(parents=True)
    manifest = tmp_path / "ai/model-registry.json"
    manifest.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "models": [],
                "policy": {
                    "root": "ai/models",
                    "allow_remote_downloads": False,
                    "require_sha256": True,
                    "allowed_formats": ["onnx", "gguf", "safetensors"],
                },
            }
        )
    )
    return manifest, tmp_path


def test_empty_registry_is_only_policy_ci(tmp_path):
    manifest, root = setup_registry(tmp_path)
    with pytest.raises(ValueError, match="empty"):
        verify(manifest, root)
    assert verify(manifest, root, allow_empty=True) == []


def test_register_and_verify_artifact(tmp_path):
    manifest, root = setup_registry(tmp_path)
    model = root / "ai/models/tiny.gguf"
    model.write_bytes(b"approved test model")
    item = register(manifest, root, "tiny-test", model)
    assert item["sha256"] == hashlib.sha256(model.read_bytes()).hexdigest()
    assert verify(manifest, root)[0]["status"] == "verified"


def test_digest_mismatch_is_not_verified(tmp_path):
    manifest, root = setup_registry(tmp_path)
    model = root / "ai/models/tiny.onnx"
    model.write_bytes(b"original")
    register(manifest, root, "tiny", model)
    model.write_bytes(b"tampered")
    assert verify(manifest, root)[0]["status"] == "digest_mismatch"


def test_traversal_and_symlinks_are_rejected(tmp_path):
    manifest, root = setup_registry(tmp_path)
    outside = root / "outside.gguf"
    outside.write_bytes(b"outside")
    data = json.loads(manifest.read_text())
    data["models"] = [{"name": "escape", "path": "../outside.gguf", "sha256": "0" * 64}]
    manifest.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="unsafe"):
        verify(manifest, root)
    data["models"] = [{"name": "link", "path": "link.gguf", "sha256": "0" * 64}]
    (root / "ai/models/link.gguf").symlink_to(outside)
    manifest.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="symlink"):
        verify(manifest, root)


def test_remote_download_policy_is_rejected(tmp_path):
    manifest, root = setup_registry(tmp_path)
    data = json.loads(manifest.read_text())
    data["policy"]["allow_remote_downloads"] = True
    manifest.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="remote"):
        verify(manifest, root, allow_empty=True)
