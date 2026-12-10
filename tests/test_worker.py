import time
from aether.jobs import JobStore
from aether.worker import JobWorker
def test_worker_consumes_allowlisted_job(tmp_path):
    store=JobStore(tmp_path/"jobs.sqlite3")
    job=store.submit("capacity_estimate")
    worker=JobWorker(store,interval=.02)
    worker.start()
    try:
        deadline=time.time()+3
        while time.time()<deadline:
            rows=store.list()
            if rows and rows[0]["status"] in ("succeeded","failed"): break
            time.sleep(.02)
    finally: worker.stop()
    row=store.list()[0]
    assert row["id"]==job["id"]
    assert row["status"]=="succeeded"
    assert "cpu_threads" in row["result"]
