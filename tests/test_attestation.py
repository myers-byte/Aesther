import copy
import hashlib
import os
import shutil
import socket
import struct
import subprocess
import sys
import time
from pathlib import Path

import pytest

from aether import attestation
from aether.attestation import AttestationError, enrol, quote, verify

pytestmark = pytest.mark.skipif(not shutil.which("swtpm"), reason="swtpm is not installed")
NONCE = bytes(range(32))


@pytest.fixture
def tpm(tmp_path, monkeypatch):
    """A real software TPM, spoken to over a socket instead of /dev/tpmrm0."""
    machines = []

    def start(name):
        folder, link = tmp_path / name, tmp_path / f"{name}.sock"
        folder.mkdir()
        flags = ["--flags", "not-need-init,startup-clear"]
        command = ["swtpm", "socket", "--tpm2", "--tpmstate", f"dir={folder}", *flags]
        machines.append(subprocess.Popen([*command, "--server", f"type=unixio,path={link}"], stderr=subprocess.DEVNULL))
        while not link.exists():
            time.sleep(0.01)
        connection = socket.socket(socket.AF_UNIX)
        connection.connect(str(link))
        values = {number: bytes(32) for number in attestation.PCRS}
        pcrs = tmp_path / f"{name}-pcrs"
        pcrs.mkdir()

        def extend(number, text):
            digest = hashlib.sha256(text).digest()
            body = struct.pack(">I", number) + attestation.PASSWORD + struct.pack(">IH", 1, attestation.SHA256) + digest
            for _ in range(50):
                os.write(connection.fileno(), struct.pack(">HII", 0x8002, len(body) + 10, 0x182) + body)
                status = os.read(connection.fileno(), 4096)[6:10]
                if status != struct.pack(">I", attestation.BUSY):
                    break
            assert status == bytes(4)
            values[number] = hashlib.sha256(values[number] + digest).digest()

        def ask(nonce=NONCE):
            for number, value in values.items():
                (pcrs / str(number)).write_text(value.hex().upper() + "\n")
            monkeypatch.setattr(attestation, "_open", lambda _: os.dup(connection.fileno()))
            return quote(nonce, sysfs=pcrs)

        return extend, ask

    yield start
    for machine in machines:
        machine.kill()
        machine.wait()


def test_a_good_machine_is_trusted_and_a_changed_one_is_not(tpm):
    extend, ask = tpm("one")
    extend(11, b"kernel 1")
    policy = enrol(ask(), NONCE)
    later = os.urandom(32)
    assert verify(ask(later), later, policy)["trusted"]
    extend(11, b"something else")
    with pytest.raises(AttestationError, match="changed PCRs: 11"):
        verify(ask(later), later, policy)


def test_forgeries_are_refused(tpm):
    _, ask = tpm("one")
    evidence = ask()
    policy = enrol(evidence, NONCE)
    with pytest.raises(AttestationError, match="different challenge"):
        verify(evidence, os.urandom(32), policy)
    lied = copy.deepcopy(evidence)
    lied["pcrs"]["7"] = "11" * 32
    with pytest.raises(AttestationError, match="not the signed ones"):
        verify(lied, NONCE)
    for field, match in (("signature", "signature is wrong"), ("message", "signature is wrong")):
        broken = copy.deepcopy(evidence)
        broken[field] = broken[field][:-2] + ("00" if broken[field][-2:] != "00" else "01")
        with pytest.raises(AttestationError, match=match):
            verify(broken, NONCE, policy)
    fewer = copy.deepcopy(evidence)
    del fewer["pcrs"]["11"]
    with pytest.raises(AttestationError, match="different PCRs"):
        verify(fewer, NONCE, policy)
    _, other = tpm("two")
    with pytest.raises(AttestationError, match="different TPM"):
        verify(other(), NONCE, policy)


def test_only_a_restricted_tpm_key_can_be_enrolled(tpm):
    """An ordinary key could sign a made-up quote, so its attributes must be refused."""
    evidence = tpm("one")[1]()
    public = bytearray.fromhex(evidence["key"])
    public[4:8] = struct.pack(">I", attestation.KEY_ATTRIBUTES & ~0x10000)
    with pytest.raises(AttestationError, match="not a restricted"):
        enrol({**evidence, "key": public.hex()}, NONCE)


@pytest.mark.parametrize("evidence", [None, {}, {"key": 1, "message": "", "signature": "", "pcrs": {}}])
def test_malformed_quotes_are_refused(evidence):
    with pytest.raises(AttestationError):
        verify(evidence, NONCE)


def test_it_runs_by_itself():
    """A guest is sent this one file, so it may use nothing else of ours."""
    source = Path(sys.modules["aether.attestation"].__file__).read_text()
    subprocess.run([sys.executable, "-I", "-S", "-c", source, "challenge"], check=True, capture_output=True)
