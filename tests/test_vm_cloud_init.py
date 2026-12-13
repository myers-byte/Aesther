import os
from pathlib import Path

import pytest

from aether.vm import VMError, VMManager


def test_vm_manager_attaches_read_only_cloud_init_seed(tmp_path, monkeypatch):
    source = tmp_path / "cloud-init"
    source.mkdir()
    (source / "user-data").write_text("#cloud-config\nusers: []\n", encoding="utf-8")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    cloud_localds = bin_dir / "cloud-localds"
    cloud_localds.write_text(
        "#!/usr/bin/env bash\n"
        "set -euo pipefail\n"
        "while [[ \"$1\" == --* ]]; do shift; done\n"
        "printf 'CIDATA' > \"$1\"\n",
        encoding="utf-8",
    )
    cloud_localds.chmod(0o755)
    monkeypatch.setenv("PATH", str(bin_dir) + os.pathsep + os.environ["PATH"])
    seed = tmp_path / "seed.iso"
    monkeypatch.setenv("AETHER_CLOUD_INIT_DIR", str(source))
    monkeypatch.setenv("AETHER_CLOUD_INIT_OUTPUT", str(seed))
    monkeypatch.setattr("aether.vm.shutil.which", lambda name: "/usr/bin/" + name)

    disk = tmp_path / "guest.qcow2"
    disk.write_bytes(b"qcow2")
    captured = {}

    def fake_launch(self, command, selected, memory, cpus, disk_path, mode, extra=None):
        captured["command"] = command
        return {"status": "running", "boot_mode": mode}

    monkeypatch.setattr(VMManager, "_launch_unlocked", fake_launch)
    result = VMManager(tmp_path / "vms", disk).start(accelerator="tcg")

    assert result["status"] == "running"
    assert seed.read_bytes() == b"CIDATA"
    drive_args = [captured["command"][i + 1] for i, item in enumerate(captured["command"][:-1]) if item == "-drive"]
    assert any(str(seed) in item and "readonly=on" in item and "if=virtio" in item for item in drive_args)


def test_vm_manager_rejects_missing_cloud_init_directory(tmp_path, monkeypatch):
    disk = tmp_path / "guest.qcow2"
    disk.write_bytes(b"qcow2")
    monkeypatch.setenv("AETHER_CLOUD_INIT_DIR", str(tmp_path / "missing"))
    monkeypatch.setattr("aether.vm.shutil.which", lambda name: "/usr/bin/" + name)
    with pytest.raises(VMError, match="existing directory"):
        VMManager(tmp_path / "vms", disk).start(accelerator="tcg")
