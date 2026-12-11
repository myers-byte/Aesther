from pathlib import Path


def test_debian_live_image_includes_rsvg_compatibility_for_boot_asset_conversion():
    root = Path(__file__).resolve().parents[1]
    build = (root / "os/debian-live/build.sh").read_text(encoding="utf-8")
    packages = (root / "os/debian-live/aetheros.list.chroot").read_text(encoding="utf-8")
    assert "command -v rsvg-convert" in build
    assert "ln -sfn /usr/bin/rsvg-convert" in build
    assert "librsvg2-bin" in packages


def test_debian_live_build_preinstalls_python_runtime_offline_at_first_boot():
    root = Path(__file__).resolve().parents[1]
    build = (root / "os/debian-live/build.sh").read_text(encoding="utf-8")
    assert "0500-aether-python-venv.hook.chroot" in build
    assert "pip install --disable-pip-version-check --no-cache-dir /opt/aesther" in build
    assert "import aether.api, nats" in build
