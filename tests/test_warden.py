import json
import os
import shutil
import types

import pytest

from aether import warden as module
from aether.images import ImageError, Images
from aether.ledger import Ledger
from aether.machine import MachineError, Machines, check, parse
from aether.vm import VMManager
from aether.vmfleet import VMFleet
from aether.warden import PRESETS, PolicyError, Unusual, Warden, check_policy, host_joules, observed


class Clock:
    now = 1000.0

    def __call__(self):
        return self.now


class FakeGuest:
    """A running guest as the warden sees it: a process and some choices."""

    def __init__(self, proc, pid=77):
        self.proc, self.pid, self.paused, self.ticks = proc, pid, 0, 0
        self.command = ["qemu", "-m", "1024", "-smp", "2", "-netdev", "user,id=net0,restrict=on"]
        (proc / str(pid)).mkdir()
        self.write()

    def write(self):
        (self.proc / str(self.pid) / "cmdline").write_bytes("\0".join(self.command).encode())
        fields = ["S"] + ["0"] * 10 + [str(self.ticks), "0"] + ["0"] * 30
        (self.proc / str(self.pid) / "stat").write_text(f"{self.pid} (qemu (x) y) " + " ".join(fields))

    def status(self):
        state = "paused" if self.paused else "running"
        return {"status": state, "pid": self.pid, "proc_start_ticks": 5, "memory_mib": 1024, "cpus": 2}

    def features(self):
        return types.SimpleNamespace(load=lambda: {"network": "isolated", "tpm": False, "shared_folder": False})

    def pause(self):
        self.paused += 1


@pytest.fixture
def world(tmp_path):
    proc = tmp_path / "proc"
    proc.mkdir()
    (proc / "stat").write_text("cpu 0 0 0 0 0 0 0 0 0 0\n")
    root = tmp_path / "instances"
    root.mkdir()
    guest = FakeGuest(proc)
    fleet = types.SimpleNamespace(
        root=root,
        get=lambda vm_id: guest,
        list_instances=lambda: {"instances": [{"id": "web", "status": guest.status()["status"]}]},
    )
    clock = Clock()
    ledger = Ledger(tmp_path / "ledger.sqlite3")
    sources = {"copy": "web"}
    warden = Warden(fleet, ledger, sources.get, clock, proc, tmp_path / "rapl")
    return types.SimpleNamespace(warden=warden, guest=guest, ledger=ledger, clock=clock, proc=proc, tmp=tmp_path)


def test_a_policy_is_checked_before_start_and_names_what_is_missing(world):
    world.warden.set_policy("web", {"require": {"tpm": True, "network": "isolated"}, "max_memory_mib": 2048})
    with pytest.raises(PolicyError, match="tpm must be True, not False; max_memory_mib must be 2048, not 4096"):
        world.warden.allow_start("web", 4096, 1)
    assert world.ledger.entries(guest="web")[-1]["event"] == "start_refused"
    world.warden.set_policy("web", "offline")
    world.warden.allow_start("web", 4096, 1)


def test_a_running_guest_is_judged_by_its_process_not_its_settings(world):
    world.warden.set_policy("web", "offline")
    world.warden.tick()
    assert not world.guest.paused
    world.guest.command[-1] = "user,id=net0"  # started some other way, with a network
    world.guest.write()
    world.warden.tick()
    assert world.guest.paused == 1
    entry = world.ledger.entries(guest="web", event="guest_paused")[0]
    assert entry["details"]["broken"] == [{"rule": "network", "wanted": "isolated", "found": "nat"}]


def test_a_policy_edited_on_disk_stops_the_guest_from_starting_and_running(world):
    world.warden.set_policy("web", "offline")
    path = world.warden.policies
    path.write_text(json.dumps({"web": {"max_cpus": 64}}))
    for attempt in (lambda: world.warden.allow_start("web", 1024, 1), lambda: world.warden.allow("web", "stop")):
        with pytest.raises(PolicyError, match="changed outside AETHER"):
            attempt()
    world.warden.tick()
    assert world.guest.paused == 1
    path.unlink()
    with pytest.raises(PolicyError, match="changed outside AETHER"):
        world.warden.allow_start("web", 1024, 1)


def test_branches_keep_their_originals_policy_and_removal_must_be_confirmed(world):
    world.warden.set_policy("web", {"deny": ["fork", "teleport"]})
    with pytest.raises(PolicyError, match="does not allow teleport"):
        world.warden.allow("copy", "teleport")
    world.warden.allow("copy", "pause")
    with pytest.raises(ValueError, match="REMOVE:web"):
        world.warden.set_policy("web", None)
    world.warden.set_policy("web", None, "REMOVE:web")
    world.warden.allow("copy", "teleport")


def test_use_is_measured_and_a_spent_budget_pauses_the_guest_for_good(world):
    rapl = world.tmp / "rapl/intel-rapl:0"
    rapl.mkdir(parents=True)
    (rapl / "energy_uj").write_text("1000000")
    world.warden.set_policy("web", {"max_cpu_seconds": 10})
    world.warden.tick()
    hz = module.TICKS
    world.clock.now += 10
    world.guest.ticks = 8 * hz
    world.guest.write()
    (world.proc / "stat").write_text(f"cpu {16 * hz} 0 0 500 9 0 0 0 0 0\n")
    (rapl / "energy_uj").write_text("101000000")
    world.warden.tick()
    used = world.warden.overview()["guests"]["web"]
    assert used["cpu_seconds"] == 8 and used["joules"] == 50 and not world.guest.paused  # half the work, half of 100 J
    world.clock.now += 10
    world.guest.ticks = 12 * hz
    world.guest.write()
    world.warden.tick()
    assert world.guest.paused == 1
    with pytest.raises(PolicyError, match="max_cpu_seconds"):
        world.warden.allow("web", "resume")
    world.warden.close_books()
    assert world.ledger.entries(event="usage")[0]["details"]["cpu_seconds"] == 12


def test_energy_is_absent_rather_than_guessed(world):
    assert host_joules(world.tmp / "nowhere") is None
    world.warden.tick()
    assert world.warden.overview()["guests"]["web"]["joules"] is None


def test_unusual_load_is_noticed_once_it_knows_what_is_usual():
    watch = Unusual()
    assert not any(watch.see(0.1 + 0.01 * (i % 3)) for i in range(300))
    assert watch.see(1.9)
    idle = Unusual()
    assert not any(idle.see(0.0) for _ in range(100)) and not idle.see(0.2)


@pytest.mark.parametrize(
    "policy",
    [
        None,
        {},
        [],
        "strict",
        {"x": 1},
        {"deny": ["everything"]},
        {"max_cpus": 0},
        {"max_cpus": True},
        {"require": {"tpm": 1}},
    ],
)
def test_policies_with_mistakes_are_refused(policy):
    with pytest.raises(ValueError):
        check_policy(policy)
    assert all(check_policy(name) for name in PRESETS)


def test_what_a_command_line_provides():
    seen = observed(
        [
            "q",
            "-m",
            "2048",
            "-smp",
            "2,maxcpus=4",
            "-device",
            "vfio-pci,host=0000:01:00.0",
            "-tpmdev",
            "x",
            "-netdev",
            "user,id=n",
        ]
    )
    assert (seen["memory_mib"], seen["cpus"], seen["tpm"], seen["network"]) == (2048, 2, True, "nat")
    assert seen["pci_devices"] == ["0000:01:00.0"]


# --- machine files ----------------------------------------------------------------


def test_a_machine_file_has_one_meaning_and_mistakes_are_named():
    toml = 'name = "web"\nos = "debian"\npackages = ["nginx"]\n[policy]\nmax_cpus = 2\n'
    text = '{"os": "debian", "policy": {"max_cpus": 2}, "name": "web", "packages": ["nginx"]}'
    assert check(parse(toml)) == check(parse(text))
    for bad, reason in (
        ({"name": "web"}, "either os or image"),
        ({"name": "web", "os": "debian", "image": "sha256:" + "0" * 64}, "either os or image"),
        ({"name": "Web", "os": "debian"}, "name must"),
        ({"name": "web", "os": "macos"}, "os must be"),
        ({"name": "web", "os": "debian", "cpus": True}, "wrong type"),
        ({"name": "web", "os": "debian", "colour": 1}, "unknown field"),
        ({"name": "web", "os": "debian", "features": {"gpu": "fast"}}, "gpu must be"),
        ({"name": "web", "os": "debian", "packages": ["a b"]}, "not a package"),
    ):
        with pytest.raises((ImageError, ValueError), match=reason):
            check(bad)


@pytest.fixture
def machines(tmp_path, monkeypatch):
    if not shutil.which("qemu-img"):
        pytest.skip("needs qemu-img")
    fleet = VMFleet(VMManager(tmp_path / "vms", tmp_path / "unused.qcow2"), max_memory_mib=8192, max_vcpus=8)
    ledger = Ledger(tmp_path / "ledger.sqlite3")
    fleet.warden = Warden(fleet, ledger)
    images = Images(tmp_path / "images")
    os.system(f"qemu-img create -q -f qcow2 {tmp_path}/d.qcow2 16M")
    images.add(tmp_path / "d.qcow2", "debian")
    started = []
    monkeypatch.setattr(fleet, "start", lambda *a: started.append(a))
    found = Machines(fleet, images, fleet.warden, "x86_64")
    found.started = started
    return found


def test_applying_a_file_twice_changes_nothing_and_fixed_choices_are_protected(machines):
    spec = {"name": "web", "os": "debian", "policy": "offline", "features": {"network": "isolated"}}
    assert machines.plan(spec)["steps"] == ["create web", "start web"]
    first = machines.up(spec)
    assert machines.up(spec)["digest"] == first["digest"] == machines.plan(spec)["digest"]
    assert machines.warden.policy("web") == PRESETS["offline"]
    assert machines.plan({**spec, "memory_mib": 4096})["steps"][0] == "change memory_mib"
    with pytest.raises(MachineError, match="packages can only be chosen when"):
        machines.up({**spec, "packages": ["nginx"]})
    assert machines.warden.ledger.descendants("image:" + first["image"]) == ["guest:web"]
    seed = machines.fleet.root / "web/cloud-init"
    assert (
        "qemu-guest-agent" in (seed / "user-data").read_text()
        and "instance-id: web-" in (seed / "meta-data").read_text()
    )


def test_a_try_that_failed_after_creating_can_be_repeated(machines, monkeypatch):
    spec = {"name": "web", "os": "debian"}
    monkeypatch.setattr(machines.warden, "policy", lambda name: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        machines.up(spec)
    monkeypatch.undo()
    monkeypatch.setattr(machines.fleet, "start", lambda *a: machines.started.append(a))
    machines.up(spec)
    assert machines.started == [("web", 2048, 2)]


def test_a_draft_is_checked_corrected_and_never_applied(machines):
    answers = iter(["Sure!", '{"name": "web", "os": "beos"}', 'Here: {"name": "web", "os": "debian", "cpus": 1}'])
    asked = []

    def chat(messages, limit):
        asked.append(messages[-1]["content"])
        return {"text": next(answers)}

    draft = machines.draft(chat, "a small web server")
    assert draft["spec"]["cpus"] == 1 and draft["applied"] is False and "os must be" in asked[2]
    assert not (machines.fleet.root / "web").exists()
    with pytest.raises(MachineError, match="did not write a valid"):
        machines.draft(lambda *_: {"text": "no"}, "x")
