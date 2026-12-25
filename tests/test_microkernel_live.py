"""Use the live microkernel the way a person does: over its serial line and its web server."""

import os
import random
import re
import shutil
import socket
import subprocess
import threading
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

IMAGE = Path(__file__).parents[1] / "microkernel/target/aarch64-unknown-none-softfloat/release/aether-mk-kernel"
APPS = IMAGE.parents[2] / "apps"
QEMU = shutil.which("qemu-system-aarch64")
REQUIRED = os.environ.get("AETHER_REQUIRE_MICROKERNEL") == "1"
PROMPT = "aether>\x1b[0m "


class Board:
    def __init__(self, disk, cores=4):
        with socket.create_server(("127.0.0.1", 0)) as free:
            self.port = free.getsockname()[1]
        command = [QEMU, "-machine", "virt,gic-version=2", "-cpu", "max", "-smp", str(cores), "-m", "256", "-nographic"]
        command += ["-kernel", str(IMAGE), "-append", "live", "-global", "virtio-mmio.force-legacy=false"]
        command += ["-netdev", f"user,id=n,hostfwd=tcp:127.0.0.1:{self.port}-:80"]
        command += ["-drive", f"file={disk},if=none,id=d,format=raw"]
        command += ["-device", "virtio-blk-device,drive=d,bus=virtio-mmio-bus.0"]
        command += ["-device", "virtio-net-device,netdev=n,bus=virtio-mmio-bus.8"]
        command += ["-device", "virtio-rng-device,bus=virtio-mmio-bus.16"]
        self.process = subprocess.Popen(
            command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT
        )
        self.said, self.at = "", 0
        threading.Thread(target=self._read, daemon=True).start()
        self.wait(PROMPT)

    def _read(self):
        while data := self.process.stdout.read1(65536):
            self.said += data.decode(errors="replace")

    def wait(self, text, seconds=60):
        """Everything said up to ``text``, which must come."""
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            found = self.said.find(text, self.at)
            if found >= 0:
                part, self.at = self.said[self.at : found], found + len(text)
                return part
            time.sleep(0.02)
        pytest.fail(f"never said {text!r}:\n{self.said[-3000:]}")

    def type(self, text):
        self.process.stdin.write(text.encode())
        self.process.stdin.flush()

    def run(self, line):
        self.type(line + "\r")
        self.wait(line)
        return self.wait(PROMPT)

    def web(self, path="", data=None):
        request = Request(f"http://127.0.0.1:{self.port}/{path}", data, method="PUT" if data is not None else "GET")
        with urlopen(request, timeout=30) as answer:
            return answer.read()

    def cut_power(self):
        self.process.kill()
        self.process.wait()


@pytest.fixture
def start(tmp_path):
    if not (QEMU and IMAGE.is_file()):
        assert not REQUIRED, "the microkernel or QEMU is missing"
        pytest.skip("run microkernel/build.sh and install qemu-system-aarch64")
    disk = tmp_path / "disk"
    with disk.open("wb") as stream:
        stream.truncate(16 << 20)
    boards = []

    def make(**options):
        boards.append(Board(disk, **options))
        return boards[-1]

    yield make
    for board in boards:
        board.cut_power()


def test_shell_files_web_and_apps(start):
    board = start()
    assert "4 processor(s)" in board.said
    assert "17984 primes" in board.run("run primes")
    board.run("write note.txt it survives")
    assert "it survives" in board.run("cat note.txt")
    assert re.search(r"20\d\d-\d\d-\d\d", board.run("date"))
    assert board.run("random") != board.run("random")
    page = board.web().decode()
    assert "AETHER microkernel" in page and "note.txt" in page
    assert board.web("files/note.txt") == b"it survives\n"
    big = random.Random(1).randbytes(3_000_000)
    board.web("files/big", big)
    assert board.web("files/big") == big
    board.web("files/up.wasm", (APPS / "hello.wasm").read_bytes())
    assert "Hello from WebAssembly" in board.run("run up")
    for path, status in (("files/none", 404), ("elsewhere", 404)):
        with pytest.raises(HTTPError) as refused:
            board.web(path)
        assert refused.value.code == status
    board.run("rm big")
    assert "big" not in board.run("ls")
    assert "no such" in board.run("nonsense")
    board.type("poweroff\r")
    assert board.process.wait(20) == 0


def test_no_key_is_lost_however_it_is_typed(start):
    """A key that arrives while the last one is being read must not silence the line."""
    board, chance = start(), random.Random(7)
    for number in range(120):
        line = f"nonsense-{number} " + "x" * chance.randrange(60)
        for letter in line + "\r":
            board.type(letter)
            if chance.random() < 0.4:
                time.sleep(chance.random() / 500)
        board.wait(line)
        assert "no such" in board.wait(PROMPT)


def test_a_program_can_talk_and_be_stopped(start):
    board = start()
    board.type("run guess\r")
    low, high = 1, 100
    for _ in range(8):
        board.wait("Your guess: ")
        board.type(f"{(low + high) // 2}\r")
        said = board.wait(".\r\n") + "."
        if "Yes" in said:
            break
        low, high = ((low + high) // 2 + 1, high) if "Higher" in said else (low, (low + high) // 2 - 1)
    else:
        pytest.fail("the game did not end")
    board.wait(PROMPT)
    board.type("run life\r")
    board.wait("generation 3")
    board.type("\x03")
    board.wait("[stopped]")
    assert "Hello" in board.run("run hello")
    board.run("run life &")
    assert "busy" in board.run("run life &")
    assert "17984" in board.run("run primes")


def test_every_program_survives_the_crash_of_another(start):
    board = start()
    board.run("write kept.txt still here")
    for name in ("network", "disk", "random", "clock"):
        assert "was started again" in board.run(f"crash {name}")
    board.run("crash terminal")
    assert "still here" in board.run("cat kept.txt")
    assert re.search(r"network +\w+ +\S+ +\S+ s +\d+ KiB +1", board.run("ps"))
    for _ in range(50):
        if "0.0.0.0" not in board.run("net"):
            break
        time.sleep(0.2)
    assert board.web("files/kept.txt") == b"still here\n"


def test_bad_programs_are_refused_or_contained(start):
    board = start()
    good = bytearray((APPS / "primes.wasm").read_bytes())
    chance = random.Random(5)
    for number in range(12):
        bad = bytearray(good)
        for _ in range(3):
            bad[chance.randrange(8, len(bad))] = chance.randrange(256)
        board.web("files/bad.wasm", bytes(bad))
        board.type("run bad.wasm\r")
        board.wait("run bad.wasm")
        end = time.monotonic() + 6
        while PROMPT not in board.said[board.at :] and time.monotonic() < end:
            time.sleep(0.05)
        if PROMPT not in board.said[board.at :]:
            board.type("\x03")  # it may simply never end
        board.wait(PROMPT)
        assert "crashed" not in board.said, number
    assert "17984" in board.run("run primes")


def test_files_survive_power_cuts(start):
    chance, kept = random.Random(3), {}
    for cut in range(5):
        board = start(cores=1 + cut % 2)
        for name, data in kept.items():
            assert board.web(f"files/{name}") in data, f"{name} after cut {cut}"
        for number in range(4):
            name, data = f"f{number}", chance.randbytes(chance.randrange(1, 400_000))
            board.web(f"files/{name}", data)
            kept[name] = [data]
        last = chance.randbytes(300_000)
        kept["f0"] = [*kept["f0"], last]  # either the old or the new, never a mixture

        def write(board=board, last=last):
            try:
                board.web("files/f0", last)
            except OSError:
                pass

        writer = threading.Thread(target=write)
        writer.start()
        time.sleep(chance.random() * 0.12)
        board.cut_power()
        writer.join(35)
