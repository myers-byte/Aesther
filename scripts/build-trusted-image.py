#!/usr/bin/env python3
"""Turn an AetherOS kernel and root filesystem into an image that boots only if nobody changed it.

  Secure Boot firmware checks the signature on one EFI file, which holds the kernel and its
  command line. The command line holds the root hash of the filesystem, and dm-verity checks
  every block against that hash as it is read. The TPM records each step for attestation.

Needs: openssl, e2fsck, veritysetup, ukify, sbsign, mkfs.vfat, mcopy, virt-fw-vars.
"""

import argparse
import json
import re
import shutil
import subprocess
import uuid
from pathlib import Path

ARCHES = {
    "x86_64": ("linuxx64.efi.stub", "BOOTX64.EFI", "x64", "ttyS0", "/usr/share/OVMF/OVMF_VARS_4M.fd"),
    "aarch64": ("linuxaa64.efi.stub", "BOOTAA64.EFI", "aa64", "ttyAMA0", "/usr/share/AAVMF/AAVMF_VARS.fd"),
}
BLOCK = 4096


def run(*command):
    command = [str(item) for item in command]
    done = subprocess.run(command, capture_output=True, text=True)
    if done.returncode:
        raise SystemExit(f"{command[0]} failed: {(done.stderr or done.stdout).strip()}")
    return done.stdout


def make_keys(folder):
    """Create the owner's signing key once. Whoever holds it can sign an image these machines will boot."""
    key, certificate = folder / "secure-boot.key", folder / "secure-boot.crt"
    if not key.exists():
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        subject = ["-subj", "/CN=AetherOS owner key", "-days", "3650"]
        run(
            "openssl",
            "req",
            "-new",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            *subject,
            "-keyout",
            key,
            "-out",
            certificate,
        )
        key.chmod(0o600)
    return key, certificate


def add_verity(rootfs, target):
    """Copy the filesystem and append its hash tree. Returns the device-mapper table the kernel needs."""
    shutil.copyfile(rootfs, target)
    # Finish any pending journal now: once sealed, nothing can write to it. Exit code 1 means repaired.
    checked = subprocess.run(["e2fsck", "-fy", str(target)], capture_output=True, text=True)
    if checked.returncode > 1:
        raise SystemExit("the root filesystem is damaged: " + checked.stdout.strip())
    size = target.stat().st_size
    if size % BLOCK:
        raise SystemExit("the root filesystem must be a whole number of 4 KiB blocks")
    report = run("veritysetup", "format", target, target, f"--hash-offset={size}")
    root, salt = (re.search(rf"^{name}:\s+([0-9a-f]+)$", report, re.M)[1] for name in ("Root hash", "Salt"))
    blocks = size // BLOCK
    table = f"1 /dev/vda /dev/vda {BLOCK} {BLOCK} {blocks} {blocks + 1} sha256 {root} {salt} 1 panic_on_corruption"
    return root, f"root,,,ro,0 {size // 512} verity {table}"


def build(arch, kernel, rootfs, out, keys, stub=None, extra=""):
    stub_name, boot_name, efi_arch, console, variables = ARCHES[arch]
    out.mkdir(parents=True, exist_ok=True)
    key, certificate = make_keys(keys)
    root_hash, table = add_verity(rootfs, out / "root.img")
    # systemd.volatile=state keeps /var in memory, because nothing may write to the verified filesystem.
    command_line = (
        f'dm-mod.waitfor=/dev/vda dm-mod.create="{table}" root=/dev/dm-0 ro rootwait panic=5 '
        f"systemd.volatile=state console={console} {extra}"
    ).strip()
    run(
        *("ukify", "build", f"--linux={kernel}", f"--cmdline={command_line}", f"--efi-arch={efi_arch}"),
        *(f"--stub={stub or Path('/usr/lib/systemd/boot/efi') / stub_name}", "--uname=aetheros"),
        *(f"--secureboot-private-key={key}", f"--secureboot-certificate={certificate}"),
        f"--output={out / 'aetheros.efi'}",
    )
    esp = out / "boot.img"
    esp.unlink(missing_ok=True)
    size = (out / "aetheros.efi").stat().st_size
    with esp.open("wb") as handle:
        handle.truncate(max(64 << 20, size * 2))
    run("mkfs.vfat", "-n", "AETHERBOOT", esp)
    run("mmd", "-i", esp, "::/EFI", "::/EFI/BOOT")
    run("mcopy", "-i", esp, out / "aetheros.efi", f"::/EFI/BOOT/{boot_name}")
    owner = str(uuid.uuid4())
    enrol = [item for name in ("--set-pk", "--add-kek", "--add-db") for item in (name, owner, certificate)]
    run("virt-fw-vars", "--input", variables, "--output", out / "uefi-vars.fd", *enrol, "--secure-boot")
    manifest = {"arch": arch, "root_hash": root_hash, "command_line": command_line}
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--arch", choices=ARCHES, required=True)
    parser.add_argument("--kernel", type=Path, required=True)
    parser.add_argument("--rootfs", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--keys", type=Path, required=True, help="folder for your signing key; keep it private")
    parser.add_argument("--stub", type=Path, help="systemd EFI stub, when it is not installed for this architecture")
    args = parser.parse_args()
    print(json.dumps(build(args.arch, args.kernel, args.rootfs, args.out, args.keys, args.stub), indent=2))


if __name__ == "__main__":
    main()
