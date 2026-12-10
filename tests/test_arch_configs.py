from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

def test_architecture_defconfigs_exist():
    for name in ("aether_x86_64_defconfig", "aether_aarch64_defconfig", "aether_riscv64_defconfig"):
        assert (ROOT / "os/buildroot-external/configs" / name).is_file()

def test_architecture_kernel_fragments_exist():
    for name in ("linux.config", "linux-arm64.config", "linux-riscv64.config"):
        assert (ROOT / "os/buildroot-external/board/aether" / name).is_file()
