import json
import shutil
import socket
import ssl
import threading
import time

import pytest

from aether.federation import Federation, NodeError
from aether.job_kinds import validate
from aether.jobs import JobStore
from aether.workers import WAITING_KINDS, JobRunner

pytestmark = pytest.mark.skipif(not shutil.which("openssl"), reason="openssl is not installed")


class Machine:
    """A whole node: its own certificate, database, workers and listener."""

    def __init__(self, root, name, **options):
        self.store = JobStore(root / name / "jobs.sqlite3")
        self.node = Federation(root / name / "node", self.store, name, **options)
        self.port = self.node.start("127.0.0.1", 0)
        self.runners = [
            JobRunner(self.store, poll_seconds=0.1),
            JobRunner(self.store, poll_seconds=0.1, kinds=WAITING_KINDS, federation=self.node),
        ]
        for runner in self.runners:
            runner.start()

    def trust(self, other):
        self.node.add(other.node.name, f"127.0.0.1:{other.port}", other.node.identity())

    def stop(self):
        self.node.stop()
        for runner in self.runners:
            runner.stop(timeout=5)

    def wait(self, job, timeout=30):
        limit = time.monotonic() + timeout
        while time.monotonic() < limit:
            state = self.store.get(job["id"])
            if state["status"] in ("completed", "failed", "cancelled"):
                return state
            time.sleep(0.05)
        raise AssertionError(state)


@pytest.fixture
def machines(tmp_path):
    made = []

    def make(name, **options):
        (tmp_path / name).mkdir()
        made.append(Machine(tmp_path, name, **options))
        return made[-1]

    yield make
    for machine in made:
        machine.stop()


def pair(*all_machines):
    for one in all_machines:
        for other in all_machines:
            if one is not other:
                one.trust(other)


def test_work_runs_on_another_machine_and_both_can_send_at_once(machines):
    a, b = machines("a"), machines("b")
    pair(a, b)
    jobs = [(m, m.store.submit("remote_job", {"kind": "capacity_estimate"})) for m in (a, b) for _ in range(4)]
    for machine, job in jobs:  # one local worker each, so shared workers would deadlock here
        done = machine.wait(job)
        assert done["status"] == "completed", done
        assert done["result"]["machine"] == ("b" if machine is a else "a")
    assert [item["online"] for item in a.node.overview()["machines"]] == [True]


def test_a_stranger_is_refused_before_it_can_ask_anything(machines, tmp_path):
    a, b, stranger = machines("a"), machines("b"), machines("stranger")
    a.trust(b)
    stranger.trust(a)  # one-sided: a's operator never agreed
    with pytest.raises(NodeError):
        stranger.node.call("a", "GET", "/node/state")
    plain = ssl.create_default_context()
    plain.minimum_version = ssl.TLSVersion.TLSv1_2
    plain.check_hostname, plain.verify_mode = False, ssl.CERT_NONE
    with pytest.raises(OSError), plain.wrap_socket(socket.create_connection(("127.0.0.1", a.port), 5)) as link:
        link.sendall(b"GET /node/state HTTP/1.1\r\n\r\n")
        assert link.recv(10) == b"never"


def test_an_impostor_at_a_known_address_is_refused(machines):
    a, b, impostor = machines("a"), machines("b"), machines("impostor")
    impostor.trust(a)
    a.node.add("b", f"127.0.0.1:{impostor.port}", b.node.identity())
    with pytest.raises(NodeError):
        a.node.call("b", "GET", "/node/state")


def test_removing_a_machine_takes_effect_at_once(machines):
    a, b = machines("a"), machines("b")
    pair(a, b)
    assert b.node.call("a", "GET", "/node/state")["name"] == "a"
    a.node.remove("b")
    with pytest.raises(NodeError):
        b.node.call("a", "GET", "/node/state")


def test_a_machine_runs_only_what_it_accepts_and_shows_only_your_jobs(machines):
    a, b, c = machines("a"), machines("b"), machines("c")
    pair(a, b, c)
    key = "0" * 32
    for kind in ("workspace_read", "branch_command", "vm_checkpoint", "remote_job", "queue_backup"):
        with pytest.raises(ValueError, match="does not accept"):
            a.node.call("b", "POST", "/node/jobs", {"kind": kind, "payload": {}, "key": key})
    request = {"kind": "host_snapshot", "payload": {}, "key": key}
    first = a.node.call("b", "POST", "/node/jobs", request)
    assert a.node.call("b", "POST", "/node/jobs", request) == first  # repeated, not run twice
    assert c.node.call("b", "POST", "/node/jobs", request) != first
    with pytest.raises(ValueError, match="not found"):
        c.node.call("b", "GET", "/node/jobs/" + first["id"])
    with pytest.raises(ValueError, match="not be allowed"):
        Federation(a.node.root, accept=["workspace_read"])


def test_a_job_moves_when_its_machine_disappears(machines, monkeypatch):
    a, b, c = machines("a"), machines("b"), machines("c")
    pair(a, b, c)
    b.runners[0].stop(timeout=5)  # b takes the job but never finishes it
    monkeypatch.setattr(a.node, "choose", lambda kind, avoid=(): "b" if "b" not in avoid else "c")
    job = a.store.submit("remote_job", {"kind": "host_snapshot"})
    limit = time.monotonic() + 10
    while not b.store.list() and time.monotonic() < limit:
        time.sleep(0.05)
    b.node.stop()
    done = a.wait(job)
    assert done["status"] == "completed" and done["result"]["machine"] == "c"
    assert done["progress"]["gave_up_on"] == ["b"]


def test_cancelling_here_cancels_there(machines):
    a, b = machines("a"), machines("b")
    pair(a, b)
    b.runners[0].stop(timeout=5)
    job = a.store.submit("remote_job", {"kind": "host_snapshot"})
    limit = time.monotonic() + 10
    while not b.store.list() and time.monotonic() < limit:
        time.sleep(0.05)
    a.store.cancel(job["id"])
    assert a.wait(job)["status"] == "cancelled"
    assert b.store.list()[0]["status"] == "cancelled"


def test_a_slow_stranger_does_not_block_others(machines):
    a, b = machines("a"), machines("b")
    pair(a, b)
    idle = [socket.create_connection(("127.0.0.1", b.port)) for _ in range(20)]
    try:
        begun = time.monotonic()
        assert a.node.call("b", "GET", "/node/state")
        assert time.monotonic() - begun < 3
    finally:
        for link in idle:
            link.close()


def test_pairing_rejects_bad_input(machines):
    a, b = machines("a"), machines("b")
    for name, address, certificate in (
        ("../x", "h:1", b.node.identity()),
        ("b", "nowhere", b.node.identity()),
        ("b", "h:99999", b.node.identity()),
        ("b", "h:1", "not a certificate"),
        ("me", "h:1", a.node.identity()),
    ):
        with pytest.raises(ValueError):
            a.node.add(name, address, certificate)
    assert a.node.peers() == {}
    with pytest.raises(ValueError):
        validate("remote_job", {"kind": "remote_job"})
    assert json.loads(validate("remote_job", {"kind": "host_snapshot"}))
    assert threading.active_count() < 100
