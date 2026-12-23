from aether.vm import VMManager


def test_start_aetheros_uses_kernel_and_writable_overlay(tmp_path, monkeypatch):
    monkeypatch.setenv("AETHER_VM_ARCH", "x86_64")
    kernel = tmp_path / "bzImage"
    rootfs = tmp_path / "rootfs.ext4"
    kernel.write_bytes(b"kernel")
    rootfs.write_bytes(b"rootfs")
    monkeypatch.setenv("AETHER_KERNEL", str(kernel))
    monkeypatch.setenv("AETHER_ROOTFS", str(rootfs))
    monkeypatch.setattr("aether.guest_features.can_protect_memory", lambda qemu: True)
    monkeypatch.setattr("aether.vm.shutil.which", lambda name: "/usr/bin/" + name)
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        (tmp_path / "vms" / "aetheros-overlay.qcow2").write_bytes(b"overlay")

    monkeypatch.setattr("aether.vm.subprocess.run", fake_run)
    captured = {}

    def fake_launch(self, cmd, selected, memory, cpus, disk, mode, extra=None):
        captured.update(command=cmd, accelerator=selected, disk=str(disk), mode=mode, extra=extra)
        return {"status": "running", "boot_mode": mode}

    monkeypatch.setattr(VMManager, "_launch_unlocked", fake_launch)
    vm = VMManager(tmp_path / "vms", tmp_path / "guest.qcow2")
    result = vm.start_aetheros(memory_mib=1024, cpus=2, accelerator="tcg")
    assert result["boot_mode"] == "aetheros-image"
    assert captured["mode"] == "aetheros-image"
    assert captured["disk"].endswith("aetheros-overlay.qcow2")
    assert "-no-user-config" in captured["command"]
    assert "-nodefaults" in captured["command"]
    assert "-kernel" in captured["command"]
    assert "root=/dev/vda rootwait rw console=ttyS0" in captured["command"]
    assert calls and calls[0][1] == "create"
