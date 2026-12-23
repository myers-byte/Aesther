"""Hand host hardware to guests: PCI passthrough, SR-IOV slices and NVIDIA MIG partitions.

Reading is open to the control plane. Changing needs root and runs only from the command
line (``sudo aether host …``), so neither the web API nor an agent can detach a device.
Every change records what was there before, and ``release`` puts it back.
"""

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

ADDRESS = re.compile(r"[0-9a-f]{4}:[0-9a-f]{2}:[0-9a-f]{2}\.[0-7]")
# PCI classes that may be given away. Storage controllers are excluded: one may hold the host's own disk.
KINDS = {"02": "network", "03": "graphics", "0403": "audio", "12": "accelerator"}


class HostError(ValueError):
    pass


class HostDevices:
    def __init__(self, sys="/sys", record="/var/lib/aether/host-devices.json", routes="/proc/net/route"):
        self.pci = Path(sys) / "bus/pci"
        self.record, self.routes = Path(record), Path(routes)

    # --- reading ------------------------------------------------------------

    def _device(self, address):
        if not isinstance(address, str) or not ADDRESS.fullmatch(address):
            raise HostError("a device address looks like 0000:01:00.0")
        path = self.pci / "devices" / address
        if not path.exists():
            raise HostError(f"no device {address}")
        return path

    @staticmethod
    def _text(path):
        try:
            return path.read_text().strip()
        except OSError:
            return ""

    @staticmethod
    def _link(path):
        return path.resolve().name if path.exists() else None

    def describe(self, address):
        path = self._device(address)
        code = self._text(path / "class").removeprefix("0x")
        slices = self._text(path / "sriov_totalvfs")
        return {
            "address": address,
            "kind": KINDS.get(code[:4]) or KINDS.get(code[:2]) or "other",
            "bridge": code.startswith("06"),
            "vendor": self._text(path / "vendor"),
            "device": self._text(path / "device"),
            "driver": self._link(path / "driver"),
            "iommu_group": self._link(path / "iommu_group"),
            "in_use_as_screen": self._text(path / "boot_vga") == "1",
            "slices": {"now": int(self._text(path / "sriov_numvfs") or 0), "most": int(slices)} if slices else None,
        }

    def list(self):
        folder = self.pci / "devices"
        items = [self.describe(path.name) for path in sorted(folder.iterdir())] if folder.is_dir() else []
        return [item for item in items if item["kind"] != "other" or item["slices"]]

    def group(self, address):
        """Everything the hardware cannot isolate from this device. It is passed through together or not at all."""
        members = self._device(address) / "iommu_group/devices"
        if not members.is_dir():
            raise HostError("this computer has no IOMMU; enable VT-d or AMD-Vi in its firmware and kernel")
        described = [self.describe(path.name) for path in sorted(members.iterdir())]
        return [item for item in described if not item["bridge"]]

    def ready(self, address):
        return all(item["driver"] == "vfio-pci" for item in self.group(address))

    def _carries_default_route(self, address):
        names = {path.name for path in (self._device(address) / "net").glob("*")}
        rows = [line.split() for line in self._text(self.routes).splitlines()[1:]]
        return any(row[0] in names and row[1] == "00000000" for row in rows if len(row) > 2)

    # --- changing -----------------------------------------------------------

    @staticmethod
    def _write(path, value):
        try:
            path.write_text(value)
        except OSError as error:
            raise HostError(f"the kernel refused {path}: {error.strerror}") from error

    def _saved(self):
        try:
            return json.loads(self.record.read_text())
        except FileNotFoundError:
            return {}

    def _save(self, saved):
        self.record.parent.mkdir(parents=True, exist_ok=True)
        partial = self.record.with_suffix(".tmp")
        partial.write_text(json.dumps(saved, indent=2) + "\n")
        os.replace(partial, self.record)

    def _set_driver(self, address, driver):
        path = self._device(address)
        self._write(path / "driver_override", driver or "\n")
        if (path / "driver").exists():
            self._write(path / "driver/unbind", address)
        self._write(self.pci / "drivers_probe", address)

    def assign(self, address, screen=False, owner=None):
        """Detach a device and its whole group from the host so that a guest can use it."""
        members = self.group(address)
        for item in members:
            where = item["address"]
            if item["kind"] == "other":
                raise HostError(f"{where} shares the device's group and is not a kind that can be given away")
            if item["in_use_as_screen"] and not screen:
                raise HostError(f"{where} drives this computer's screen; add --screen if you can manage without it")
            if self._carries_default_route(where):
                raise HostError(f"{where} carries this computer's network connection")
        saved = self._saved()
        saved |= {item["address"]: item["driver"] for item in members if item["driver"] != "vfio-pci"}
        self._save(saved)
        for item in members:
            if item["driver"] != "vfio-pci":
                self._set_driver(item["address"], "vfio-pci")
        if not self.ready(address):
            self.release(address)
            raise HostError(
                "the vfio-pci driver did not take the device; is its module loaded? Everything was put back"
            )
        node = Path("/dev/vfio") / members[0]["iommu_group"]
        if owner and node.exists():
            shutil.chown(node, owner, owner)
        return self.group(address)

    def release(self, address):
        """Give a group back to the drivers it had."""
        saved = self._saved()
        for item in self.group(address):
            if item["address"] in saved:
                self._set_driver(item["address"], None)
                del saved[item["address"]]
        self._save(saved)
        return self.group(address)

    def slice(self, address, count):
        """Split an SR-IOV network card or GPU into virtual functions; 0 removes them."""
        item = self.describe(address)
        if not item["slices"]:
            raise HostError("this device does not support SR-IOV")
        if type(count) is not int or not 0 <= count <= item["slices"]["most"]:
            raise HostError(f"choose from 0 to {item['slices']['most']} slices")
        control = self._device(address) / "sriov_numvfs"
        if item["slices"]["now"] and count != item["slices"]["now"]:
            self._write(control, "0")  # the kernel only changes the number from zero
        if count != item["slices"]["now"]:
            self._write(control, str(count))
        functions = sorted(path.resolve().name for path in self._device(address).glob("virtfn*"))
        return {**self.describe(address), "functions": functions}


# --- NVIDIA MIG ------------------------------------------------------------


def _nvidia(*args):
    tool = shutil.which("nvidia-smi")
    if not tool:
        raise HostError("nvidia-smi is not installed")
    result = subprocess.run([tool, *map(str, args)], capture_output=True, text=True, timeout=60)
    if result.returncode:
        raise HostError("nvidia-smi: " + (result.stderr or result.stdout).strip()[-300:])
    return result.stdout


def mig_status():
    if not shutil.which("nvidia-smi"):
        return {"available": False, "reason": "nvidia-smi is not installed", "gpus": []}
    fields = "index,name,mig.mode.current"
    gpus = []
    for line in _nvidia(f"--query-gpu={fields}", "--format=csv,noheader").strip().splitlines():
        index, name, mode = (part.strip() for part in line.split(","))
        gpus.append({"index": int(index), "name": name, "mig": {"Enabled": True, "Disabled": False}.get(mode)})
    partitions = re.findall(r"MIG (\S+)\s+Device\s+(\d+): \(UUID: (\S+)\)", _nvidia("-L"))
    return {
        "available": any(gpu["mig"] is not None for gpu in gpus),
        "gpus": gpus,
        "partitions": [{"profile": p, "device": int(d), "uuid": u} for p, d, u in partitions],
    }


def mig_split(gpu, profiles):
    """Replace a GPU's partitions, for example with ``["3g.20gb", "3g.20gb"]``. An empty list turns MIG off."""
    state = next((item for item in mig_status()["gpus"] if item["index"] == gpu), None)
    if state is None or state["mig"] is None:
        raise HostError(f"GPU {gpu} does not support MIG")
    if not all(re.fullmatch(r"\d+g\.\d+gb(\+[a-z]+)?", item) for item in profiles):
        raise HostError("a profile looks like 1g.10gb")
    if state["mig"]:
        for kind in ("-dci", "-dgi"):
            try:
                _nvidia("mig", "-i", gpu, kind)
            except HostError as error:
                if "No" not in str(error):  # nothing to remove is fine; a partition in use is not
                    raise
    _nvidia("-i", gpu, "-mig", 1 if profiles else 0)
    if profiles:
        _nvidia("mig", "-i", gpu, "-cgi", ",".join(profiles), "-C")
    return mig_status()
