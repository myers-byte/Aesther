#!/usr/bin/env python3
"""Pack a Linux kernel and one program into the file Lattice loads. Usage: bundle.py KERNEL PROGRAM OUTPUT"""

import struct
import sys
from pathlib import Path


def entry(name, mode, data=b"", device=(0, 0)):
    """One file in the kernel's own archive format (cpio newc)."""
    fields = [0, mode, 0, 0, 1, 0, len(data), 0, 0, *device, len(name) + 1, 0]
    head = b"070701" + b"".join(b"%08X" % field for field in fields) + name.encode() + b"\0"
    return head + bytes(-len(head) % 4) + data + bytes(-len(data) % 4)


def main():
    kernel, program, output = (Path(item) for item in sys.argv[1:])
    disk = entry("dev", 0o040755) + entry("dev/console", 0o020600, device=(5, 1))
    disk += entry("init", 0o100755, program.read_bytes()) + entry("TRAILER!!!", 0)
    image = kernel.read_bytes()
    if image[56:60] != b"ARM\x64":
        raise SystemExit(f"{kernel} is not an ARM64 Linux kernel image")
    header = struct.pack("<8sQQ", b"LATTICE1", len(image), len(disk))
    output.write_bytes(header.ljust(4096, b"\0") + image + bytes(-len(image) % 4096) + disk)


if __name__ == "__main__":
    main()
