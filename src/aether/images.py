"""Operating systems: find, verify, import and start any of them.

An image is stored once, under the SHA-256 of its contents, and never changed. Guests made from it hold only
their differences. Publisher downloads are checked against the publisher's checksum; imported disks are untrusted
and are inspected and converted before a guest may use them.
"""

import base64
import hashlib
import json
import os
import re
import resource
import shlex
import shutil
import subprocess
import tarfile
import tempfile
import threading
import time
from pathlib import Path
from typing import NamedTuple
from urllib.parse import urljoin
from urllib.request import urlopen

from .vm import VMError

DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
MAX_DISK = 512 << 30
MAX_LIST = 4 << 20


class ImageError(VMError):
    pass


class OS(NamedTuple):
    title: str
    how: str  # cloud: ready to use; installer: boots a disc; bring: you supply the disc; refused
    folder: str = ""
    pattern: str = ""
    sums: str = ""  # a file listing checksums, or a suffix added to the image's own name
    arches: tuple = ("x86_64",)
    hardware: str = "virtio"
    features: dict = {}  # noqa: RUF012 - never changed
    note: str = ""


BOTH = ("x86_64", "aarch64")
WINDOWS = "Add the virtio-win disc afterwards for fast disk and network. You need a licence from Microsoft."
CATALOGUE = {
    "debian": OS(
        "Debian 13",
        "cloud",
        "https://cloud.debian.org/images/cloud/trixie/latest/",
        r"debian-13-genericcloud-{deb}\.qcow2",
        "SHA512SUMS",
        BOTH,
    ),
    "ubuntu": OS(
        "Ubuntu 26.04 LTS",
        "cloud",
        "https://cloud-images.ubuntu.com/releases/26.04/release/",
        r"ubuntu-26\.04-server-cloudimg-{deb}\.img",
        "SHA256SUMS",
        BOTH,
    ),
    "ubuntu-24": OS(
        "Ubuntu 24.04 LTS",
        "cloud",
        "https://cloud-images.ubuntu.com/releases/24.04/release/",
        r"ubuntu-24\.04-server-cloudimg-{deb}\.img",
        "SHA256SUMS",
        BOTH,
    ),
    "fedora": OS(
        "Fedora 45",
        "cloud",
        "https://download.fedoraproject.org/pub/fedora/linux/releases/45/Cloud/{arch}/images/",
        r"Fedora-Cloud-Base-Generic-45-[\d.]+\.{arch}\.qcow2",
        r"Fedora-Cloud-45-[\d.]+-{arch}-CHECKSUM",
        BOTH,
    ),
    "arch": OS(
        "Arch Linux",
        "cloud",
        "https://geo.mirror.pkgbuild.com/images/latest/",
        r"Arch-Linux-x86_64-cloudimg\.qcow2",
        ".SHA256",
    ),
    "alpine": OS(
        "Alpine Linux",
        "cloud",
        "https://dl-cdn.alpinelinux.org/alpine/latest-stable/releases/cloud/",
        r"alpine-[\d.]+-{arch}(?:-bios)?-cloudinit-metal-r\d+\.qcow2",
        ".sha512",
    ),
    "opensuse": OS(
        "openSUSE Leap 16",
        "cloud",
        "https://download.opensuse.org/distribution/leap/16.0/appliances/",
        r"Leap-16\.0-Minimal-VM\.{arch}-Cloud-Build[\d.]+\.qcow2",
        ".sha256",
        BOTH,
    ),
    "rocky": OS(
        "Rocky Linux 9",
        "cloud",
        "https://dl.rockylinux.org/pub/rocky/9/images/{arch}/",
        r"Rocky-9-GenericCloud\.latest\.{arch}\.qcow2",
        "CHECKSUM",
        BOTH,
    ),
    "alma": OS(
        "AlmaLinux 9",
        "cloud",
        "https://repo.almalinux.org/almalinux/9/cloud/{arch}/images/",
        r"AlmaLinux-9-GenericCloud-latest\.{arch}\.qcow2",
        "CHECKSUM",
        BOTH,
    ),
    "centos-stream": OS(
        "CentOS Stream 10",
        "cloud",
        "https://cloud.centos.org/centos/10-stream/{arch}/images/",
        r"CentOS-Stream-GenericCloud-10-latest\.{arch}\.qcow2",
        ".SHA256SUM",
        BOTH,
    ),
    "freebsd": OS(
        "FreeBSD 15.2",
        "cloud",
        "https://download.freebsd.org/releases/VM-IMAGES/15.2-RELEASE/amd64/Latest/",
        r"FreeBSD-15\.2-RELEASE-amd64-BASIC-CLOUDINIT-ufs\.qcow2\.xz",
        "CHECKSUM.SHA256",
    ),
    "openbsd": OS(
        "OpenBSD 7.9",
        "installer",
        "https://cdn.openbsd.org/pub/OpenBSD/7.9/amd64/",
        r"install79\.iso",
        "SHA256",
    ),
    "nixos": OS(
        "NixOS",
        "installer",
        "https://channels.nixos.org/nixos-unstable/",
        r"latest-nixos-minimal-x86_64-linux\.iso",
        ".sha256",
    ),
    "alpine-installer": OS(
        "Alpine Linux, installer",
        "installer",
        "https://dl-cdn.alpinelinux.org/alpine/latest-stable/releases/{arch}/",
        r"alpine-virt-[\d.]+-{arch}\.iso",
        ".sha256",
        BOTH,
    ),
    "windows-11": OS(
        "Windows 11",
        "bring",
        hardware="compatible",
        features={"tpm": True, "secure_boot": True, "gpu": "virtio"},
        note=WINDOWS,
    ),
    "windows-10": OS("Windows 10", "bring", hardware="compatible", features={"gpu": "virtio"}, note=WINDOWS),
    "windows-server": OS(
        "Windows Server",
        "bring",
        hardware="compatible",
        features={"tpm": True, "secure_boot": True, "gpu": "virtio"},
        note=WINDOWS,
    ),
    "rhel": OS("Red Hat Enterprise Linux", "bring", note="Download it with your Red Hat account."),
    "chromeos-flex": OS("ChromeOS Flex", "bring", hardware="compatible", note="Google does not support it in a VM."),
    "android": OS(
        "Android for PCs", "bring", hardware="compatible", features={"gpu": "virtio"}, note="Use an Android-x86 build."
    ),
    "other": OS("Any other PC system", "bring", hardware="compatible", features={"gpu": "virtio"}),
    "retro": OS(
        "Older and hobby systems", "bring", hardware="retro", features={"gpu": "virtio"}, note="For example TempleOS."
    ),
    "macos": OS(
        "macOS",
        "refused",
        note="Apple's licence allows macOS guests only on Apple computers, which AETHER does not support.",
    ),
}


def catalogue():
    return {
        name: {key: getattr(item, key) for key in ("title", "how", "arches", "hardware", "note")}
        for name, item in CATALOGUE.items()
    }


# --- downloads --------------------------------------------------------------------


def _get(url):
    with urlopen(url, timeout=60) as answer:
        return answer.read(MAX_LIST).decode(errors="replace")


def find_checksum(text, name):
    """The checksum for ``name`` in any of the usual layouts."""
    for line in text.splitlines():
        for found, digest in (
            *re.findall(r"^SHA\d+ \(([^)]+)\) = ([0-9a-f]+)$", line.strip()),
            *((b, a) for a, b in re.findall(r"^([0-9a-f]{64}|[0-9a-f]{128})\s+[*./]*(\S+)$", line.strip())),
        ):
            if found.rsplit("/", 1)[-1] == name:
                return digest
    alone = text.split()
    return alone[0] if len(alone) == 1 and re.fullmatch(r"[0-9a-f]{64}|[0-9a-f]{128}", alone[0]) else None


def resolve(name, arch, get=_get):
    """Return the download address, file name and published checksum of an operating system."""
    item = CATALOGUE.get(name)
    if item is None:
        raise ImageError(f"unknown system; choose from {', '.join(CATALOGUE)}")
    if item.how in ("bring", "refused"):
        raise ImageError(f"{item.title} cannot be downloaded for you. {item.note}".strip())
    if arch not in item.arches:
        raise ImageError(f"{item.title} is not offered here for {arch}")
    words = {"arch": arch, "deb": {"x86_64": "amd64", "aarch64": "arm64"}[arch]}

    def fill(text):
        return re.sub(r"\{(arch|deb)\}", lambda match: words[match[1]], text)

    folder = fill(item.folder)
    listing = get(folder) if "\\d" in item.pattern + item.sums else None

    def named(pattern):
        pattern = fill(pattern)
        if "\\d" not in pattern:
            return pattern.replace("\\", "")
        found = set(re.findall(rf"(?<![\w.-]){pattern}(?![\w.-])", listing))
        if not found:
            raise ImageError(f"{item.title}: the publisher's page has changed; no image was found")
        return max(found, key=lambda text: [int(part) for part in re.findall(r"\d+", text)])

    file = named(item.pattern)
    sums = file + item.sums if item.sums.startswith(".") else named(item.sums)
    checksum = find_checksum(get(urljoin(folder, sums)), file)
    # Some publishers list the dated name that a "latest" link points to.
    if checksum is None and "latest" in file:
        listed = {line.split()[0] for line in get(urljoin(folder, sums)).splitlines() if line.strip()}
        checksum = listed.pop() if len(listed) == 1 else None
    if checksum is None:
        raise ImageError(f"{item.title}: no published checksum was found, so it is not used")
    return urljoin(folder, file), file, checksum


# --- inspection -------------------------------------------------------------------


def _limits():
    # What it writes to, not what it reserves: Android's allocator reserves far more than it ever uses.
    resource.setrlimit(resource.RLIMIT_DATA, (2 << 30, 2 << 30))
    resource.setrlimit(resource.RLIMIT_CPU, (60, 60))


def kind_of(path):
    """Tell a file's format from its contents, never its name."""
    with path.open("rb") as stream:
        head = stream.read(1 << 16)
        for marks, at in ((b"CD001", 0x8001), (b"NSR0", 0x9801)):
            stream.seek(at)
            if stream.read(len(marks)) == marks:
                return "iso"
        size = stream.seek(0, 2)
        stream.seek(max(0, size - 512))
        tail = stream.read(8)
    if head.startswith(b"QFI\xfb"):
        return "qcow2"
    if head.startswith(b"KDMV"):
        return "vmdk"
    if head.startswith(b"vhdxfile"):
        return "vhdx"
    if b"conectix" in (head[:8], tail):
        return "vpc"
    if head[0x40:0x44] == b"\x7f\x10\xda\xbe":
        return "vdi"
    if head.startswith(b"\xfd7zXZ"):
        return "xz"
    if head[257:262] == b"ustar":
        return "ova"
    if head.startswith(b"# Disk DescriptorFile"):
        raise ImageError("this VMDK only points at other files; export it as a single file")
    return "raw" if head[510:512] == b"\x55\xaa" else None


def inspect(path, kind):
    """Refuse a disk that would make QEMU open anything but itself. Runs with little memory and time."""
    done = subprocess.run(
        ["qemu-img", "info", "--output=json", "-f", kind, str(path)],
        capture_output=True,
        text=True,
        timeout=120,
        preexec_fn=_limits,
    )
    if done.returncode:
        why = done.stderr.strip()[-200:] or f"qemu-img ended with {done.returncode}"
        raise ImageError(f"this disk cannot be read: {why}")
    info = json.loads(done.stdout)
    details = info.get("format-specific", {}).get("data", {})
    if info.get("backing-filename") or info.get("full-backing-filename") or details.get("data-file"):
        raise ImageError("this disk depends on another file")
    if len(details.get("extents", [])) > 1 or any(item["filename"] != str(path) for item in details.get("extents", [])):
        raise ImageError("this disk depends on another file")
    if info.get("encrypted"):
        raise ImageError("this disk is encrypted")
    if not 0 < info["virtual-size"] <= MAX_DISK:
        raise ImageError("this disk is larger than 512 GiB")
    return info


class Images:
    def __init__(self, folder):
        self.folder = Path(folder)
        self.index = self.folder / "index.json"
        self._lock = threading.Lock()

    def _load(self):
        try:
            return json.loads(self.index.read_text())
        except FileNotFoundError:
            return {}

    def list(self):
        return self._load()

    def path(self, digest):
        """The file behind an image, for example ``sha256:…``."""
        if not isinstance(digest, str) or not DIGEST.fullmatch(digest) or digest not in self._load():
            raise ImageError("there is no such image; download or import it first")
        return self.folder / self._load()[digest]["file"]

    def find(self, name):
        """The newest image with a name, or ``None``."""
        found = [(item["at"], digest) for digest, item in self._load().items() if item["name"] == name]
        return max(found)[1] if found else None

    def verify(self, digest):
        """Read the whole file again. Images are shared by guests, so damage to one matters to many."""
        with self.path(digest).open("rb") as stream:
            if "sha256:" + hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                raise ImageError("this image has been changed since it was added")
        return digest

    def _keep(self, path, name, kind, source):
        with path.open("rb") as stream:
            digest = "sha256:" + hashlib.file_digest(stream, "sha256").hexdigest()
        info = inspect(path, "raw" if kind == "iso" else "qcow2")
        with self._lock:
            index = self._load()
            if digest not in index:
                file = digest[7:] + (".iso" if kind == "iso" else ".qcow2")
                path.chmod(0o444)
                os.replace(path, self.folder / file)
                index[digest] = {"file": file, "bytes": (self.folder / file).stat().st_size}
            # The same contents under another name are not stored twice.
            index[digest] |= {"name": name, "kind": kind, "source": source, "at": time.time()}
            index[digest]["disk_bytes"] = info["virtual-size"]
            partial = self.index.with_suffix(".tmp")
            partial.write_text(json.dumps(index, indent=2) + "\n")
            os.replace(partial, self.index)
        return {"image": digest, **index[digest]}

    def _room(self, wanted):
        free = shutil.disk_usage(self.folder).free
        if wanted + (1 << 30) > free:
            raise ImageError(f"this needs {wanted >> 20} MiB and only {free >> 20} MiB are free")

    def add(self, path, name, source="import", raw=False):
        """Turn a disk or disc file into an image. ``path`` is only read."""
        path = Path(path)
        if path.is_symlink() or not path.is_file():
            raise ImageError("choose an ordinary file")
        if not re.fullmatch(r"[a-z0-9][a-z0-9.-]{0,47}", str(name)):
            raise ImageError("a name is up to 48 lower-case letters, digits, dots and dashes")
        self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=self.folder, prefix=".adding-") as scratch:
            return self._add(path, name, source, raw, Path(scratch), 0)

    def _add(self, path, name, source, raw, scratch, depth):
        kind = "raw" if raw else kind_of(path)
        target = scratch / f"out-{depth}"
        if kind is None:
            raise ImageError("this is not a disk format AETHER knows; say it is raw if you are sure")
        if kind == "iso":
            self._room(path.stat().st_size)
            shutil.copyfile(path, target)
            return self._keep(target, name, kind, source)
        if kind in ("xz", "ova"):
            if depth:
                raise ImageError("archives inside archives are not opened")
            (self._unxz if kind == "xz" else self._unpack)(path, target)
            return self._add(target, name, source, raw, scratch, 1)
        self._room(inspect(path, kind).get("actual-size", 0))
        subprocess.run(
            ["qemu-img", "convert", "-f", kind, "-O", "qcow2", str(path), str(target)],
            check=True,
            capture_output=True,
            timeout=3600,
        )
        return self._keep(target, name, "disk", source)

    def _unxz(self, path, target):
        limit = min(MAX_DISK, shutil.disk_usage(self.folder).free - (1 << 30))
        with target.open("wb") as stream:
            command = ["prlimit", f"--fsize={max(limit, 1 << 20)}", "xz", "--decompress", "--stdout", str(path)]
            if subprocess.run(command, stdout=stream, stderr=subprocess.DEVNULL, timeout=3600).returncode:
                raise ImageError("this archive is damaged or too large")

    def _unpack(self, path, target):
        """Take the one disk out of an OVA, by reading it, so nothing in the archive chooses where it lands."""
        with tarfile.open(path, "r:") as archive:
            disks = [item for item in archive if item.isreg() and item.name.lower().endswith(".vmdk")]
            if len(disks) != 1:
                raise ImageError(f"this OVA has {len(disks)} disks; only one is supported")
            self._room(disks[0].size)
            with archive.extractfile(disks[0]) as source, target.open("wb") as stream:
                shutil.copyfileobj(source, stream, 1 << 20)

    def fetch(self, name, arch, check=lambda: None):
        """Download a published system and add it, unless its contents are already here."""
        url, file, checksum = resolve(name, arch)
        known = next((d for d, item in self._load().items() if item["source"] == f"{url}#{checksum}"), None)
        if known:
            return {"image": known, **self._load()[known], "downloaded": False}
        self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=self.folder, prefix=".adding-") as scratch:
            target, hashed = Path(scratch) / "download", hashlib.new("sha512" if len(checksum) == 128 else "sha256")
            with urlopen(url, timeout=60) as answer, target.open("wb") as stream:
                self._room(int(answer.headers.get("Content-Length") or 0))
                while block := answer.read(1 << 20):
                    check()
                    hashed.update(block)
                    stream.write(block)
            if hashed.hexdigest() != checksum:
                raise ImageError(f"{file} does not match its published checksum")
            return {**self._add(target, name, f"{url}#{checksum}", False, Path(scratch), 0), "downloaded": True}


# --- guests -----------------------------------------------------------------------


# Red Hat systems install the agent with commands switched off. Only this computer can reach the agent, and it
# already controls the guest completely, so switching them on gives nobody new access.
# SELinux keeps the guest agent from starting commands, which AETHER needs for work inside guests and their copies.
# SELinux itself stays on: only this one service, in guests that AETHER sets up, runs as an ordinary service would.
START_AGENT = """\
if [ "$(getenforce 2>/dev/null)" = Enforcing ] || [ "$(getenforce 2>/dev/null)" = Permissive ]; then
  mkdir -p /etc/systemd/system/qemu-guest-agent.service.d
  cat >/etc/systemd/system/qemu-guest-agent.service.d/aether.conf <<'UNIT'
[Service]
SELinuxContext=-system_u:system_r:unconfined_service_t:s0
ExecStart=
ExecStart=/bin/sh -c 'exec "$$(command -v qemu-ga)" --method=virtio-serial --path=/dev/virtio-ports/org.qemu.guest_agent.0'
UNIT
  systemctl daemon-reload
fi
if command -v systemctl >/dev/null; then systemctl enable qemu-guest-agent; systemctl restart qemu-guest-agent
elif command -v rc-update >/dev/null; then rc-update add qemu-guest-agent; rc-service qemu-guest-agent restart
elif command -v sysrc >/dev/null; then sysrc qemu_guest_agent_enable=YES; service qemu-guest-agent restart
fi
true"""

# Whoever may open a guest's console already controls the guest, so the console needs no second password.
OPEN_CONSOLE = """\
for t in ttyS0 ttyAMA0 ttyu0; do
  [ -c /dev/$t ] || continue
  if command -v systemctl >/dev/null; then
    mkdir -p /etc/systemd/system/serial-getty@$t.service.d
    printf '[Service]\\nExecStart=\\nExecStart=-/sbin/agetty --autologin root --noclear --keep-baud 115200 %%I xterm-256color\\n' \\
      >/etc/systemd/system/serial-getty@$t.service.d/aether.conf
    systemctl daemon-reload; systemctl enable serial-getty@$t; systemctl restart --no-block serial-getty@$t
  elif [ -f /etc/inittab ]; then
    mkdir -p /usr/local/sbin; printf '#!/bin/sh\\nexec /bin/login -f root\\n' >/usr/local/sbin/aether-login; chmod 755 /usr/local/sbin/aether-login
    sed -i "/$t/d" /etc/inittab
    echo "$t::respawn:/sbin/getty -n -l /usr/local/sbin/aether-login 115200 $t xterm-256color" >>/etc/inittab; kill -HUP 1
  elif [ -f /etc/ttys ]; then
    printf 'aether:\\\\\\n\\t:al=root:np:sp#115200:\\n' >>/etc/gettytab
    sed -i '' "s|^$t.*|$t \\"/usr/libexec/getty aether\\" xterm on secure|" /etc/ttys; kill -HUP 1
  fi
done
true"""


def user_data(name, ssh_key="", packages=(), run=()):
    """First-boot settings that work on every system with cloud-init. Always adds the guest agent."""
    if ssh_key and not re.fullmatch(
        r"(ssh-ed25519|ssh-rsa|ecdsa-sha2-\S+|sk-\S+) [A-Za-z0-9+/=]+( [\w@.+ -]*)?", ssh_key.strip()
    ):
        raise ImageError("that is not a public SSH key")
    for package in packages:
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9+._-]{0,63}", str(package)):
            raise ImageError(f"not a package name: {package}")
    if not all(isinstance(line, str) and 0 < len(line) <= 2000 for line in run):
        raise ImageError("run must list commands")
    settings = {
        "hostname": name,
        "ssh_pwauth": False,
        "package_update": True,
        "packages": ["qemu-guest-agent", *packages],
        "runcmd": [
            "sh -c " + shlex.quote(line) for line in (START_AGENT, OPEN_CONSOLE, *run)
        ],  # FreeBSD takes only text
    }
    if ssh_key:
        settings["ssh_authorized_keys"] = [ssh_key.strip()]
    return "#cloud-config\n" + json.dumps(settings, indent=1) + "\n"  # JSON is YAML


def write_seed(folder, name, data, stamp):
    folder.mkdir(mode=0o700, exist_ok=True)
    (folder / "user-data").write_text(data)
    unique = base64.b32encode(hashlib.sha256(f"{name}{stamp}".encode()).digest()).decode()[:16].lower()
    (folder / "meta-data").write_text(f"instance-id: {name}-{unique}\nlocal-hostname: {name}\n")
