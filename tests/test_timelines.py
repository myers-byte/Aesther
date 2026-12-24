"""Live branching: pure logic with fakes, and state transfer against real QEMU when installed."""

import json
import shutil
import tempfile
from pathlib import Path

import pytest
from support import TOKEN, LiveServer

from aether import timelines as tl
from aether.api import Handler
from aether.jobs import JobStore
from aether.ledger import Ledger
from aether.timelines import TimelineError, Timelines, _keep_clock, rank, rewrite_command
from aether.vm import VMError, VMManager
from aether.vmfleet import VMFleet, VMNotFoundError
from aether.warden import Warden

COMMAND = [
    "qemu",
    "-name",
    "aether-default",
    "-machine",
    "q35",
    "-accel",
    "tcg",
    "-m",
    "512",
    "-smp",
    "1",
    "-drive",
    "file=/a/disk.qcow2,if=virtio,format=qcow2",
    "-netdev",
    "user,id=net0,hostfwd=tcp:127.0.0.1:2222-:22",
    "-chardev",
    "socket,path=/a/agent.sock,server=on,wait=off,id=qga0",
    "-serial",
    "file:/a/default.serial.log",
    "-qmp",
    "unix:/a/default.qmp,server=on,wait=off",
]


def rewrite(command=COMMAND, **changes):
    options = {
        "disk": "/a/disk.qcow2",
        "new_disk": Path("/b/disk.qcow2"),
        "state_dir": Path("/b/state"),
        "agent_socket": Path("/b/agent.sock"),
        "ram": Path("/c/ram.img"),
        "share": False,
        "keep_forwards": False,
    }
    return rewrite_command(command, **{**options, **changes})


@pytest.fixture
def timelines(tmp_path):
    return Timelines(VMFleet(VMManager(tmp_path / "vms", tmp_path / "disk.qcow2")))


def make_checkpoint(timelines, name="base", **changes):
    base = timelines.root / name
    base.mkdir()
    (base / "ram.img").write_bytes(b"memory")
    manifest = {
        "name": name,
        "source": "default",
        "parent": None,
        "created_at": 1.0,
        "pause_ms": 1,
        "memory_mib": 512,
        "cpus": 1,
        "boot_mode": "disk",
        "files": {"ram.img": tl._digest(base / "ram.img")},
        **changes,
    }
    manifest["digest"] = tl._manifest_digest(manifest)
    (base / "manifest.json").write_text(json.dumps(manifest))
    return base


def make_branch(timelines, vm_id="b1", source="default"):
    base = timelines.fleet.root / vm_id
    base.mkdir()
    (base / tl.BRANCH_FILE).write_text(json.dumps({"checkpoint": "base", "source": source}))
    return base


def test_rewrite_moves_host_paths_and_keeps_devices():
    text = " ".join(rewrite())
    assert "/a/" not in text and "hostfwd" not in text and "-qmp" not in text
    assert "-machine q35,memory-backend=pc.ram" in text
    assert "id=pc.ram,size=512M,mem-path=/c/ram.img,share=off" in text
    # A branch must not be able to change the checkpoint; the file being saved to must stay writable.
    assert "readonly=on,rom=off" in " ".join(rewrite(protect=True))
    assert "readonly" not in " ".join(rewrite(protect=True, share=True))
    assert text.endswith("-incoming defer -S")


def test_isolated_branches_have_no_network():
    isolated = rewrite(isolated=True)
    assert isolated[isolated.index("-netdev") + 1] == "user,id=net0,restrict=on"
    again = rewrite(isolated, disk="/b/disk.qcow2")
    assert again[again.index("-netdev") + 1] == "user,id=net0"


def test_rewrite_of_a_branch_replaces_its_memory_backend():
    again = rewrite(rewrite(), disk="/b/disk.qcow2", share=True)
    assert again.count("-object") == again.count("-incoming") == again.count("-S") == 1
    assert again[again.index("-machine") + 1] == "q35,memory-backend=pc.ram"
    assert "share=on" in " ".join(again)


@pytest.mark.parametrize(
    ("command", "message"),
    [
        ([part.replace("q35", "microvm") for part in COMMAND], "does not support"),
        ([part.replace("/a/disk", "/a/other") for part in COMMAND], "recorded disk"),
        (["qemu"], "not one AETHER started"),
    ],
)
def test_rewrite_refuses_guests_it_cannot_reproduce(command, message):
    with pytest.raises(TimelineError, match=message):
        rewrite(command)


def test_rank_puts_passing_then_fastest_first():
    results = [
        {"id": "broken", "passed": False},
        {"id": "slow", "passed": True, "duration_s": 9},
        {"id": "fast", "passed": True, "duration_s": 1},
        {"id": "quick-failure", "passed": False, "duration_s": 0.1},
    ]
    assert [item["id"] for item in rank(results)] == ["fast", "slow", "quick-failure", "broken"]


def test_altered_checkpoints_are_refused(timelines):
    base = make_checkpoint(timelines)
    assert timelines._load("base")["name"] == "base"
    (base / "ram.img").write_bytes(b"changed")
    with pytest.raises(TimelineError, match=r"integrity check: ram\.img"):
        timelines._load("base")
    manifest = json.loads((base / "manifest.json").read_text())
    (base / "manifest.json").write_text(json.dumps({**manifest, "source": "other"}))
    with pytest.raises(TimelineError, match="manifest failed"):
        timelines._load("base", verify=False)


@pytest.mark.parametrize("name", ["", "../x", "UPPER", "a" * 49, None, 3, "-x"])
def test_checkpoint_names_cannot_leave_their_directory(timelines, name):
    with pytest.raises(TimelineError, match="name must be"):
        timelines._checkpoint_dir(name)


def test_original_guests_never_run_commands_and_are_never_erased(timelines):
    (timelines.fleet.root / "original").mkdir()
    for vm_id in ("default", "original"):
        with pytest.raises(TimelineError, match="only in branches"):
            timelines.run_in_branch(vm_id, ["/bin/true"], 5)
        with pytest.raises(TimelineError, match="Only branches"):
            timelines.discard(vm_id, "DISCARD:" + vm_id)
        with pytest.raises(TimelineError, match="Only branches"):
            timelines.promote(vm_id, "PROMOTE:" + vm_id)
    assert (timelines.fleet.root / "original").is_dir()


def test_destructive_steps_need_exact_confirmation(timelines):
    base, branch = make_checkpoint(timelines), make_branch(timelines)
    for call in (timelines.discard, timelines.promote):
        with pytest.raises(TimelineError, match="confirmation"):
            call("b1", "yes")
    with pytest.raises(TimelineError, match="confirmation"):
        timelines.rewind("default", "base", "")
    with pytest.raises(TimelineError, match="confirmation"):
        timelines.delete_checkpoint("base", "DELETE:other")
    assert base.is_dir() and branch.is_dir()


@pytest.mark.parametrize(
    ("candidates", "options", "message"),
    [
        ({}, {}, "candidates"),
        ({f"c{i}": ["/bin/true"] for i in range(5)}, {}, "candidates"),
        ({"a": "/bin/true"}, {}, "candidate a"),
        ({"a": []}, {}, "candidate a"),
        ({"a": ["/bin/true"]}, {"check": [1]}, "check"),
        ({"a": ["/bin/true"]}, {"timeout": 0}, "timeout_s"),
        ({"a": ["/bin/true"]}, {}, "running guest"),
    ],
)
def test_trials_are_validated_before_anything_starts(timelines, candidates, options, message):
    with pytest.raises(TimelineError, match=message):
        timelines.start_trial("default", candidates, **options)
    assert timelines.overview() == {"checkpoints": [], "branches": [], "trials": []}


def trial(**changes):
    return {"id": "t1", "source": "default", "candidates": {"a": ["x"], "b": ["y"]}, "check": None, "timeout_s": 5} | {
        "status": "running",
        **changes,
    }


def test_a_failed_trial_removes_the_branches_it_made(timelines, monkeypatch):
    discarded = []

    def fork(name, branch_id):
        if branch_id == "b":
            raise VMError("no capacity")

    monkeypatch.setattr(timelines, "checkpoint", lambda *a: {"pause_ms": 1})
    monkeypatch.setattr(timelines, "fork", fork)
    monkeypatch.setattr(timelines, "discard", lambda branch_id, _: discarded.append(branch_id))
    timelines._trial_lock.acquire()
    timelines._run_trial(trial())
    [saved] = timelines.overview()["trials"]
    assert (saved["status"], saved["error"], discarded) == ("failed", "no capacity", ["a"])
    assert timelines._trial_lock.acquire(blocking=False)


def test_the_check_decides_the_winner(timelines, monkeypatch):
    def run(branch_id, argv, _):
        checking = argv == ["check"]
        return {"exit_code": int(checking and branch_id == "a"), "timed_out": False, "duration_s": 1.0, "output": ""}

    monkeypatch.setattr(timelines, "checkpoint", lambda *a: {"pause_ms": 1})
    monkeypatch.setattr(timelines, "fork", lambda *a: None)
    monkeypatch.setattr(timelines, "usage", lambda branch_id: {})
    monkeypatch.setattr(timelines, "run_in_branch", run)
    timelines._trial_lock.acquire()
    timelines._run_trial(trial(check=["check"]))
    [saved] = timelines.overview()["trials"]
    assert (saved["status"], saved["winner"]) == ("completed", "b")


def test_a_restart_marks_running_trials_interrupted(timelines):
    timelines._record(trial())
    timelines.recover()
    assert timelines.overview()["trials"][0]["status"] == "interrupted"


def test_api_requires_the_operator_and_reports_errors(timelines, tmp_path, monkeypatch):
    monkeypatch.setenv("AETHER_OPERATOR_TOKEN", TOKEN)
    handler = type(
        "TimelineHandler",
        (Handler,),
        {
            "store": JobStore(tmp_path / "jobs.sqlite3"),
            "vm": timelines.fleet.default_manager,
            "vmfleet": timelines.fleet,
            "timelines": timelines,
            "warden": Warden(timelines.fleet, Ledger(tmp_path / "ledger.sqlite3"), timelines.source_of),
            "log_message": lambda *a: None,
        },
    )
    server = LiveServer(handler)
    try:
        assert server.json("GET", "/api/timelines") == (200, {"checkpoints": [], "branches": [], "trials": []})
        for path in ("/api/vms/default/checkpoint", "/api/vms/default/trial", "/api/timelines/fork"):
            assert server.json("POST", path)[0] == 401
        status, body = server.json("POST", "/api/vms/default/checkpoint", {"name": "base"}, TOKEN)
        assert (status, body["error"]) == (400, "Only a running guest can be checkpointed")
        body = {"checkpoint": "missing", "id": "b1"}
        assert server.json("POST", "/api/timelines/fork", body, TOKEN)[0] == 404
    finally:
        server.close()


@pytest.mark.skipif(not (shutil.which("qemu-img") and VMManager._arch().qemu()), reason="QEMU is not installed")
def test_checkpoint_fork_promote_and_rewind_with_real_qemu(monkeypatch, request):
    if VMManager._arch().firmware_args() is None:
        pytest.skip("Arm firmware is not installed")
    monkeypatch.setattr(
        VMFleet,
        "_host_capacity",
        lambda self: {"effective_memory_mib": 4096, "effective_vcpus": 4, "memory_reserve_mib": 0},
    )
    # pytest's own directories are too long for Unix socket paths.
    short = tempfile.TemporaryDirectory(prefix="tl-", dir="/tmp")
    request.addfinalizer(short.cleanup)
    tmp_path = Path(short.name)
    fleet = VMFleet(VMManager(tmp_path / "v", tmp_path / "d.qcow2"), max_memory_mib=4096, max_vcpus=4)
    timelines, source = Timelines(fleet), fleet.default_manager
    source.create_disk(4)
    try:
        source.start(512, 1, "tcg")
        original_disk = source.status()["disk"]
        timelines.checkpoint("default", "base")
        assert source.reconcile()["action"] == "verified"
        assert {p.name for p in (timelines.root / "base").iterdir()} == {
            "ram.img",
            "device.state",
            "disk.qcow2",
            "manifest.json",
        }
        timelines.fork("base", "one")
        timelines.fork("base", "two")
        assert fleet.get("one").reconcile()["status"] == "running"
        assert timelines.usage("one")["memory_own_bytes"] < 512 << 20
        with pytest.raises(TimelineError, match="in use by one, two"):
            timelines.delete_checkpoint("base", "DELETE:base")

        promoted = timelines.promote("one", "PROMOTE:one")
        assert source.reconcile()["status"] == "running"
        assert source.status()["disk"] == original_disk
        timelines.rewind("default", "base", "REWIND:base")
        assert source.status()["resumed_from"] == "base"
        for branch_id in ("one", "two"):
            timelines.discard(branch_id, "DISCARD:" + branch_id)
        with pytest.raises(VMNotFoundError):
            fleet.get("one")

        # A failed switch must leave the original disk in place.
        before = Path(original_disk).stat().st_ino
        monkeypatch.setattr(timelines, "_resume_into", lambda *a: (_ for _ in ()).throw(VMError("boom")))
        with pytest.raises(TimelineError, match="disk unchanged"):
            timelines.rewind("default", promoted["undo_checkpoint"], "REWIND:" + promoted["undo_checkpoint"])
        assert Path(original_disk).stat().st_ino == before
    finally:
        for item in fleet.list_instances()["instances"]:
            manager = fleet.get(item["id"])
            manager._locked_call(timelines._quit, manager)


@pytest.mark.parametrize("new_disk", [False, True])
def test_a_swap_cut_short_by_a_crash_leaves_a_usable_disk(timelines, new_disk):
    folder = timelines.fleet.default_manager.vm_dir
    disk, previous = folder / "aetheros-overlay.qcow2", folder / ".aetheros-overlay.qcow2.previous"
    previous.write_bytes(b"old")
    if new_disk:
        disk.write_bytes(b"new")
    timelines.recover()
    assert disk.read_bytes() == (b"new" if new_disk else b"old") and not previous.exists()


def test_a_copy_keeps_the_originals_clock(tmp_path):
    def state(clock, before):
        section = b"\x04\0\0\0\x07\x08kvmclock\0\0\0\0\0\0\0\x01"
        return before + section + clock.to_bytes(8, "big") + b'\x7e\0\0\0\x07{"name": "kvmclock"}'

    original, copy = tmp_path / "stream.state", tmp_path / "device.state"
    original.write_bytes(state(95_000_000_000, b"memory" * 500_000))
    copy.write_bytes(state(3, b"other devices"))
    _keep_clock(original, copy)
    assert copy.read_bytes() == state(95_000_000_000, b"other devices")
    copy.write_bytes(b"no clock")
    with pytest.raises(TimelineError, match="clock is missing"):
        _keep_clock(original, copy)
    original.write_bytes(b"an emulated guest")
    _keep_clock(original, copy)
    assert copy.read_bytes() == b"no clock"
