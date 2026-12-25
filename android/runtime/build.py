#!/usr/bin/env python3
"""Put the whole AETHER system into the phone app: Python, QEMU, OpenSSL, the control plane, console and kernels.

The programs come from Termux's signed repository. Android lets an app run only programs that were installed with it, so
every program and library becomes a native library of the app; the rest is one archive, unpacked at the first start.
"""

import argparse
import gzip
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
APP = HERE.parent / "app/src/main"
REPOSITORY = "https://packages.termux.dev/apt/termux-main"
PREFIX = "data/data/com.termux/files/usr/"
ABIS = {"arm64-v8a": "aarch64", "x86_64": "x86_64"}
PAGE = "16384"  # newer phones have 16 KiB pages
# Part of Android itself.
SYSTEM = {"libc.so", "libm.so", "libdl.so", "liblog.so", "libz.so", "libandroid.so", "libOpenSLES.so", "libaaudio.so"}
# QEMU's network reads the name servers from a file. Android has none, so the app writes one, and this is where.
NAME_SERVERS = (b"/data/data/com.termux/files/usr/etc/resolv.conf", b"/data/data/com.aether.device/files/resolv.conf")
SKIP_PYTHON = re.compile(
    r"lib/python3\.\d+/(test|idlelib|tkinter|turtledemo|ensurepip|pydoc_data|config-|lib-dynload|site-packages|lib2to3"
    r"|turtle\.py)|__pycache__|\.a$"
)
FIRMWARE = {
    "aarch64": ("edk2-aarch64-code.fd", "efi-virtio.rom", "vgabios-stdvga.bin", "vgabios-ramfb.bin"),
    "x86_64": (
        *("bios-256k.bin", "kvmvapic.bin", "linuxboot_dma.bin", "vgabios-stdvga.bin", "vgabios-virtio.bin"),
        *("vgabios-ramfb.bin", "efi-virtio.rom", "multiboot_dma.bin"),
    ),
}


class Changed(SystemExit):
    """Something is not what the signed list says: tampering, or the list was replaced while we were reading."""


def fetch(url):
    request = urllib.request.Request(url, headers={"User-Agent": "aether-build"})
    for attempt in range(5):
        time.sleep(attempt * 5)
        try:
            with urllib.request.urlopen(request, timeout=120) as answer:
                return answer.read()
        except OSError as error:
            print(f"{url}: {error}; trying again", file=sys.stderr)
            last = error
    raise SystemExit(f"{url}: {last}")


def index(cache):
    """The hashes of the package lists, after checking who signed them."""
    signed, plain = cache / "InRelease", cache / "Release"
    signed.write_bytes(fetch(f"{REPOSITORY}/dists/stable/InRelease"))
    plain.unlink(missing_ok=True)
    check = ["gpgv", "--keyring", HERE / "termux-autobuilds.gpg", "--output", plain, signed]
    subprocess.run(check, check=True, stderr=subprocess.DEVNULL)
    section = plain.read_text().split("SHA256:\n", 1)[1]
    lines = [line.split() for line in re.match(r"(?: .*\n?)*", section)[0].splitlines()]
    return {path: digest for digest, _, path in lines}


class Packages:
    def __init__(self, arch, digests, cache):
        self.cache, self.used = cache, {}
        name = f"main/binary-{arch}/Packages.gz"
        listed = self._checked(f"{REPOSITORY}/dists/stable/{name}", digests[name])
        self.known, self.providers = {}, {}
        for block in gzip.decompress(listed).decode().split("\n\n"):
            fields = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line and line[0] != " ")
            if fields:
                self.known[fields["Package"]] = fields

    def _checked(self, url, digest):
        kept = self.cache / digest
        if not kept.exists():
            data = fetch(url)
            if hashlib.sha256(data).hexdigest() != digest:
                raise Changed(f"{url} is not what was signed")
            kept.write_bytes(data)
        return kept.read_bytes()

    def closure(self, names):
        todo, found = list(names), []
        while todo:
            name = todo.pop()
            if name in found:
                continue
            found.append(name)
            depends = self.known[name].get("Depends", "")
            todo += [re.split(r"[ (|]", item.strip())[0] for item in depends.split(",") if item.strip()]
        return found

    def files(self, name):
        """Every file of a package, with links followed inside it: path to content."""
        fields = self.known[name]
        self.used[name] = {"version": fields["Version"], "sha256": fields["SHA256"], "homepage": fields.get("Homepage")}
        self._checked(f"{REPOSITORY}/{fields['Filename']}", fields["SHA256"])
        command = ["dpkg-deb", "--fsys-tarfile", self.cache / fields["SHA256"]]
        data = subprocess.run(command, check=True, capture_output=True).stdout
        files, links = {}, {}
        with tarfile.open(fileobj=io.BytesIO(data)) as archive:
            for item in archive:
                path = os.path.normpath(item.name)
                if not path.startswith(PREFIX):
                    continue
                path = path.removeprefix(PREFIX)
                if item.isfile():
                    files[path] = archive.extractfile(item).read()
                elif item.issym() or item.islnk():
                    target = item.linkname.lstrip("/")
                    if target.startswith(PREFIX) or item.islnk():
                        target = os.path.normpath(target).removeprefix(PREFIX)
                    else:
                        target = os.path.normpath(os.path.join(os.path.dirname(path), item.linkname))
                    links[path] = target
        return files, links


def needed(data):
    """The libraries a program or library names."""
    with tempfile.NamedTemporaryFile() as file:
        file.write(data)
        file.flush()
        said = subprocess.run(
            ["patchelf", "--print-needed", file.name], capture_output=True, check=True, text=True
        ).stdout
    return said.split()


def library_name(soname):
    """Android installs only files called lib*.so. Python opens its own library by name, so that keeps its name."""
    if re.fullmatch(r"libpython3\.\d+\.so", soname):
        return soname
    name = re.sub(r"[^A-Za-z0-9_-]", "_", soname.removesuffix(".so").removeprefix("lib"))
    return f"libae_{name}.so"


def native(abi, packages, out):
    """Write programs and libraries as the app's native libraries. Returns the files that are not programs."""
    arch = ABIS[abi]
    emulators = ["qemu-system-aarch64-headless"] + (["qemu-system-x86-64-headless"] if arch == "x86_64" else [])
    wanted = ["python", "qemu-utils", "openssl-tool", "ca-certificates", "swtpm", *emulators]
    files, links = {}, {}
    for name in packages.closure(wanted):
        its, points = packages.files(name)
        files.update(its)
        links.update(points)

    def content(path):
        for _ in range(8):
            if path in files:
                return files[path]
            path = links.get(path, "")
        return None

    python = next(
        re.fullmatch(r"bin/(python3\.\d+)", path)[1] for path in files if re.fullmatch(r"bin/python3\.\d+", path)
    )
    programs = {"python3": python, "qemu-img": "", "openssl": "", "swtpm": "", "qemu-system-aarch64": ""}
    if arch == "x86_64":
        programs["qemu-system-x86_64"] = ""
    pieces, commands, extensions, todo = {}, {}, {}, []
    for name, actual in programs.items():
        data = content(f"bin/{actual or name}")
        commands[name] = f"libae_bin_{re.sub('[^a-z0-9]', '_', name)}.so"
        pieces[commands[name]] = data
        todo += needed(data)
    for path in sorted(files):
        found = re.fullmatch(rf"lib/{python}/lib-dynload/((\w+)\.cpython[^/]*\.so)", path)
        if found and not re.match(r"_?(test|xxlimited|ctypes_test|curses|dbm|gdbm|tkinter)", found[2]):
            extensions[found[1]] = f"libae_py_{found[2]}.so"
            pieces[extensions[found[1]]] = files[path]
            todo += needed(files[path])
    # Libraries that are opened by name while running.
    todo += ["libswtpm_libtpms.so.0"] if "lib/swtpm/libswtpm_libtpms.so.0" in files else []
    names = {}
    while todo:
        soname = todo.pop()
        if soname in names or soname in SYSTEM:
            continue
        data = content(f"lib/{soname}") or content(f"lib/swtpm/{soname}")
        if data is None:
            raise SystemExit(f"{abi}: nothing provides {soname}")
        names[soname] = library_name(soname)
        if soname.startswith("libslirp"):
            old, new = NAME_SERVERS
            if data.count(old + b"\0") != 1:
                raise SystemExit("libslirp no longer reads its name servers where it did")
            data = data.replace(old, new.ljust(len(old), b"\0"))
        pieces[names[soname]] = data
        todo += needed(data)
    out.mkdir(parents=True, exist_ok=True)
    for name, data in pieces.items():
        target = out / name
        target.write_bytes(data)
        change = ["patchelf", "--page-size", PAGE, "--remove-rpath"]
        for soname in needed(data):
            if soname in names:
                change += ["--replace-needed", soname, names[soname]]
        subprocess.run([*change, target], check=True)
        if name in names.values():
            subprocess.run(["patchelf", "--page-size", PAGE, "--set-soname", name, target], check=True)
        target.chmod(0o755)
    print(f"{abi}: {len(pieces)} programs and libraries, {sum(p.stat().st_size for p in out.iterdir()) >> 20} MiB")
    rest = {
        path: content(path)
        for path in [*files, *links]
        if path.startswith(f"lib/{python}/") and not SKIP_PYTHON.search(path)
    }
    rest |= {
        f"share/qemu/{name}": content(f"share/qemu/{name}") for kind in {"aarch64", arch} for name in FIRMWARE[kind]
    }
    rest |= {
        f"share/qemu/{path.split('/', 2)[2]}": files[path] for path in files if path.startswith("share/qemu/keymaps/")
    }
    rest["etc/cert.pem"] = content("etc/tls/cert.pem")
    rest["etc/openssl.cnf"] = content("etc/tls/openssl.cnf")
    missing = [path for path, data in rest.items() if data is None and not path.startswith("lib/")]
    if missing:
        raise SystemExit(f"{abi}: missing {missing}")
    details = {"python": python, "programs": commands, "extensions": extensions}
    return {path: data for path, data in rest.items() if data is not None}, details


def system_files():
    """AETHER itself."""
    listed = subprocess.run(
        ["git", "ls-files", "-z", "src", "ui", "docs", "stochastica"], cwd=ROOT, check=True, capture_output=True
    )
    names = [name for name in listed.stdout.decode().split("\0") if name and not name.startswith("ui/vendor/source/")]
    found = {f"aether/{name}": (ROOT / name).read_bytes() for name in names if (ROOT / name).is_file()}
    release = ROOT / "microkernel/target/aarch64-unknown-none-softfloat/release"
    for built, name in (("mk-kernel", "microkernel"), ("lattice", "lattice"), ("lattice-guest", "lattice-guest")):
        found[f"aether/kernels/aether-{name}-arm64.elf"] = (release / f"aether-{built}").read_bytes()
    found["aether/kernels/bundle.py"] = (ROOT / "microkernel/lattice/bundle.py").read_bytes()
    return found


def archive(path, files):
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as target:
        for name in sorted(files):
            item = zipfile.ZipInfo(name, (2026, 1, 1, 0, 0, 0))
            item.compress_type = zipfile.ZIP_DEFLATED
            target.writestr(item, files[name])
    print(f"{path.name}: {len(files)} files, {path.stat().st_size >> 20} MiB")


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--abi", action="append", choices=ABIS, help="only this kind of processor")
    parser.add_argument("--cache", type=Path, default=ROOT / "build/termux")
    parser.add_argument("--out", type=Path, default=APP, help="the app's main folder")
    options = parser.parse_args()
    for tool in ("gpgv", "dpkg-deb", "patchelf"):
        if not shutil.which(tool):
            raise SystemExit(f"install {tool}")
    options.cache.mkdir(parents=True, exist_ok=True)
    shared = system_files()
    for attempt in range(4):
        try:
            return pack(options, shared)
        except Changed as error:
            print(f"{error}; reading the signed list again", file=sys.stderr)
            time.sleep(20 * (attempt + 1))
    return pack(options, shared)


def pack(options, shared):
    digests, used = index(options.cache), {}
    for abi in options.abi or ABIS:
        libraries = options.out / "jniLibs" / abi
        shutil.rmtree(libraries, ignore_errors=True)
        packages = Packages(ABIS[abi], digests, options.cache)
        files, details = native(abi, packages, libraries)
        used[abi] = packages.used
        # Its digest is the name of the folder it is unpacked into, so a changed archive is unpacked anew.
        files["runtime.json"] = json.dumps(details, indent=1, sort_keys=True).encode()
        archive(options.out / f"assets/system-{abi}.zip", files)
    archive(options.out / "assets/aether.zip", shared)
    sources = "Sources of these programs: https://github.com/termux/termux-packages, at the versions listed here.\n"
    (options.out / "assets/PROGRAMS.txt").write_text(
        sources
        + "\n".join(
            f"{abi} {name} {item['version']} {item['sha256']} {item['homepage']}"
            for abi, group in used.items()
            for name, item in sorted(group.items())
        )
        + "\n"
    )


if __name__ == "__main__":
    main()
