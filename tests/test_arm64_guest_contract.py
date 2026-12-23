import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_arm64_buildroot_target_is_distinct_from_x86_host_image():
    config = (ROOT / "os/buildroot-external/configs/aether_aarch64_defconfig").read_text()
    kernel = (ROOT / "os/buildroot-external/board/aether/linux-aarch64.config").read_text()
    assert "BR2_aarch64=y" in config
    assert "BR2_cortex_a55=y" in config
    assert "CONFIG_ARM64=y" in kernel
    assert "CONFIG_X86_64=y" not in kernel
    assert "BR2_PACKAGE_QEMU_GUEST_AGENT=y" in config


def test_arm64_build_and_boot_gates_are_explicit():
    build = (ROOT / "scripts/build-os-arm64.sh").read_text()
    boot = (ROOT / "scripts/boot-test-buildroot-arm64.py").read_text()
    workflow = (ROOT / ".github/workflows/aether-arm64-guest.yml").read_text()
    assert "CONFIG_PREEMPT_RT=y" in build
    assert "qemu-system-aarch64" in boot
    assert "guest-ping" in boot and "guest-info" in boot
    assert "aetheros-arm64-guest" in workflow


def test_aetheros_python_has_every_module_the_control_plane_imports():
    """Buildroot leaves these out unless asked, and the service then cannot start inside AetherOS."""
    optional = {"zlib": "ZLIB", "gzip": "ZLIB", "zipfile": "ZLIB", "bz2": "BZIP2", "lzma": "XZ", "ssl": "SSL"}
    optional |= {"sqlite3": "SQLITE", "readline": "READLINE", "curses": "CURSES", "xml": "PYEXPAT"}
    optional |= {"unicodedata": "UNICODEDATA"}
    needed = set()
    for path in (ROOT / "src").rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            names = [item.name for item in node.names] if isinstance(node, ast.Import) else []
            if isinstance(node, ast.ImportFrom) and not node.level:
                names = [node.module]
            needed |= {optional[name.split(".")[0]] for name in names if name.split(".")[0] in optional}
    config = (ROOT / "os/buildroot-external/package/aether-control/Config.in").read_text()
    assert "ZLIB" in needed
    assert not [name for name in needed if f"select BR2_PACKAGE_PYTHON3_{name}\n" not in config]
