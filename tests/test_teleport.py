import json
import shutil
import tempfile
import zlib
from pathlib import Path

import pytest

from aether.federation import Federation
from aether.jobs import JobStore
from aether.teleport import PIECE, Teleport, safe_command
from aether.timelines import TimelineError, Timelines, _qemu_img
from aether.vm import VMManager
from aether.vmfleet import VMFleet

DISK = "/a/disk.qcow2"
GOOD = [
    *("/usr/bin/qemu-system-x86_64", "-no-user-config", "-nodefaults", "-name", "aether-default", "-machine", "q35"),
    *("-accel", "tcg", "-cpu", "max", "-m", "512", "-smp", "1", "-kernel", "/a/kernel"),
    *("-drive", f"file={DISK},if=virtio,format=qcow2,discard=unmap,detect-zeroes=unmap"),
    *("-netdev", "user,id=net0,hostfwd=tcp:127.0.0.1:2222-:22", "-device", "virtio-net-pci,netdev=net0,romfile="),
    *("-chardev", "socket,path=/a/agent.sock,server=on,wait=off,id=qga0", "-serial", "file:/a/serial"),
    *("-object", "rng-random,id=rng0,filename=/dev/urandom", "-qmp", "unix:/a/qmp,server=on,wait=off"),
]


def test_a_received_command_is_rebuilt_from_known_parts():
    made = safe_command(GOOD, DISK, "/local/qemu", Path("/local/kernel"))
    text = " ".join(made)
    assert made[0] == "/local/qemu" and "/local/kernel" in made
    assert "/a/" not in text and "hostfwd" not in text and "-qmp" not in text


@pytest.mark.parametrize(
    "extra",
    [
        ["-device", "vfio-pci,host=0000:01:00.0"],
        ["-virtfs", "local,path=/,mount_tag=x,security_model=none"],
        ["-netdev", "user,id=net0,guestfwd=tcp:10.0.2.9:80-cmd:reboot"],
        ["-netdev", "tap,id=net0,script=/tmp/evil"],
        ["-drive", "file=/etc/shadow,if=virtio,format=raw"],
        ["-incoming-evil", "exec:id"],
        ["-chardev", "pipe,id=qga0,path=/tmp/x"],
        ["-object", "rng-random,id=rng0,filename=/etc/shadow"],
        ["-object", "secret,id=s,file=/etc/shadow"],
        ["-machine", "q35,kernel=/etc/shadow"],
        ["-device", "virtio-net-pci,netdev=net0,romfile=/etc/shadow"],
        ["-machine", "virt,dumpdtb=written"],
        ["-machine", "q35,firmware=local"],
        ["-device", "virtio-net-pci,netdev=net0,romfile=local"],
        ["-readconfig", "/etc/passwd"],
        ["-global", "driver=x"],
        ["-daemonize"],
    ],
)
def test_a_received_command_cannot_reach_this_computer(extra):
    with pytest.raises(TimelineError):
        safe_command([*GOOD, *extra], DISK, "/local/qemu", Path("/k"))


def test_a_second_disk_or_no_disk_is_refused():
    with pytest.raises(TimelineError):
        safe_command([*GOOD, "-drive", f"file={DISK},if=virtio,format=qcow2"], DISK, "q", "/k")
    with pytest.raises(TimelineError):
        safe_command(["q", "-m", "512", "-machine", "q35"], DISK, "q", None)
    swapped = [item.replace(DISK, "/etc/shadow") for item in GOOD]
    assert "/etc/shadow" not in " ".join(safe_command(swapped, "/etc/shadow", "q", "/k"))


class Computer:
    def __init__(self, root, name, accept=("receive_checkpoint",)):
        (root / name).mkdir()
        fleet = VMFleet(VMManager(root / name / "v", root / name / "d.qcow2"), max_memory_mib=4096, max_vcpus=4)
        self.timelines = Timelines(fleet)
        self.node = Federation(root / name / "node", JobStore(root / name / "jobs.sqlite3"), name, accept)
        self.node.teleport = Teleport(self.timelines)
        self.port = self.node.start("127.0.0.1", 0)

    def stop(self):
        self.node.stop()
        for item in self.timelines.fleet.list_instances()["instances"]:
            manager = self.timelines.fleet.get(item["id"])
            manager._locked_call(self.timelines._quit, manager)


@pytest.fixture
def computers(monkeypatch):
    if not (shutil.which("qemu-img") and shutil.which("openssl") and VMManager._arch().qemu()):
        pytest.skip("QEMU or openssl is not installed")
    if VMManager._arch().firmware_args() != []:
        pytest.skip("this test starts a guest that needs no firmware file")
    capacity = {"effective_memory_mib": 4096, "effective_vcpus": 4, "memory_reserve_mib": 0}
    monkeypatch.setattr(VMFleet, "_host_capacity", lambda self: capacity)
    made = []
    with tempfile.TemporaryDirectory(prefix="tp-", dir="/tmp") as name:

        def make(label, **options):
            made.append(Computer(Path(name), label, **options))
            for other in made[:-1]:
                other.node.add(label, f"127.0.0.1:{made[-1].port}", made[-1].node.identity())
                made[-1].node.add(other.node.name, f"127.0.0.1:{other.port}", other.node.identity())
            return made[-1]

        yield make
        for computer in made:
            computer.stop()


def test_a_running_machine_moves_to_another_computer(computers):
    here, there = computers("here"), computers("there")
    source = here.timelines.fleet.default_manager
    source.create_disk(4)
    source.start(512, 1, "tcg")
    source._qmp("human-monitor-command", {"command-line": 'qemu-io virtio0 "write -P 0x77 1M 64k"'})
    here.timelines.checkpoint("default", "moment")
    first = here.node.teleport.send(here.node, "there", "moment")
    assert first["checkpoint"] == "here-moment" and 0 < first["pieces_sent"] < first["pieces"] / 2

    there.timelines.fork("here-moment", "arrived")
    landed = there.timelines.fleet.get("arrived")
    assert landed._qmp("query-status")["status"] == "running"
    assert landed.status()["resumed_from"] == "here-moment"
    answer = landed._qmp("human-monitor-command", {"command-line": 'qemu-io virtio0 "read -P 0x77 1M 64k"'})
    assert "failed" not in str(answer)
    assert (
        there.timelines._load("here-moment")["files"]["ram.img"] == here.timelines._load("moment")["files"]["ram.img"]
    )

    here.timelines.checkpoint("default", "later")
    second = here.node.teleport.send(here.node, "there", "later")
    assert second["pieces_sent"] < first["pieces_sent"]  # what both have in common stayed here


def test_a_machine_is_received_only_with_permission_and_only_as_sent(computers):
    here, there = computers("here"), computers("there")
    computers("closed", accept=())
    source = here.timelines.fleet.default_manager
    source.create_disk(4)
    source.start(512, 1, "tcg")
    here.timelines.checkpoint("default", "moment")
    with pytest.raises(ValueError, match="does not accept checkpoints"):
        here.node.teleport.send(here.node, "closed", "moment")

    work = here.timelines.root / ".w"
    work.mkdir()
    offer, files = here.node.teleport.pack("moment", work)

    def begin(**changes):
        return here.node.call("there", "POST", "/node/teleport", {**offer, **changes})

    for change in (
        {"qemu": "1.0"},
        {"arch": "../x"},
        {"manifest": {**offer["manifest"], "name": "../../escape"}},
        {"manifest": {**offer["manifest"], "command": [*offer["manifest"]["command"], "-device", "vfio-pci,host=1"]}},
        {"files": {**offer["files"], "../../evil": offer["files"]["ram.img"]}},
        {"files": {**offer["files"], "ram.img": {**offer["files"]["ram.img"], "size": 1 << 50}}},
    ):
        with pytest.raises(ValueError):
            begin(**change)

    answer = begin()
    index = answer["need"]["ram.img"][0]
    path = f"/node/teleport/{answer['id']}/ram.img/{index}"
    for bad in (zlib.compress(b"other"), b"not compressed", zlib.compress(bytes(PIECE * 40))):
        with pytest.raises(ValueError, match="damaged"):
            here.node.call("there", "PUT", path, raw=bad)
    with pytest.raises(ValueError, match="not what was sent"):
        here.node.call("there", "POST", "/node/teleport/finish", {"id": answer["id"]}, timeout=60)
    assert there.timelines._names() == []
    assert files["ram.img"].is_file()


def test_a_received_disk_may_not_refer_to_files_here(computers, tmp_path):
    """A disk image can borrow its contents from any file by name, such as a password file."""
    there = computers("there")
    secret = tmp_path / "secret"
    secret.write_bytes(b"s" * 65536)
    teleport, work = there.node.teleport, there.timelines.root / ".incoming/peer"
    work.mkdir(parents=True)
    _qemu_img("create", "-f", "qcow2", "-F", "raw", "-b", secret, work / "disk.qcow2")
    from aether.timelines import _digest

    offer = {"id": "t", "as": "x", "files": {"disk.qcow2": {"sha256": _digest(work / "disk.qcow2"), "pieces": []}}}
    (work / "offer.json").write_text(json.dumps(offer))
    with pytest.raises(TimelineError, match="refers to other files"):
        teleport.finish("peer", "t")
