from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]

def test_ai_cpu_fallback_is_selectable():
    result = subprocess.run(["bash", "scripts/ai-mode.sh"], cwd=ROOT, env={"AI_BACKEND": "cpu"}, capture_output=True, text=True)
    assert result.returncode == 0
    assert "CPU fallback selected" in result.stdout

def test_meta_agent_one_shot_records_observation():
    result = subprocess.run(["bash", "scripts/meta-agent.sh", "--once"], cwd=ROOT, capture_output=True, text=True)
    assert result.returncode == 0
    assert "Recorded observation" in result.stdout

def test_vfio_preflight_rejects_missing_bdf():
    result = subprocess.run(["bash", "scripts/vfio-preflight.sh"], cwd=ROOT, capture_output=True, text=True)
    assert result.returncode == 2
