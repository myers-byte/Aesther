import pytest
from aether.jobs import JobStore
def test_job_persists(tmp_path):
 s=JobStore(str(tmp_path/'jobs.db')); j=s.submit('host_snapshot'); assert s.list()[0]['id']==j['id']
def test_unlisted_job_rejected(tmp_path):
 s=JobStore(str(tmp_path/'jobs.db'))
 with pytest.raises(ValueError): s.submit('arbitrary_shell')
