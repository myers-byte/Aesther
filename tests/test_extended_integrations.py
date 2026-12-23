import hashlib
import json

import pytest

from scripts.cgroup_run import validate_profile
from scripts.model_registry import verify


def test_cgroup_profiles_are_bounded_and_allowlisted():
    assert validate_profile("interactive")["pids.max"] == 64
    assert validate_profile("batch")["memory.max"] == 4294967296
    with pytest.raises(ValueError):
        validate_profile("unrestricted")


def test_model_registry_verifies_local_digest(tmp_path):
    (tmp_path / "models").mkdir()
    artifact = tmp_path / "models" / "tiny.onnx"
    artifact.write_bytes(b"example-model")
    manifest = tmp_path / "registry.json"
    manifest.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "policy": {"root": "models", "allow_remote_downloads": False, "allowed_formats": ["onnx"]},
                "models": [
                    {"name": "tiny", "path": "tiny.onnx", "sha256": hashlib.sha256(b"example-model").hexdigest()}
                ],
            }
        )
    )
    assert verify(manifest, tmp_path)[0]["status"] == "verified"


def test_model_registry_rejects_path_traversal(tmp_path):
    (tmp_path / "models").mkdir()
    manifest = tmp_path / "registry.json"
    manifest.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "policy": {"root": "models", "allow_remote_downloads": False, "allowed_formats": ["onnx"]},
                "models": [{"name": "escape", "path": "../outside.onnx", "sha256": "0" * 64}],
            }
        )
    )
    with pytest.raises(ValueError):
        verify(manifest, tmp_path)


def test_model_registry_rejects_empty_manifest_by_default(tmp_path):
    (tmp_path / "models").mkdir()
    manifest = tmp_path / "registry.json"
    manifest.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "policy": {"root": "models", "allow_remote_downloads": False, "allowed_formats": ["onnx"]},
                "models": [],
            }
        )
    )
    with pytest.raises(ValueError, match="no model entries"):
        verify(manifest, tmp_path)
    assert verify(manifest, tmp_path, allow_empty=True) == []


def test_model_registry_rejects_duplicate_model_paths(tmp_path):
    (tmp_path / "models").mkdir()
    artifact = tmp_path / "models" / "tiny.onnx"
    artifact.write_bytes(b"example-model")
    digest = hashlib.sha256(b"example-model").hexdigest()
    manifest = tmp_path / "registry.json"
    manifest.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "policy": {"root": "models", "allow_remote_downloads": False, "allowed_formats": ["onnx"]},
                "models": [
                    {"name": "tiny-a", "path": "tiny.onnx", "sha256": digest},
                    {"name": "tiny-b", "path": "tiny.onnx", "sha256": digest},
                ],
            }
        )
    )
    with pytest.raises(ValueError, match="paths must be unique"):
        verify(manifest, tmp_path)
