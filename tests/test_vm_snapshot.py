import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "vm-snapshot.sh"


def fake_qemu_img(tmp_path):
    tool = tmp_path / "qemu-img"
    tool.write_text("""#!/usr/bin/env python3
import json, shutil, sys
from pathlib import Path
args = sys.argv[1:]
if args[0] == "info":
    print(json.dumps({"format": "qcow2"}))
elif args[0] == "check":
    if not Path(args[-1]).is_file():
        raise SystemExit(1)
elif args[0] == "convert":
    shutil.copyfile(args[-2], args[-1])
else:
    raise SystemExit("unsupported fake qemu-img command: " + " ".join(args))
""")
    tool.chmod(0o755)
    return tool


def run_snapshot(tmp_path, *args, extra_env=None):
    disk = tmp_path / "guest.qcow2"
    snapshots = tmp_path / "snapshots"
    tool = fake_qemu_img(tmp_path)
    env = os.environ.copy()
    env.update({
        "AETHER_DISK": str(disk),
        "AETHER_SNAPSHOT_DIR": str(snapshots),
        "AETHER_QEMU_IMG": str(tool),
    })
    if extra_env:
        env.update(extra_env)
    return subprocess.run(
        ["bash", str(SCRIPT), *args],
        cwd=ROOT,
        env=env,
        text=True,
        capture_output=True,
        timeout=10,
    )


def test_snapshot_create_list_and_verified_restore(tmp_path):
    disk = tmp_path / "guest.qcow2"
    disk.write_bytes(b"original-guest-state")

    created = run_snapshot(tmp_path, "create", "known-good")
    assert created.returncode == 0, created.stderr
    snapshot = tmp_path / "snapshots" / "known-good.qcow2"
    digest_file = Path(str(snapshot) + ".sha256")
    assert snapshot.read_bytes() == b"original-guest-state"
    assert digest_file.read_text().strip() == hashlib.sha256(snapshot.read_bytes()).hexdigest()

    listed = run_snapshot(tmp_path, "list")
    assert listed.returncode == 0
    assert "VERIFIED known-good" in listed.stdout

    disk.write_bytes(b"damaged-guest-state")
    restored = run_snapshot(tmp_path, "restore", "known-good", "RESTORE:known-good")
    assert restored.returncode == 0, restored.stderr
    assert disk.read_bytes() == b"original-guest-state"
    assert (tmp_path / "snapshots" / "pre-restore-" ).parent == tmp_path / "snapshots"
    assert any((tmp_path / "snapshots").glob("pre-restore-*.qcow2"))


def test_restore_requires_exact_confirmation(tmp_path):
    disk = tmp_path / "guest.qcow2"
    disk.write_bytes(b"keep-this-state")
    run_snapshot(tmp_path, "create", "safe")
    disk.write_bytes(b"must-not-change")
    result = run_snapshot(tmp_path, "restore", "safe", "yes")
    assert result.returncode == 6
    assert disk.read_bytes() == b"must-not-change"


def test_snapshot_refuses_a_disk_open_by_another_process(tmp_path):
    disk = tmp_path / "guest.qcow2"
    disk.write_bytes(b"guest")
    tool = fake_qemu_img(tmp_path)
    env = os.environ.copy()
    env.update({
        "AETHER_DISK": str(disk),
        "AETHER_SNAPSHOT_DIR": str(tmp_path / "snapshots"),
        "AETHER_QEMU_IMG": str(tool),
    })
    with disk.open("rb") as held_open:
        result = subprocess.run(
            ["bash", str(SCRIPT), "create", "unsafe"],
            cwd=ROOT,
            env=env,
            text=True,
            capture_output=True,
            timeout=10,
        )
    assert result.returncode == 3
    assert "stop the VM first" in result.stderr
