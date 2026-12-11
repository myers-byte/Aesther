"""End-to-end JetStream publisher -> CPU worker -> persisted result acceptance."""
import hashlib
import os
import subprocess
import sys
import time
from pathlib import Path
import pytest
from aether.nats_bus import JetStreamBus

@pytest.mark.skipif(not os.environ.get("AETHER_NATS_URL"),reason="requires the NATS integration service")
def test_cpu_worker_round_trip_through_jetstream():
    root=Path(__file__).resolve().parents[1]
    env=dict(os.environ,NATS_URL=os.environ["AETHER_NATS_URL"])
    worker=subprocess.Popen([sys.executable,str(root/"workers/cpu/worker.py")],
                            cwd=str(root),env=env,stdout=subprocess.DEVNULL,stderr=subprocess.STDOUT)
    bus=JetStreamBus(os.environ["AETHER_NATS_URL"])
    try:
        deadline=time.monotonic()+25
        while time.monotonic()<deadline:
            try:
                status=bus.status()
                cpu_dlq = status.get("streams", {}).get("cpu_deadletter", {})
                if status["available"] and cpu_dlq.get("exists"): break
            except Exception:
                time.sleep(.25)
        else:
            pytest.fail("CPU worker did not create its durable and dead-letter streams")
        text="AETHER JetStream integration proof"
        published=bus.publish_cpu("sha256",{"text":text})
        deadline=time.monotonic()+25
        while time.monotonic()<deadline:
            for item in bus.results(50)["results"]:
                data=item.get("data",{})
                if data.get("id")==published["task_id"]:
                    assert data["status"]=="completed"
                    assert data["result"]["sha256"]==hashlib.sha256(text.encode()).hexdigest()
                    return
            time.sleep(.25)
        pytest.fail("CPU worker did not publish the matching JetStream result")
    finally:
        worker.terminate()
        try: worker.wait(timeout=5)
        except subprocess.TimeoutExpired:
            worker.kill(); worker.wait(timeout=5)
