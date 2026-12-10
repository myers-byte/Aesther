import pytest
from aether.jobs import JobStore
from aether.worker import execute

def test_job_persists(tmp_path):
    s = JobStore(str(tmp_path / "jobs.db"))
    j = s.submit("host_snapshot")
    assert s.list()[0]["id"] == j["id"]

def test_unlisted_job_rejected(tmp_path):
    s = JobStore(str(tmp_path / "jobs.db"))
    with pytest.raises(ValueError):
        s.submit("arbitrary_shell")

def test_claim_and_complete(tmp_path):
    s = JobStore(str(tmp_path / "jobs.db"))
    j = s.submit("capacity_estimate")
    claimed = s.claim()
    assert claimed["id"] == j["id"]
    s.finish(j["id"], {"cpu_count": 4})
    assert s.list()[0]["status"] == "completed"

def test_worker_execute_is_read_only_allowlist():
    result = execute("vm_preflight")
    assert "kvm_device" in result
    with pytest.raises(ValueError):
        execute("run_shell")
