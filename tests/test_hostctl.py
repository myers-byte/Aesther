"""Hardware assignment against a small imitation of the kernel's device tree."""

import pytest

from aether import hostctl
from aether.hostctl import HostDevices, HostError

GPU, SOUND, NIC, DISK, BRIDGE = (f"0000:0{n}:00.0" for n in range(1, 6))


class Kernel(HostDevices):
    """Reacts to writes the way the PCI core does."""

    refuses = False

    def __init__(self, root):
        super().__init__(root / "sys", root / "record.json", root / "route")
        for driver in ("nvidia", "snd", "e1000", "nvme", "vfio-pci", "pcieport"):
            (self.pci / "drivers" / driver).mkdir(parents=True)
        (root / "route").write_text("Iface Destination Gateway\neth0 00000000 0101A8C0\n")

    def add(self, address, code, driver, group, **extra):
        path = self.pci / "devices" / address
        path.mkdir(parents=True)
        for name, value in {"class": "0x" + code, "vendor": "0x10de", "device": "0x1", **extra}.items():
            (path / name).write_text(str(value))
        members = self.pci.parent.parent / "kernel/iommu_groups" / group / "devices"
        members.mkdir(parents=True, exist_ok=True)
        (members / address).symlink_to(path)
        (path / "iommu_group").symlink_to(members.parent)
        (path / "driver").symlink_to(self.pci / "drivers" / driver)
        path.joinpath("home").write_text(driver)

    def _write(self, path, value):
        device = self.pci / "devices" / value
        if path.name == "unbind":
            (device / "driver").unlink()
        elif path.name == "drivers_probe":
            wanted = (device / "driver_override").read_text().strip() or (device / "home").read_text()
            if not (self.refuses and wanted == "vfio-pci"):
                (device / "driver").symlink_to(self.pci / "drivers" / wanted)
        elif path.name == "sriov_numvfs":
            assert value == "0" or path.read_text() == "0", "the kernel returns EBUSY here"
            for old in path.parent.glob("virtfn*"):
                old.unlink()
            for index in range(int(value)):
                (path.parent / f"virtfn{index}").symlink_to(self.pci / f"devices/0000:09:00.{index}")
            path.write_text(value)
        else:
            path.write_text(value)


@pytest.fixture
def host(tmp_path):
    kernel = Kernel(tmp_path)
    kernel.add(GPU, "030000", "nvidia", "1", boot_vga="0")
    kernel.add(SOUND, "040300", "snd", "1")
    kernel.add(BRIDGE, "060400", "pcieport", "1")
    kernel.add(NIC, "020000", "e1000", "2", sriov_totalvfs="4", sriov_numvfs="0")
    kernel.add(DISK, "010802", "nvme", "3")
    return kernel


def drivers(host, *addresses):
    return [host.describe(address)["driver"] for address in addresses]


def test_a_gpu_moves_with_its_whole_group_and_comes_back(host):
    assert not host.ready(GPU)
    host.assign(GPU)
    assert host.ready(GPU) and drivers(host, GPU, SOUND, BRIDGE) == ["vfio-pci", "vfio-pci", "pcieport"]
    host.assign(GPU)  # repeating it must not forget the original drivers
    host.release(GPU)
    assert drivers(host, GPU, SOUND) == ["nvidia", "snd"] and host._saved() == {}


def test_devices_the_host_depends_on_are_refused(host):
    (host._device(NIC) / "net/eth0").mkdir(parents=True)
    with pytest.raises(HostError, match="network connection"):
        host.assign(NIC)
    with pytest.raises(HostError, match="not a kind"):
        host.assign(DISK)
    (host._device(GPU) / "boot_vga").write_text("1")
    with pytest.raises(HostError, match="--screen"):
        host.assign(GPU)
    assert drivers(host, NIC, DISK, GPU) == ["e1000", "nvme", "nvidia"]


def test_a_failed_assignment_is_undone(host):
    host.refuses = True
    with pytest.raises(HostError, match="put back"):
        host.assign(GPU)
    assert drivers(host, GPU, SOUND) == ["nvidia", "snd"]


def test_sriov_slices(host):
    assert host.slice(NIC, 2)["functions"] == ["0000:09:00.0", "0000:09:00.1"]
    assert len(host.slice(NIC, 4)["functions"]) == 4  # goes through zero, as the kernel requires
    assert host.slice(NIC, 0)["slices"] == {"now": 0, "most": 4}
    for count in (5, -1, True):
        with pytest.raises(HostError):
            host.slice(NIC, count)
    with pytest.raises(HostError, match="does not support"):
        host.slice(GPU, 1)


@pytest.mark.parametrize("address", ["../../etc", "1:0.0", "", None, "0000:77:00.0"])
def test_bad_addresses(host, address):
    with pytest.raises(HostError):
        host.assign(address)


def test_mig_partitions(monkeypatch):
    calls = []

    def nvidia(*args):
        calls.append(args)
        if args == ("-L",):
            return "GPU 0: A100 (UUID: GPU-1)\n  MIG 3g.20gb     Device  0: (UUID: MIG-abc)\n"
        return "0, A100, Enabled\n1, RTX, [N/A]\n"

    monkeypatch.setattr(hostctl.shutil, "which", lambda name: "/usr/bin/" + name)
    monkeypatch.setattr(hostctl, "_nvidia", nvidia)
    assert hostctl.mig_status()["partitions"] == [{"profile": "3g.20gb", "device": 0, "uuid": "MIG-abc"}]
    hostctl.mig_split(0, ["3g.20gb", "3g.20gb"])
    assert ("mig", "-i", 0, "-cgi", "3g.20gb,3g.20gb", "-C") in calls
    for gpu, profiles in ((1, ["1g.10gb"]), (0, ["1g; reboot"])):
        with pytest.raises(HostError):
            hostctl.mig_split(gpu, profiles)
