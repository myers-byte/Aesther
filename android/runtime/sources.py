#!/usr/bin/env python3
"""Collect the source of every program in the phone app: what its authors published, and how Termux built it.

Their licences ask whoever passes the programs on to pass this on too. Run it after build.py, on a computer with git.
"""

import argparse
import hashlib
import io
import subprocess
import tarfile
import tempfile
from pathlib import Path

from build import APP, fetch

RECIPES = "https://github.com/termux/termux-packages"
# A recipe is a shell file. It is read for its fields only, with nothing installed and nothing built.
READ = r"""
set +eu; TERMUX_PREFIX=/data/data/com.termux/files/usr TERMUX_ARCH=aarch64 TERMUX_SCRIPTDIR=$PWD TERMUX_PKG_BUILDER_DIR=$PWD/$1
TERMUX_PKG_REVISION=0; termux_error_exit() { exit 1; }
. "./$1/build.sh" >/dev/null 2>&1
printf 'v\t%s\t%s\n' "${TERMUX_PKG_VERSION[0]}" "$TERMUX_PKG_REVISION"
for i in "${!TERMUX_PKG_SRCURL[@]}"; do printf 's\t%s\t%s\n' "${TERMUX_PKG_SRCURL[$i]}" "${TERMUX_PKG_SHA256[$i]}"; done
"""


def git(folder, *words):
    return subprocess.run(["git", "-C", folder, *words], check=True, capture_output=True, text=True).stdout


def recipe(folder, name):
    """The folder with the recipe that makes this package, which may be a part of a larger one."""
    for path in git(folder, "ls-tree", "-r", "--name-only", "HEAD", "packages").splitlines():
        parts = path.split("/")
        if len(parts) == 3 and (parts[1:] == [name, "build.sh"] or parts[2] == f"{name}.subpackage.sh"):
            return "/".join(parts[:2])
    raise SystemExit(f"no recipe makes {name}")


def fields(folder, commit, path):
    with tempfile.TemporaryDirectory() as scratch:
        packed = subprocess.run(["git", "-C", folder, "archive", commit, path], check=True, capture_output=True).stdout
        subprocess.run(["tar", "-x", "-C", scratch], input=packed, check=True)
        said = subprocess.run(["bash", "-c", READ, "read", path], cwd=scratch, capture_output=True, text=True).stdout
    lines = [line.split("\t") for line in said.splitlines()]
    version = next(
        (line[1] + (f"-{line[2]}" if line[2] not in ("", "0") else "") for line in lines if line[0] == "v"), ""
    )
    return version, [(line[1], line[2]) for line in lines if line[0] == "s" and line[1]], packed


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("output", type=Path, help="the .tar to write")
    options = parser.parse_args()
    wanted = {}
    for line in (APP / "assets/PROGRAMS.txt").read_text().splitlines()[1:]:
        _, name, version, *_ = line.split()
        wanted[name] = version
    done, notes = set(), []
    with tempfile.TemporaryDirectory() as folder, tarfile.open(options.output, "w") as bundle:
        subprocess.run(["git", "clone", "-q", "--filter=blob:none", "--no-checkout", RECIPES, folder], check=True)

        def add(name, data):
            item = tarfile.TarInfo(name)
            item.size = len(data)
            bundle.addfile(item, io.BytesIO(data))

        for name, version in sorted(wanted.items()):
            path = recipe(folder, name)
            for commit in git(folder, "log", "-30", "--format=%H", "--", path).split():
                found, sources, packed = fields(folder, commit, path)
                if found.split(":")[-1] == version.split(":")[-1]:
                    break
            else:
                raise SystemExit(f"{name} {version}: none of the last recipes in {path} makes this version")
            if (path, found) in done:
                continue
            done.add((path, found))
            notes.append(f"{path.split('/')[1]} {version} {RECIPES}/tree/{commit}/{path}")
            add(f"{path.split('/')[1]}-{found}/recipe.tar", packed)
            for address, digest in sources:
                if address.startswith("git+"):
                    notes.append(f"  {address} at the version above")
                    continue
                data = fetch(address)
                if digest and digest != "SKIP_CHECKSUM" and hashlib.sha256(data).hexdigest() != digest:
                    raise SystemExit(f"{address} is not what the recipe names")
                add(f"{path.split('/')[1]}-{found}/{address.rsplit('/', 1)[1]}", data)
            print(notes[-1], flush=True)
        add("SOURCES.txt", ("\n".join(notes) + "\n").encode())
    print(f"{options.output}: {len(done)} sources, {options.output.stat().st_size >> 20} MiB")


if __name__ == "__main__":
    main()
