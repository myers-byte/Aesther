import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

def test_requirement_inventory_is_valid_and_evidence_paths_exist():
    data = json.loads((ROOT / "config/requirements.json").read_text())
    assert len(data["planes"]) == 21
    for plane in data["planes"]:
        for path in plane["evidence"]:
            assert (ROOT / path).exists(), f"{plane['name']} missing {path}"

def test_requirement_audit_runs():
    result = subprocess.run(["python3", "scripts/requirements-audit.py"], cwd=ROOT, capture_output=True, text=True)
    assert result.returncode == 0
    assert "21 planes inventoried" in result.stdout
