import pytest
from aether.jobs import JobStore
def test_allowlisted_job_executes(tmp_path):
    store=JobStore(tmp_path/"jobs.sqlite3"); job=store.submit("host_snapshot")
    assert store.claim()=={"id":job["id"],"kind":"host_snapshot"}
    store.finish(job["id"],result={"ok":True})
    row=store.list()[0]; assert row["status"]=="succeeded" and row["result"]=={"ok":True}
def test_unknown_job_rejected(tmp_path):
    with pytest.raises(ValueError): JobStore(tmp_path/"jobs.sqlite3").submit("arbitrary_shell")
