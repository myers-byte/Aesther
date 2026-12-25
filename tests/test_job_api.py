"""Jobs over HTTP: operator control, the agent's narrower token and real worker execution."""

import time

import pytest
from support import TOKEN, LiveServer

from aether.api import Handler
from aether.jobs import JobStore
from aether.vmfleet import VMFleetError
from aether.workers import JobRunner
from aether.workspace import Workspace

AGENT = "agent-token-0123456789"


class FakeTimelines:
    """Records branch use; real branches are covered by test_timelines and timeline-acceptance."""

    def __init__(self, exit_code=0):
        self.live, self.log, self.exit_code, self.fail_forks = set(), [], exit_code, 0

    def validate_command(self, command):
        return command

    def find(self, name):
        return {"source": "default"}

    def is_branch(self, name):
        return name in self.live

    def fork(self, checkpoint, name, isolated):
        assert isolated
        if self.fail_forks:
            self.fail_forks -= 1
            raise VMFleetError("no capacity")
        self.live.add(name)
        self.log.append("fork")

    def run_in_branch(self, name, command, timeout, poll):
        poll()
        return {"exit_code": self.exit_code, "timed_out": False, "duration_s": 0.1, "output": "out"}

    def discard(self, name, confirmation):
        assert confirmation == "DISCARD:" + name
        self.live.remove(name)
        self.log.append("discard")


@pytest.fixture
def live(tmp_path, monkeypatch):
    monkeypatch.setenv("AETHER_OPERATOR_TOKEN", TOKEN)
    monkeypatch.setenv("AETHER_AGENT_TOKEN", AGENT)
    monkeypatch.setattr("aether.jobs.RETRY_BASE_SECONDS", 0)
    store = JobStore(tmp_path / "jobs.sqlite3")
    handler = type("JobHandler", (Handler,), {"store": store, "log_message": lambda *_: None})
    server = LiveServer(handler)
    server.timelines = FakeTimelines()
    server.store = store
    server.runner = JobRunner(
        store, workers=2, poll_seconds=0.1, timelines=server.timelines, workspace=Workspace(tmp_path / "workspace")
    )
    server.runner.start()
    yield server
    server.close()
    server.runner.stop(timeout=5)


def submit(live, kind, payload=None, token=TOKEN, **options):
    return live.json("POST", "/api/jobs", {"kind": kind, "payload": payload or {}, **options}, token)


def outcome(live, job_id, token=TOKEN):
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        code, job = live.json("GET", "/api/jobs/" + job_id, token=token)
        assert code == 200, job
        if job["status"] in ("completed", "failed", "cancelled"):
            return job
        time.sleep(0.05)
    raise AssertionError(job)


def test_agent_writes_and_reads_a_real_file(live):
    jobs = {
        "write": {"kind": "workspace_write", "payload": {"path": "plan.md", "content": "hello"}},
        "read": {"kind": "workspace_read", "payload": {"path": "plan.md"}, "after": ["write"]},
    }
    code, workflow = live.json("POST", "/api/workflows", {"jobs": jobs}, AGENT)
    assert code == 202
    assert outcome(live, workflow["jobs"]["read"], AGENT)["result"]["content"] == "hello"
    assert "hello" not in str(live.json("GET", "/api/jobs"))


def test_agent_cannot_approve_retry_or_reach_other_controls(live):
    code, job = submit(live, "vm_checkpoint", {"vm": "default", "name": "c"}, AGENT)
    assert (code, job["status"]) == (202, "awaiting_operator")
    for path in (
        "/api/jobs/approve",
        "/api/jobs/retry",
        "/api/vms/default/stop",
        "/api/timelines/fork",
        "/api/actions",
    ):
        assert live.json("POST", path, {"id": job["id"]}, AGENT)[0] == 403
    assert live.store.get(job["id"])["status"] == "awaiting_operator"
    assert live.json("POST", "/api/jobs/cancel", {"id": job["id"]}, AGENT)[0] == 200


def test_agent_sees_and_cancels_only_its_own_jobs(live):
    _, mine = submit(live, "os_build_request")
    assert live.json("GET", "/api/jobs/" + mine["id"], token=AGENT)[0] == 404
    assert live.json("POST", "/api/jobs/cancel", {"id": mine["id"]}, AGENT)[0] == 404
    assert submit(live, "host_snapshot", token=AGENT, after=[mine["id"]])[0] == 404


@pytest.mark.parametrize("token", ["short", TOKEN])
def test_weak_or_shared_agent_tokens_are_ignored(live, monkeypatch, token):
    monkeypatch.setenv("AETHER_AGENT_TOKEN", token)
    code, job = submit(live, "vm_checkpoint", {"vm": "default", "name": "c"}, token)
    assert code == 401 if token == "short" else job["status"] == "queued"


def test_job_detail_needs_a_token(live):
    _, job = submit(live, "host_snapshot")
    assert live.json("GET", "/api/jobs/" + job["id"])[0] == 401


def test_branch_command_always_discards_its_branch(live):
    payload = {"checkpoint": "base", "command": ["/bin/true"]}
    _, job = submit(live, "branch_command", payload)
    assert outcome(live, job["id"])["result"]["output"] == "out"
    live.timelines.exit_code = 3
    _, job = submit(live, "branch_command", payload)
    detail = outcome(live, job["id"])
    assert (detail["status"], detail["attempts"], detail["error"]) == ("failed", 1, "the command exited with 3")
    assert detail["result"]["output"] == "out"
    assert live.timelines.live == set() and live.timelines.log == ["fork", "discard"] * 2


def test_temporary_failures_are_retried_and_requests_that_cannot_work_are_not(live):
    live.timelines.fail_forks = 2
    _, job = submit(live, "branch_command", {"checkpoint": "base", "command": ["/bin/true"]})
    assert (outcome(live, job["id"])["status"], outcome(live, job["id"])["attempts"]) == ("completed", 3)
    _, job = submit(live, "workspace_read", {"path": "missing"})
    detail = outcome(live, job["id"])
    assert (detail["status"], detail["attempts"]) == ("failed", 1)


def test_http_codes_for_bad_requests(live):
    assert submit(live, "shell")[0] == 400
    assert submit(live, "host_snapshot", actor="operator")[0] == 400
    assert live.json("POST", "/api/jobs/cancel", {"id": "0" * 32}, TOKEN)[0] == 404
    _, job = submit(live, "host_snapshot", idempotency_key="k")
    assert submit(live, "host_snapshot", idempotency_key="k")[0] == 200
    assert submit(live, "queue_backup", idempotency_key="k")[0] == 409
    outcome(live, job["id"])
    assert live.json("POST", "/api/jobs/cancel", {"id": job["id"]}, TOKEN)[0] == 409


def test_workers_kinds_and_metrics(live):
    _, job = submit(live, "queue_backup")
    assert outcome(live, job["id"])["result"]["verified"]
    assert len(live.json("GET", "/api/workers")[1]["workers"]) == 2
    assert live.json("GET", "/api/jobs/kinds")[1]["kinds"]["branch_command"]["level"] == 2
    metrics = live.request("GET", "/metrics")[2].decode()
    assert 'aether_jobs{status="completed"} 1' in metrics
