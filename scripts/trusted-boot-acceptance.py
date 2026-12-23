#!/usr/bin/env python3
"""Boot a trusted AetherOS image, then attack it. Runs the real firmware, kernel and a software TPM."""

import argparse
import importlib.util
import json
import os
import platform
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from aether import attestation  # noqa: E402
from aether.guest_agent import GuestAgentClient, GuestAgentError  # noqa: E402
from aether.timelines import AS_SERVICE, Timelines  # noqa: E402

spec = importlib.util.spec_from_file_location("builder", ROOT / "scripts/build-trusted-image.py")
builder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(builder)

FIRMWARE = {
    "x86_64": ("/usr/share/OVMF/OVMF_CODE_4M.secboot.fd", ["-machine", "q35,smm=on"], "tpm-crb"),
    "aarch64": (
        "/usr/share/AAVMF/AAVMF_CODE.secboot.fd",
        ["-machine", "virt,acpi=off", "-cpu", "max"],
        "tpm-tis-device",
    ),
}


def ok(text):
    print("ok:", text, flush=True)


class Machine:
    def __init__(self, folder, arch, image, tpm):
        self.folder, self.arch, self.image, self.tpm = folder, arch, image, tpm
        self.serial, self.agent = folder / "serial.log", folder / "agent.sock"

    def __enter__(self):
        for path in (self.serial, self.agent, self.folder / "tpm.sock"):
            path.unlink(missing_ok=True)
        self.tpm.mkdir(exist_ok=True)
        link = self.folder / "tpm.sock"
        state, control = f"dir={self.tpm}", f"type=unixio,path={link}"
        self.emulator = subprocess.Popen(["swtpm", "socket", "--tpm2", "--tpmstate", state, "--ctrl", control])
        while not link.exists():
            time.sleep(0.02)
        code, machine, device = FIRMWARE[self.arch]
        variables = self.folder / "vars.fd"
        shutil.copyfile(self.image / "uefi-vars.fd", variables)
        same = self.arch == platform.machine() and os.access("/dev/kvm", os.R_OK | os.W_OK)
        self.qemu = subprocess.Popen(
            [
                *(
                    f"qemu-system-{self.arch}",
                    *machine,
                    *(("-accel", "kvm", "-cpu", "host") if same else ("-accel", "tcg")),
                    "-m",
                    "1024",
                    "-smp",
                    "2",
                ),
                *("-display", "none", "-serial", f"file:{self.serial}", "-net", "none", "-no-reboot"),
                *("-drive", f"if=pflash,format=raw,unit=0,readonly=on,file={code}"),
                *("-drive", f"if=pflash,format=raw,unit=1,file={variables}"),
                *("-drive", f"file={self.image / 'root.img'},if=none,id=root,format=raw,readonly=on"),
                *("-device", "virtio-blk-pci,drive=root"),
                *("-drive", f"file={self.image / 'boot.img'},if=none,id=esp,format=raw,readonly=on"),
                *("-device", "virtio-blk-pci,drive=esp,bootindex=1"),
                *("-chardev", f"socket,id=t,path={link}", "-tpmdev", "emulator,id=tpm0,chardev=t"),
                *("-device", f"{device},tpmdev=tpm0", "-device", "virtio-serial-pci"),
                *("-chardev", f"socket,path={self.agent},server=on,wait=off,id=qga0"),
                *("-device", "virtserialport,chardev=qga0,name=org.qemu.guest_agent.0"),
            ]
        )
        return self

    def __exit__(self, *_):
        self.qemu.kill()
        self.qemu.wait()
        self.emulator.kill()
        self.emulator.wait()

    def log(self):
        return self.serial.read_text(errors="replace") if self.serial.exists() else ""

    def wait_log(self, *texts, timeout):
        """Return the first of ``texts`` to appear on the console, or None."""
        limit = time.monotonic() + timeout
        while time.monotonic() < limit:
            log = self.log()
            for text in texts:
                if text in log:
                    return text
            if self.qemu.poll() is not None:
                return next((text for text in texts if text in self.log()), None)
            time.sleep(0.5)
        return None

    def run(self, *argv, timeout=240):
        import base64

        client = GuestAgentClient(self.agent, timeout=10)
        limit = time.monotonic() + timeout
        pid = problem = None
        while time.monotonic() < limit:
            try:
                pid = pid or Timelines._spawn(client, AS_SERVICE + list(argv))
                state = client.exchange("guest-exec-status", {"pid": pid})
                if state["exited"]:
                    output = base64.b64decode(state.get("out-data", "")).decode()
                    if state.get("exitcode"):
                        raise SystemExit(f"FAIL: {argv[0]} failed in the guest: {output}{state.get('err-data')}")
                    return output
            except GuestAgentError as error:
                pid, problem = None, error
            time.sleep(1)
        raise SystemExit(f"FAIL: the guest agent did not answer: {problem}\n{self.log()[-3000:]}")

    def quote(self, nonce):
        source = (ROOT / "src/aether/attestation.py").read_text()
        ask = f"\nprint(json.dumps(quote(bytes.fromhex('{nonce.hex()}'))))"
        return json.loads(self.run("python3", "-c", source + ask))


def require(condition, text, machine):
    if not condition:
        raise SystemExit(f"FAIL: {text}\n{machine.log()[-3000:]}")
    ok(text)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--arch", choices=FIRMWARE, required=True)
    parser.add_argument("--kernel", type=Path, required=True)
    parser.add_argument("--rootfs", type=Path, required=True)
    parser.add_argument("--stub", type=Path)
    parser.add_argument("--timeout", type=int, default=240)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="tb-", dir="/tmp") as name:
        work = Path(name)
        keys, tpm = work / "keys", work / "tpm"

        def image(label, **options):
            builder.build(
                args.arch, args.kernel, args.rootfs, work / label, options.pop("keys", keys), args.stub, **options
            )
            return work / label

        good = image("good")
        with Machine(work, args.arch, good, tpm) as machine:
            require(
                machine.wait_log("login:", timeout=args.timeout), "the signed image boots to a login prompt", machine
            )
            state = machine.run(
                "sh", "-c", "od -An -tu1 /sys/firmware/efi/efivars/SecureBoot-*; findmnt -no SOURCE,OPTIONS /"
            )
            require(state.split("\n")[0].split()[-1] == "1", "the firmware enforced Secure Boot", machine)
            require(
                "/dev/dm-0" in state and "ro" in state.split()[-1].split(","),
                "the root is verified and read-only",
                machine,
            )
            nonce = secrets.token_bytes(32)
            evidence = machine.quote(nonce)
            policy = attestation.enrol(evidence, nonce)
            require(any(set(evidence["pcrs"][n]) != {"0"} for n in ("7", "11")), "the TPM measured the boot", machine)
            aether = ("env", "PYTHONPATH=/usr/lib/aether", "python3", "-m", "aether.cli")
            seen = json.loads(machine.run(*aether, "watch", "--seconds", "2"))["processes"]
            require(bool(seen) and seen[0]["system_calls"] > 0, "eBPF counts system calls inside AetherOS", machine)
            delays = json.loads(machine.run(*aether, "latency", "--seconds", "5"))
            thread = delays["microseconds"].get("thread", {})
            require(
                thread.get("samples", 0) > 100,
                f"the kernel measured its own wake-up delays: {json.dumps(delays)}",
                machine,
            )
        with Machine(work, args.arch, good, tpm) as machine:
            nonce = secrets.token_bytes(32)
            attestation.verify(machine.quote(nonce), nonce, policy)
            ok("after a restart, the same image proves itself to a remote verifier")

        other = image("other", extra="aether.changed=1")
        with Machine(work, args.arch, other, tpm) as machine:
            nonce = secrets.token_bytes(32)
            try:
                attestation.verify(machine.quote(nonce), nonce, policy)
            except attestation.AttestationError as error:
                ok(f"a different image signed with the same key is noticed: {error}")
            else:
                raise SystemExit("FAIL: a different image passed attestation")

        stranger = image("stranger", keys=work / "other-keys")
        shutil.copyfile(good / "uefi-vars.fd", stranger / "uefi-vars.fd")
        with Machine(work, args.arch, stranger, tpm) as machine:
            refused = machine.wait_log("Access Denied", "Security Violation", "Linux version", timeout=args.timeout)
            require(
                refused in ("Access Denied", "Security Violation"),
                f"an image signed by someone else is refused: {refused}",
                machine,
            )

        damaged = work / "good" / "root.img"
        superblock = 1024 + 0x78  # the ext4 volume label: harmless to ext4, so only dm-verity can object
        with damaged.open("r+b") as handle:
            handle.seek(superblock)
            handle.write(b"tampered")
        with Machine(work, args.arch, good, tpm) as machine:
            seen = machine.wait_log("dm-verity device corrupted", "login:", timeout=args.timeout)
            require(seen == "dm-verity device corrupted", "one changed disk block stops the boot", machine)
    print("PASS: trusted boot, from firmware to a verified filesystem to remote attestation")


if __name__ == "__main__":
    main()
