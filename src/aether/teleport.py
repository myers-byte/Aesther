"""Send a checkpoint of a running machine to another paired computer.

Files are cut into 4 MiB pieces named by their SHA-256. The receiver answers with the pieces it
does not already have, in this or any earlier checkpoint, so sending a machine a second time
sends only what changed.

A checkpoint also says how to start its machine. The receiver never runs that text: it builds
its own command from it, and refuses anything that is not on a short list of known parts.
"""

import hashlib
import json
import os
import re
import shutil
import time
import zlib
from pathlib import Path

from .guest_arch import PROFILES
from .timelines import TimelineError, _digest, _manifest_digest, _qemu_img, _write_json
from .untrusted import read_json

PIECE = 4 << 20
EMPTY = hashlib.sha256(bytes(PIECE)).hexdigest()
FILES = ("ram.img", "device.state", "disk.qcow2", "kernel")
MAX_PIECES = 3000  # just under 12 GiB
SCHEMA = "aether.teleport.v1"

DEVICES = (
    "VGA|virtio-net-pci|virtio-serial-pci|virtserialport|virtio-rng-pci|virtio-balloon-pci|vmgenid|virtio-vga|"
    "virtio-gpu-pci|qemu-xhci|usb-tablet|usb-kbd|i6300esb|pvpanic-pci"
)
SETTINGS = "id|netdev|chardev|name|rng|guid|free-page-reporting|deflate-on-oom|mac"
FLAGS = {"-no-user-config", "-nodefaults", "-no-reboot"}
OPTIONS = {
    "-name": r"aether-[a-z0-9-]+",
    # Only properties AETHER sets. Others can write files (dumpdtb) or load them (firmware, kernel).
    "-machine": r"(q35|virt)(,(smm|gic-version|virtualization|vmport|memory-backend)=[a-z0-9-]+)*",
    "-cpu": r"[A-Za-z0-9][A-Za-z0-9_-]*(,[+-]?[a-z0-9_.-]+(=(on|off))?)*",
    "-accel": r"(tcg|kvm)(,(thread|tb-size)=[a-z0-9]+)*",
    "-m": r"\d{2,7}",
    "-smp": r"\d{1,3}(,maxcpus=\d{1,3})?",
    "-append": r"[ -~]{0,2000}",
    "-display": "none",
    "-monitor": "none",
    "-action": r"(panic=pause|watchdog=reset)",
    "-global": r"virtio-blk-pci\.iothread=disk-io|ICH9-LPC\.noreboot=on",
    "-object": r"(iothread,id=disk-io|rng-random,id=rng0,filename=/dev/urandom)",
    "-device": rf"({DEVICES})(,romfile=|,({SETTINGS})=[A-Za-z0-9_.:-]+)*",
}


def safe_command(argv, source_disk, qemu, kernel=None):
    """Rebuild a received command from known parts. Raises ``TimelineError`` for anything else."""
    if not isinstance(argv, list) or not 4 <= len(argv) <= 200 or not all(isinstance(item, str) for item in argv):
        raise TimelineError("the received machine has no valid description")
    result, seen, items = [qemu], set(), iter(argv[1:])
    for option in items:
        if option in ("-S", *FLAGS):
            result += [option] if option in FLAGS else []
            continue
        value = next(items, None)
        if value is None:
            raise TimelineError(f"the received machine has an incomplete option: {option[:40]}")
        if option in ("-qmp", "-incoming") or (option == "-object" and value.startswith("memory-backend-file,")):
            continue  # made again here for this computer
        if option in ("-drive", "-netdev", "-chardev", "-serial", "-kernel") and option in seen:
            raise TimelineError(f"the received machine repeats {option}")
        seen.add(option)
        if option == "-drive":
            settings = value.removeprefix(f"file={source_disk}")
            if settings == value or settings not in (
                ",if=virtio,format=qcow2",
                ",if=virtio,format=qcow2,discard=unmap,detect-zeroes=unmap",
            ):
                raise TimelineError("the received machine has a disk this computer will not attach")
            value = "file=/received,if=virtio,format=qcow2" + settings.removeprefix(",if=virtio,format=qcow2")
        elif option == "-netdev":
            if not value.startswith("user,id=net0"):
                raise TimelineError("the received machine has a network this computer will not attach")
            value = "user,id=net0" + (",restrict=on" if ",restrict=on" in value else "")
        elif option == "-chardev":
            if not re.fullmatch(r"socket,path=[^,]+,server=on,wait=off,id=qga0", value):
                raise TimelineError("the received machine has a channel this computer will not attach")
            value = "socket,path=/received,server=on,wait=off,id=qga0"
        elif option == "-serial":
            value = "file:/received"
        elif option == "-kernel":
            if kernel is None:
                raise TimelineError("the received machine needs a kernel that was not sent")
            value = str(kernel)
        elif not re.fullmatch(OPTIONS.get(option, r"(?!)"), value):
            raise TimelineError(f"the received machine asks for something not allowed: {option[:40]} {value[:80]}")
        result += [option, value]
    if not {"-drive", "-machine", "-m"} <= seen:
        raise TimelineError("the received machine is incomplete")
    return result


def pieces(path):
    """The names of a file's pieces. Empty ones are never sent."""
    names = []
    with Path(path).open("rb") as file:
        while block := file.read(PIECE):
            names.append(hashlib.sha256(block).hexdigest())
    return names


def _processor():
    """KVM guests see the real processor, so they can only move between identical ones."""
    text = Path("/proc/cpuinfo").read_text() if Path("/proc/cpuinfo").exists() else ""
    wanted = (
        "model name",
        "vendor_id",
        "cpu family",
        "model\t",
        "stepping",
        "cpu implementer",
        "cpu part",
        "cpu variant",
    )
    return sorted({" ".join(line.split()) for line in text.splitlines() if line.lower().startswith(wanted)})


class Teleport:
    def __init__(self, timelines):
        self.timelines = timelines
        self.incoming = timelines.root / ".incoming"

    # --- sending -----------------------------------------------------------

    def pack(self, name, work):
        """Describe a checkpoint for another computer. Its disk is made to stand alone first."""
        manifest = self.timelines._load(name)
        base = self.timelines.root / name
        disk = work / "disk.qcow2"
        _qemu_img("convert", "-U", "-O", "qcow2", base / "disk.qcow2", disk, timeout=3600)
        files = {"ram.img": base / "ram.img", "device.state": base / "device.state", "disk.qcow2": disk}
        command = manifest["command"]
        if "-kernel" in command:
            files["kernel"] = Path(command[command.index("-kernel") + 1])
        version = self.timelines.qemu_version(command[0])
        described = {
            key: {"size": path.stat().st_size, "sha256": _digest(path), "pieces": pieces(path)}
            for key, path in files.items()
        }
        offer = {
            "schema": SCHEMA,
            "manifest": {key: value for key, value in manifest.items() if key not in ("files", "digest")},
            "qemu": version,
            "arch": Path(command[0]).name.removeprefix("qemu-system-"),
            "processor": _processor() if manifest["accelerator"] == "kvm" else [],
            "files": described,
        }
        return offer, files

    def send(self, federation, machine, name, poll=lambda: None, progress=lambda _: None):
        work = self.timelines.root / f".sending-{name}"
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir(mode=0o700)
        begun = time.monotonic()
        try:
            offer, files = self.pack(name, work)
            answer = federation.call(machine, "POST", "/node/teleport", offer, timeout=120)
            total = sum(len(item["pieces"]) for item in offer["files"].values())
            sent = wire = 0
            for key, wanted in answer["need"].items():
                with files[key].open("rb") as file:
                    for index in wanted:
                        poll()
                        file.seek(index * PIECE)
                        packed = zlib.compress(file.read(PIECE), 1)
                        federation.call(
                            machine, "PUT", f"/node/teleport/{answer['id']}/{key}/{index}", timeout=120, raw=packed
                        )
                        sent, wire = sent + 1, wire + len(packed)
                        progress({"pieces_sent": sent, "machine": machine})
            landed = federation.call(machine, "POST", "/node/teleport/finish", {"id": answer["id"]}, timeout=600)
        finally:
            shutil.rmtree(work, ignore_errors=True)
        return {
            "machine": machine,
            "checkpoint": landed["name"],
            "pieces": total,
            "pieces_sent": sent,
            "bytes_sent": wire,
            "seconds": round(time.monotonic() - begun, 1),
        }

    # --- receiving -----------------------------------------------------------

    def _known(self):
        """Where every piece already on this computer can be found."""
        found = {}
        for path in self.timelines.root.glob("*/pieces.json"):
            for key, names in json.loads(path.read_text()).items():
                for index, digest in enumerate(names):
                    found.setdefault(digest, (path.parent / key, index))
        return found

    @staticmethod
    def _copy_piece(source, index, target, at):
        with source.open("rb") as file:
            file.seek(index * PIECE)
            block = file.read(PIECE)
        return Teleport._place(block, target, at)

    @staticmethod
    def _place(block, target, at):
        with target.open("r+b") as file:
            file.seek(at * PIECE)
            file.write(block)
        return hashlib.sha256(block).hexdigest()

    def begin(self, peer, offer):
        manifest, files = self._check_offer(offer)
        name = f"{peer}-{manifest['name']}"[:48].rstrip("-")
        final = self.timelines._checkpoint_dir(name)
        if final.exists():
            raise TimelineError(f"this computer already has a checkpoint called {name}")
        work = self.incoming / peer
        shutil.rmtree(work, ignore_errors=True)  # one at a time from each machine
        work.mkdir(mode=0o700, parents=True)
        size = sum(item["size"] for item in files.values())
        if shutil.disk_usage(work).free < size + (1 << 30):
            shutil.rmtree(work)
            raise TimelineError("this computer does not have enough free disk space")
        known, need = self._known(), {}
        for key, item in files.items():
            with (work / key).open("wb") as file:
                file.truncate(item["size"])  # empty pieces are already right
            need[key] = []
            for index, digest in enumerate(item["pieces"]):
                if digest == EMPTY:
                    continue
                if digest in known and self._copy_piece(*known[digest], work / key, index) == digest:
                    continue
                need[key].append(index)
        token = os.urandom(16).hex()
        _write_json(work / "offer.json", {**offer, "id": token, "as": name})
        return {"id": token, "need": need}

    def _check_offer(self, offer):
        if not isinstance(offer, dict) or offer.get("schema") != SCHEMA:
            raise TimelineError("this is not a machine sent by AETHER")
        manifest, files, arch = offer.get("manifest"), offer.get("files"), offer.get("arch")
        if not isinstance(manifest, dict) or not isinstance(files, dict) or arch not in PROFILES:
            raise TimelineError("the received machine is incomplete")
        profile = PROFILES[arch]
        if not profile.qemu():
            raise TimelineError(f"{profile.binary} is not installed on this computer")
        if offer.get("qemu") != self.timelines.qemu_version(profile.qemu()):
            raise TimelineError("both computers need the same QEMU version to move a running machine")
        if manifest.get("accelerator") == "kvm" and (
            not profile.kvm_accessible() or offer["processor"] != _processor()
        ):
            raise TimelineError("a KVM machine can move only to a computer with the same processor and KVM")
        if manifest.get("accelerator") not in ("kvm", "tcg") or manifest.get("boot_mode") not in (
            "disk",
            "aetheros-image",
        ):
            raise TimelineError("the received machine was started in a way this computer does not know")
        for key, low, high in (("memory_mib", 128, 1 << 20), ("cpus", 1, 256), ("pause_ms", 0, 1 << 40)):
            if type(manifest.get(key)) is not int or not low <= manifest[key] <= high:
                raise TimelineError(f"the received machine has an invalid {key}")
        if type(manifest.get("created_at")) not in (int, float) or type(manifest.get("agent")) is not bool:
            raise TimelineError("the received machine is incomplete")
        self.timelines._checkpoint_dir(manifest.get("name"))
        if not {"ram.img", "device.state", "disk.qcow2"} <= set(files) <= set(FILES):
            raise TimelineError("the received machine has unexpected files")
        count = 0
        for item in files.values():
            names = item.get("pieces") if isinstance(item, dict) else None
            if (
                not isinstance(names, list)
                or type(item.get("size")) is not int
                or len(names) != -(-item["size"] // PIECE)
                or not all(isinstance(name, str) and re.fullmatch(r"[0-9a-f]{64}", name) for name in names)
            ):
                raise TimelineError("the received machine has an invalid file list")
            count += len(names)
        if count > MAX_PIECES or files["ram.img"]["size"] != manifest["memory_mib"] << 20:
            raise TimelineError("the received machine is too large or its memory is the wrong size")
        safe_command(manifest.get("command"), manifest.get("source_disk"), profile.qemu(), "kernel" in files and "/k")
        return manifest, files

    def _open(self, peer, token):
        work = self.incoming / peer
        try:
            offer = read_json((work / "offer.json").read_text())
        except (OSError, ValueError):
            raise TimelineError("no transfer is in progress") from None
        if offer["id"] != token:
            raise TimelineError("that transfer has been replaced by another")
        return work, offer

    def receive(self, peer, token, key, index, packed):
        work, offer = self._open(peer, token)
        item = offer["files"].get(key)
        if item is None or not 0 <= index < len(item["pieces"]):
            raise TimelineError("that piece was not offered")
        unpacker = zlib.decompressobj()
        try:
            block = unpacker.decompress(packed, PIECE + 1)
        except zlib.error:
            raise TimelineError("a piece arrived damaged") from None
        if hashlib.sha256(block).hexdigest() != item["pieces"][index]:
            raise TimelineError("a piece arrived damaged")
        self._place(block, work / key, index)
        return {"received": index}

    def finish(self, peer, token):
        """Check everything once more, then let the checkpoint appear."""
        work, offer = self._open(peer, token)
        for key, item in offer["files"].items():
            if _digest(work / key) != item["sha256"]:
                raise TimelineError(f"{key} is not what was sent")
        # A disk image can name other files on this computer. One from outside may not.
        info = json.loads(_qemu_img("info", "--output=json", "-f", "qcow2", work / "disk.qcow2").stdout)
        details = info.get("format-specific", {}).get("data", {})
        if info.get("backing-filename") or details.get("data-file") or info.get("encrypted"):
            raise TimelineError("the received disk refers to other files")
        name = offer["as"]
        final = self.timelines._checkpoint_dir(name)
        manifest = {key: offer["manifest"][key] for key in (
            "created_at", "pause_ms", "boot_mode", "accelerator", "memory_mib", "cpus", "agent")}  # fmt: skip
        kernel = final / "kernel" if "kernel" in offer["files"] else None
        qemu = PROFILES[offer["arch"]].qemu()
        manifest.update(
            schema="aether.checkpoint.v1",
            name=name,
            source=f"{peer}:{offer['manifest']['source']}"[:80],
            parent=None,
            parent_digest=None,
            source_disk="/received",
            command=safe_command(offer["manifest"]["command"], offer["manifest"]["source_disk"], qemu, kernel),
        )
        manifest["files"] = {key: item["sha256"] for key, item in offer["files"].items()}
        manifest["digest"] = _manifest_digest(manifest)
        _write_json(work / "pieces.json", {key: item["pieces"] for key, item in offer["files"].items()})
        _write_json(work / "manifest.json", manifest)
        (work / "offer.json").unlink()
        os.replace(work, final)
        return {"name": name}
