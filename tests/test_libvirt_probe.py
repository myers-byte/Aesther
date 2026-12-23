import subprocess

import pytest

from aether.libvirt_probe import LibvirtProbe, LibvirtProbeError, _parse_dominfo


def test_libvirt_probe_uses_read_only_local_virsh_commands(monkeypatch):
    commands = []

    def fake_run(command, **kwargs):
        commands.append(command)
        if "list" in command:
            return subprocess.CompletedProcess(command, 0, "UUID\n11111111-1111-1111-1111-111111111111\n", "")
        return subprocess.CompletedProcess(
            command,
            0,
            "Name: guest-a\nUUID: 11111111-1111-1111-1111-111111111111\n"
            "State: running\nCPU(s): 4\nMax memory: 4194304 KiB\n"
            "Used memory: 2097152 KiB\nPersistent: yes\nAutostart: enable\n",
            "",
        )

    monkeypatch.setattr("aether.libvirt_probe.shutil.which", lambda _: "/usr/bin/virsh")
    monkeypatch.setattr("aether.libvirt_probe.subprocess.run", fake_run)
    result = LibvirtProbe().snapshot()
    assert result["available"] is True
    assert result["control"] == "read_only"
    assert result["domains"][0]["name"] == "guest-a"
    assert result["domains"][0]["max_memory_mib"] == 4096
    assert result["domains"][0]["used_memory_mib"] == 2048
    assert result["domains"][0]["vcpus"] == 4
    assert all("--readonly" in command for command in commands)
    assert all("destroy" not in command and "start" not in command for command in commands)


def test_libvirt_probe_rejects_remote_uri():
    with pytest.raises(LibvirtProbeError, match="local"):
        LibvirtProbe(uri="qemu+ssh://host/system")


def test_libvirt_probe_reports_missing_virsh(monkeypatch):
    monkeypatch.setattr("aether.libvirt_probe.shutil.which", lambda _: None)
    result = LibvirtProbe().snapshot()
    assert result["available"] is False
    assert result["domains"] == []


def test_dominfo_parser_does_not_trust_non_numeric_resource_fields():
    domain = _parse_dominfo(
        "Name: guest\nState: running\nCPU(s): unknown\nMax memory: unlimited\n", "11111111-1111-1111-1111-111111111111"
    )
    assert domain["vcpus"] is None
    assert domain["max_memory_mib"] is None
    assert domain["ownership"] == "external_libvirt_domain"
