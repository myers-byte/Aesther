import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def fake_cloud_localds(bin_dir: Path):
    tool = bin_dir / "cloud-localds"
    tool.write_text(
        "#!/usr/bin/env bash\n"
        "set -euo pipefail\n"
        'while [[ "$1" == --* ]]; do shift; done\n'
        'out="$1"\n'
        "printf 'AETHER-CIDATA' > \"$out\"\n",
        encoding="utf-8",
    )
    tool.chmod(0o755)


def test_cloud_init_seed_builds_nocloud_iso(tmp_path):
    source = tmp_path / "seed"
    source.mkdir()
    (source / "user-data").write_text("#cloud-config\nusers: []\n", encoding="utf-8")
    (source / "network-config").write_text("version: 2\n", encoding="utf-8")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake_cloud_localds(bin_dir)
    output = tmp_path / "out" / "seed.iso"
    env = dict(os.environ, PATH=str(bin_dir) + os.pathsep + os.environ["PATH"])
    result = subprocess.run(
        ["bash", str(ROOT / "scripts/cloud-init-seed.sh"), str(source), str(output)],
        env=env,
        text=True,
        capture_output=True,
        check=True,
    )
    assert output.read_bytes() == b"AETHER-CIDATA"
    assert "Cloud-init NoCloud seed created" in result.stdout
    assert not list(output.parent.glob(".aether-cloud-init.*"))


def test_cloud_init_requires_user_data(tmp_path):
    source = tmp_path / "seed"
    source.mkdir()
    result = subprocess.run(
        ["bash", str(ROOT / "scripts/cloud-init-seed.sh"), str(source), str(tmp_path / "seed.iso")],
        text=True,
        capture_output=True,
    )
    assert result.returncode == 2
    assert "user-data" in result.stderr


def test_cloud_init_rejects_symlink_inputs(tmp_path):
    source = tmp_path / "seed"
    source.mkdir()
    target = tmp_path / "outside"
    target.write_text("#cloud-config\n", encoding="utf-8")
    (source / "user-data").symlink_to(target)
    result = subprocess.run(
        ["bash", str(ROOT / "scripts/cloud-init-seed.sh"), str(source), str(tmp_path / "seed.iso")],
        text=True,
        capture_output=True,
    )
    assert result.returncode == 2
    assert "symlink" in result.stderr


def test_cloud_init_rejects_oversized_user_data(tmp_path):
    source = tmp_path / "seed"
    source.mkdir()
    (source / "user-data").write_bytes(b"x" * (262144 + 1))
    result = subprocess.run(
        ["bash", str(ROOT / "scripts/cloud-init-seed.sh"), str(source), str(tmp_path / "seed.iso")],
        text=True,
        capture_output=True,
    )
    assert result.returncode == 2
    assert "256 KiB" in result.stderr


def test_run_vm_attaches_read_only_cloud_init_seed_when_configured(tmp_path):
    source = tmp_path / "cloud-init"
    source.mkdir()
    (source / "user-data").write_text("#cloud-config\nusers: []\n", encoding="utf-8")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake_cloud_localds(bin_dir)
    qemu = bin_dir / "qemu-system-x86_64"
    qemu.write_text(
        '#!/usr/bin/env bash\nprintf \'%s\\n\' "$@" > "$AETHER_QEMU_CAPTURE"\n',
        encoding="utf-8",
    )
    qemu.chmod(0o755)
    disk = tmp_path / "guest.qcow2"
    disk.write_bytes(b"qcow2-test")
    seed = tmp_path / "seed.iso"
    env = dict(
        os.environ,
        PATH=str(bin_dir) + os.pathsep + os.environ["PATH"],
        AETHER_DISK=str(disk),
        AETHER_ACCEL="tcg",
        AETHER_CLOUD_INIT_DIR=str(source),
        AETHER_CLOUD_INIT_OUTPUT=str(seed),
        AETHER_QEMU_CAPTURE=str(tmp_path / "qemu-args.txt"),
    )
    subprocess.run(["bash", str(ROOT / "scripts/run-vm.sh")], env=env, check=True)
    args = (tmp_path / "qemu-args.txt").read_text(encoding="utf-8").splitlines()
    drives = [args[i + 1] for i, item in enumerate(args[:-1]) if item == "-drive"]
    cloud_drive = next(item for item in drives if "format=raw" in item)
    assert str(seed) in cloud_drive
    assert "readonly=on" in cloud_drive


def test_cloud_init_rejects_output_inside_input_directory(tmp_path):
    source = tmp_path / "seed"
    source.mkdir()
    (source / "user-data").write_text("#cloud-config\\n", encoding="utf-8")
    result = subprocess.run(
        ["bash", str(ROOT / "scripts/cloud-init-seed.sh"), str(source), str(source / "seed.iso")],
        text=True,
        capture_output=True,
    )
    assert result.returncode == 2
    assert "outside" in result.stderr


def test_cloud_init_rejects_non_file_network_config(tmp_path):
    source = tmp_path / "seed"
    source.mkdir()
    (source / "user-data").write_text("#cloud-config\\n", encoding="utf-8")
    (source / "network-config").mkdir()
    result = subprocess.run(
        ["bash", str(ROOT / "scripts/cloud-init-seed.sh"), str(source), str(tmp_path / "seed.iso")],
        text=True,
        capture_output=True,
    )
    assert result.returncode == 2
    assert "regular file" in result.stderr
