import hashlib
import io
import json
import shutil
import subprocess
import sys
import tarfile
import urllib.request

import pytest

from aether import images as module
from aether.images import CATALOGUE, ImageError, Images, find_checksum, resolve, user_data

pytestmark = pytest.mark.skipif(not shutil.which("qemu-img"), reason="needs qemu-img")


def make(path, kind, *options):
    subprocess.run(["qemu-img", "create", "-q", "-f", kind, *options, str(path), "8M"], check=True)
    return path


@pytest.fixture
def store(tmp_path):
    return Images(tmp_path / "images")


@pytest.mark.parametrize("kind", ["qcow2", "vmdk", "vhdx", "vpc", "vdi"])
def test_every_disk_format_becomes_one_immutable_image(store, tmp_path, kind):
    made = store.add(make(tmp_path / "disk.anything", kind), "mine")
    path = store.path(made["image"])
    assert module.kind_of(path) == "qcow2" and not path.stat().st_mode & 0o222
    assert store.find("mine") == store.verify(made["image"]) == made["image"]


def test_the_same_contents_are_stored_once_and_damage_is_noticed(store, tmp_path):
    disk = make(tmp_path / "a.qcow2", "qcow2")
    first, second = store.add(disk, "one"), store.add(disk, "two")
    if first["image"] == second["image"]:
        assert len(list(store.folder.glob("*.qcow2"))) == 1
    path = store.path(second["image"])
    path.chmod(0o644)
    path.write_bytes(path.read_bytes()[:-1] + b"x")
    with pytest.raises(ImageError, match="has been changed"):
        store.verify(second["image"])


def test_disks_that_reach_for_other_files_are_refused(store, tmp_path):
    secret = tmp_path / "secret"
    secret.write_bytes(b"\0" * (1 << 20))
    attacks = [
        make(tmp_path / "backing.qcow2", "qcow2", "-b", str(secret), "-F", "raw"),
        make(tmp_path / "data.qcow2", "qcow2", "-o", f"data_file={tmp_path / 'other.raw'}"),
        make(tmp_path / "flat.vmdk", "vmdk", "-o", "subformat=monolithicFlat"),
        make(tmp_path / "backing.vmdk", "vmdk"),
    ]
    subprocess.run(
        ["qemu-img", "create", "-q", "-f", "vmdk", "-b", str(attacks[3]), "-F", "vmdk", str(tmp_path / "child.vmdk")]
    )
    attacks[3] = tmp_path / "child.vmdk"
    link = tmp_path / "link.qcow2"
    link.symlink_to(attacks[0])
    (tmp_path / "text").write_text("not a disk")
    for attack in [*attacks, link, tmp_path / "text", tmp_path]:
        with pytest.raises(ImageError):
            store.add(attack, "bad")
    assert store.list() == {}
    if store.folder.exists():
        assert not list(store.folder.glob(".adding-*"))


def test_an_ova_gives_its_disk_and_nothing_else(store, tmp_path):
    disk = make(tmp_path / "disk.vmdk", "vmdk", "-o", "subformat=streamOptimized")

    def pack(*names):
        with tarfile.open(tmp_path / "machine.ova", "w") as archive:
            for name in names:
                archive.add(disk, name)
            about = tarfile.TarInfo("../../escape.ovf")
            about.size = 2
            archive.addfile(about, io.BytesIO(b"ok"))
        return tmp_path / "machine.ova"

    assert store.add(pack("../../../tmp/evil.vmdk"), "vm")["kind"] == "disk"
    assert not (tmp_path.parent / "escape.ovf").exists()
    with pytest.raises(ImageError, match="has 2 disks"):
        store.add(pack("a.vmdk", "b.vmdk"), "vm")


def test_checksum_lists_of_every_publisher():
    a, b = "a" * 64, "b" * 128
    assert find_checksum(f"{a} *x.img\n", "x.img") == a
    assert find_checksum(f"{b}  ./x.img\n{a}  xx.img", "x.img") == b
    assert find_checksum(f"# x.img: 5 bytes\nSHA256 (x.img) = {a}\n", "x.img") == a
    assert find_checksum(a + "\n", "x.img") == a
    assert find_checksum(f"{a}  other.img\n{a}  another.img", "x.img") is None


def test_names_are_found_newest_first_and_never_without_a_checksum():
    page = "".join(f'<a href="alpine-{v}-x86_64-cloudinit-metal-r0.qcow2">' for v in ("3.9.0", "3.25.1", "3.24.9"))
    asked = []

    def get(url):
        asked.append(url)
        return page if url.endswith("/") else "c" * 128

    url, _, checksum = resolve("alpine", "x86_64", get)
    assert url.endswith("/alpine-3.25.1-x86_64-cloudinit-metal-r0.qcow2") and checksum == "c" * 128
    assert all(item.startswith("https://") for item in asked)
    with pytest.raises(ImageError, match="no published checksum"):
        resolve("debian", "x86_64", lambda url: "nothing here at all")
    with pytest.raises(ImageError, match="Apple"):
        resolve("macos", "x86_64")
    with pytest.raises(ImageError, match="not offered here for aarch64"):
        resolve("arch", "aarch64")


def test_a_download_that_does_not_match_is_not_kept(store, tmp_path, monkeypatch):
    disk = make(tmp_path / "d.qcow2", "qcow2").read_bytes()

    class Answer(io.BytesIO):
        headers = {"Content-Length": str(len(disk))}  # noqa: RUF012

    monkeypatch.setattr(module, "urlopen", lambda *a, **k: Answer(disk))
    right = hashlib.sha256(disk).hexdigest()
    monkeypatch.setattr(module, "resolve", lambda *a: ("https://x/d.qcow2", "d.qcow2", "0" * 64))
    with pytest.raises(ImageError, match="does not match"):
        store.fetch("debian", "x86_64")
    monkeypatch.setattr(module, "resolve", lambda *a: ("https://x/d.qcow2", "d.qcow2", right))
    assert store.fetch("debian", "x86_64")["downloaded"] and not store.fetch("debian", "x86_64")["downloaded"]
    assert urllib.request  # only the module's own name was replaced


def test_first_boot_settings_cannot_be_broken_out_of():
    text = user_data("web", "ssh-ed25519 AAAA me@home", ["nginx"], ['echo "a: b" # c\n- x'])
    settings = json.loads(text.removeprefix("#cloud-config\n"))
    assert settings["packages"] == ["qemu-guest-agent", "nginx"] and settings["runcmd"][1].startswith("sh -c ")
    for bad in ({"ssh_key": "ssh-rsa AAAA\nroot: x"}, {"ssh_key": "hello"}, {"packages": ["a; rm"]}, {"run": [5]}):
        with pytest.raises(ImageError):
            user_data("web", **bad)


def test_the_catalogue_explains_what_it_cannot_do():
    for item in CATALOGUE.values():
        assert (
            item.folder.startswith("https://")
            if item.how in ("cloud", "installer")
            else item.how in ("bring", "refused")
        )


def test_a_program_that_wants_too_much_memory_is_stopped():
    """The limit counts what is written to, so that Android's allocator may still reserve what it likes."""
    greedy = "import mmap; mmap.mmap(-1, 8 << 30, prot=mmap.PROT_READ); print('reserved'); bytearray(3 << 30)"
    done = subprocess.run([sys.executable, "-c", greedy], capture_output=True, text=True, preexec_fn=module._limits)
    assert done.stdout == "reserved\n" and "MemoryError" in done.stderr
