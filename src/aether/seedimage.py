"""Write the small ISO disc that hands a new guest its first-boot settings. Needs no other program."""

import os
import struct
import sys
import time
from pathlib import Path

SECTOR = 2048
NAMES = ("user-data", "meta-data", "network-config", "vendor-data")


def _both(value):
    return struct.pack("<I", value) + struct.pack(">I", value)


def _short(value):
    return struct.pack("<H", value) + struct.pack(">H", value)


def _stamp(now):
    return bytes((now.tm_year - 1900, now.tm_mon, now.tm_mday, now.tm_hour, now.tm_min, now.tm_sec, 0))


def _entry(name, start, size, now, folder=False):
    body = bytes((0,)) + _both(start) + _both(size) + _stamp(now) + bytes((2 if folder else 0, 0, 0)) + _short(1)
    body += bytes((len(name),)) + name
    body += b"\0" * ((len(body) + 1) % 2)
    return bytes((len(body) + 1,)) + body


def _folder(files, starts, own, now, encode):
    data = _entry(b"\0", own, SECTOR, now, True) + _entry(b"\1", own, SECTOR, now, True)
    for name in sorted(files, key=encode):
        data += _entry(encode(name), starts[name], len(files[name]), now)
    if len(data) > SECTOR:
        raise ValueError("too many files for a settings disc")
    return data.ljust(SECTOR, b"\0")


def _description(kind, label, sectors, folder, table, now, joliet):
    def text(value, length):
        if joliet:
            return value.ljust(length // 2)[: length // 2].encode("utf-16-be").ljust(length, b"\0")
        return value.encode("ascii")[:length].ljust(length)

    at = (time.strftime("%Y%m%d%H%M%S00", now)).encode() + b"\0"
    never = b"0" * 16 + b"\0"
    data = bytes((kind,)) + b"CD001\x01\0" + text("", 32) + text(label, 32) + bytes(8) + _both(sectors)
    data += (b"%/E" if joliet else b"").ljust(32, b"\0") + _short(1) + _short(1) + _short(SECTOR) + _both(10)
    data += struct.pack("<II", table, 0) + struct.pack(">II", table + 1, 0)
    data += _entry(b"\0", folder, SECTOR, now, True)
    data += text("", 128) * 4 + text("", 37) * 3 + at + at + never + never + b"\x01\0"
    return data.ljust(SECTOR, b"\0")


def build(files, label="cidata"):
    """``files`` maps names to bytes. Returns the whole disc."""
    now = time.gmtime()
    # 16 and 17 describe the disc, 18 ends that list, 19-22 are path tables, 23 and 24 folders, then the files.
    starts, at = {}, 25
    for name in sorted(files):
        starts[name] = at
        at += max(1, -(-len(files[name]) // SECTOR))
    old = {name: f"{name.upper().replace('-', '_')[:8]}.;1".encode() for name in files}
    if len(set(old.values())) != len(old):
        raise ValueError("two settings files have the same short name")

    def path_table(folder, order):
        return (b"\x01\0" + struct.pack(order + "IH", folder, 1) + b"\0\0").ljust(SECTOR, b"\0")

    disc = [
        bytes(16 * SECTOR),
        _description(1, label, at, 23, 19, now, False),
        _description(2, label, at, 24, 21, now, True),
        b"\xffCD001\x01".ljust(SECTOR, b"\0"),
        *(path_table(23, order) for order in "<>"),
        *(path_table(24, order) for order in "<>"),
        _folder(files, starts, 23, now, old.__getitem__),
        _folder(files, starts, 24, now, lambda name: name.encode("utf-16-be")),
    ]
    for name in sorted(files):
        size = max(1, -(-len(files[name]) // SECTOR)) * SECTOR
        disc.append(files[name].ljust(size, b"\0"))
    return b"".join(disc)


def write(folder, output):
    """Make ``output`` from the settings files in ``folder``."""
    files = {name: (Path(folder) / name).read_bytes() for name in NAMES if (Path(folder) / name).is_file()}
    if not files.get("user-data"):
        raise ValueError(f"{folder} has no user-data")
    files.setdefault("meta-data", f"instance-id: iid-{Path(folder).parent.name}\nlocal-hostname: aether\n".encode())
    partial = Path(output).with_suffix(".partial")
    descriptor = os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "wb") as stream:
        stream.write(build(files))
    os.replace(partial, output)
    return Path(output)


if __name__ == "__main__":
    Path(sys.argv[2]).parent.mkdir(parents=True, exist_ok=True)
    print(write(sys.argv[1], sys.argv[2]))
