"""Throws damaged input at everything that reads data from outside.

Each parser may refuse, in the one way it promises to, but never fail differently or accept nonsense.
``AETHER_FUZZ_SECONDS`` makes each test run longer; the security workflow does that.
"""

import copy
import json
import os
import random
import time
from functools import partial
from pathlib import Path

import pytest

from aether.device_report import ROOTS, ReportError, der
from aether.job_kinds import KINDS, validate
from aether.teleport import safe_command
from aether.timelines import TimelineError

SECONDS = float(os.environ.get("AETHER_FUZZ_SECONDS", "0.5"))
ODD = [None, True, -1, 2**70, 1e308, "", "\0", "../../etc/passwd", "a,b=c", "é" * 300, "-drive", [], {}, [[]], {"": 0}]


def rounds(seed):
    """Yield random generators until the time is up. A failure names the round, which repeats it."""
    limit, number = time.monotonic() + SECONDS, 0
    while number < 200 or time.monotonic() < limit:
        yield number, random.Random(f"{seed}{number}")
        number += 1


def damage(data, chance):
    data = bytearray(data)
    for _ in range(chance.randint(1, 8)):
        at = chance.randrange(len(data) + 1)
        choice = chance.randrange(4)
        if choice == 0 and at < len(data):
            data[at] = chance.randrange(256)
        elif choice == 1:
            data[at : at + chance.randint(1, 60)] = b""
        elif choice == 2:
            data[at:at] = chance.randbytes(chance.randint(1, 20))
        else:
            data[at : at + 4] = b"\x84\xff\xff\xff"
    return bytes(data)


def test_certificates():
    import ssl

    first = Path(ROOTS).read_text().split("-----END CERTIFICATE-----")[0] + "-----END CERTIFICATE-----\n"
    good = ssl.PEM_cert_to_DER_cert(first[first.index("-----BEGIN") :])
    list(der(good))
    for number, chance in rounds("der"):
        try:
            list(der(damage(good, chance)))
        except ReportError:
            pass
        except Exception as error:
            pytest.fail(f"round {number}: {error!r}")


def test_job_requests():
    for number, chance in rounds("jobs"):
        kind = chance.choice([*KINDS, "nothing", *[item for item in ODD if isinstance(item, (str, int))]])
        fields = list(KINDS[kind].fields) if kind in KINDS else []
        names = chance.sample([*fields, "extra", ""], chance.randint(0, len(fields) + 1))
        payload = chance.choice([{name: copy.deepcopy(chance.choice(ODD)) for name in names}, chance.choice(ODD)])
        try:
            text = validate(kind, payload)
        except ValueError:
            continue
        except Exception as error:
            pytest.fail(f"round {number}: {kind!r} {payload!r}: {error!r}")
        assert set(json.loads(text)) <= set(fields), number


def test_a_received_machine_can_only_use_its_own_files():
    from test_teleport import DISK, GOOD

    attacks = ["-chardev", "-device", "-drive", "file=/etc/shadow", "-kernel", "/etc/shadow", "-S", "tcp::9,server"]
    attacks += ["-fsdev", "local,path=/,id=x", "vfio-pci,host=01:00.0", "-monitor", "stdio", "-incoming", "exec:id"]
    endings = [",", ",file=/etc/shadow", "\0", ",script=/tmp/x", ",path=/dev/mem", ",dumpdtb=out", ",romfile=in"]
    accepted = 0
    for number, chance in rounds("machine"):
        command = list(GOOD)
        for _ in range(chance.randint(1, 5)):
            at, choice = chance.randrange(len(command) + 1), chance.randrange(4)
            if choice == 0:
                command.insert(at, chance.choice(attacks + ODD))
            elif choice == 1:
                del command[at : at + 1]
            elif choice == 2:
                command[at : at + 1] = [chance.choice(attacks)]
            elif at < len(command) and isinstance(command[at], str):
                command[at] += chance.choice(endings)
        try:
            built = safe_command(command, DISK, "/local/qemu", Path("/local/kernel"))
        except TimelineError:
            continue
        except Exception as error:
            pytest.fail(f"round {number}: {command!r}: {error!r}")
        accepted += 1
        if "-cpu" in built:  # a processor's name reaches nothing, whatever it is
            built[built.index("-cpu") + 1] = ""
        text = json.dumps(built)
        for bad in ("/etc", "vfio", "exec:", "tcp:", "stdio", "fsdev", "/tmp", "/dev/mem", "dumpdtb", "=in", "\\u0000"):
            assert bad not in text, (number, built)
    assert accepted  # otherwise nothing above was tested


MACHINE = {
    "name": "web",
    "os": "debian",
    "memory_mib": 2048,
    "packages": ["nginx"],
    "run": ["true"],
    "features": {"watchdog": True},
    "policy": {"max_cpus": 2, "deny": ["fork"], "require": {"network": "isolated"}},
}


def spoil(value, chance):
    """Change one thing somewhere inside a JSON value."""
    if isinstance(value, dict) and value and chance.random() < 0.8:
        name = chance.choice(list(value))
        action = chance.randrange(4)
        if action == 0:
            del value[name]
        elif action == 1:
            value[chance.choice(["extra", "", "image", "network"])] = copy.deepcopy(chance.choice(ODD))
        else:
            value[name] = spoil(value[name], chance)
        return value
    if isinstance(value, list) and value and chance.random() < 0.5:
        value[chance.randrange(len(value))] = copy.deepcopy(chance.choice(ODD))
        return value
    return copy.deepcopy(chance.choice(ODD))


def test_machine_files_and_policies():
    from aether.guest_features import FeatureError
    from aether.images import ImageError
    from aether.machine import MachineError, check, parse
    from aether.warden import PolicyError, check_policy

    accepted, good = 0, json.dumps(MACHINE).encode()
    for number, chance in rounds("machine-file"):
        spec = copy.deepcopy(MACHINE)
        for _ in range(chance.randint(1, 3)):
            spec = spoil(spec, chance)
        for what, refusals in (
            (lambda spec=spec: check(spec), (ImageError, ValueError)),
            (lambda spec=spec: check_policy(spec), (PolicyError, FeatureError, ValueError)),
            (lambda chance=chance: parse(damage(good, chance).decode("latin-1")), MachineError),
        ):
            try:
                accepted += bool(what())
            except refusals:
                pass
            except Exception as error:
                pytest.fail(f"round {number}: {spec!r}: {error!r}")
    assert accepted
    for deep in ("a = " + "[" * 100_000, "{" * 100_000):
        with pytest.raises(MachineError):
            parse(deep)


def test_attestation_evidence():
    """Without the key, no evidence may be believed, and none may crash the checker."""
    import struct

    from aether.attestation import KEY_ATTRIBUTES, AttestationError, verify

    head = struct.pack(">HHI", 1, 11, KEY_ATTRIBUTES) + bytes(2) + struct.pack(">HHHHI", 0x10, 0x14, 11, 2048, 0)
    key = head + struct.pack(">H", 256) + b"\xc5" * 256
    good = {"key": key.hex(), "message": (b"\xffTCG\x80\x18" + bytes(80)).hex(), "signature": "11" * 256}
    good["pcrs"] = {"0": "00" * 32, "7": "11" * 32}
    for number, chance in rounds("attestation"):
        evidence = copy.deepcopy(good)
        if chance.random() < 0.5:
            evidence = spoil(evidence, chance)
        else:
            part = chance.choice(["key", "message", "signature"])
            evidence[part] = damage(bytes.fromhex(evidence[part]), chance).hex()
        try:
            verify(evidence, b"n" * 32)
        except AttestationError:
            continue
        except Exception as error:
            pytest.fail(f"round {number}: {evidence!r}: {error!r}")
        pytest.fail(f"round {number}: believed {evidence!r}")


def test_ledger_proofs():
    """A damaged proof never convinces."""
    from aether.ledger import (
        consistency_proof,
        inclusion_proof,
        leaf_hash,
        root_of,
        verify_consistency,
        verify_inclusion,
    )

    for number, chance in rounds("proof"):
        size = chance.randint(2, 40)
        leaves = [leaf_hash(str(n).encode()) for n in range(size)]
        index, old = chance.randrange(size), chance.randint(1, size - 1)
        root, before = root_of(leaves), root_of(leaves[:old])
        inside, onward = inclusion_proof(leaves, index), consistency_proof(leaves, old)
        assert verify_inclusion(leaves[index], index, size, inside, root), number
        assert verify_consistency(old, size, before, root, onward), number
        wrong = bytes(32) if chance.random() < 0.5 else chance.randbytes(32)
        assert not verify_inclusion(wrong, index, size, inside, root), number
        assert not verify_consistency(old, size, wrong, root, onward), number
        for proof, check in (
            (inside, partial(verify_inclusion, leaves[index], index, size, root=root)),
            (onward, partial(verify_consistency, old, size, before, root)),
        ):
            changed = list(proof)
            changed.insert(chance.randrange(len(changed) + 1), wrong)
            assert not check(proof=changed), number
            if proof:
                changed = list(proof)
                changed[chance.randrange(len(changed))] = wrong
                assert not check(proof=changed), number


def test_replies_from_a_hostile_guest(tmp_path):
    """The guest writes what the agent client and the console read."""
    import socket
    import threading

    from aether.guest_agent import GuestAgentClient, GuestAgentError

    path, replies = str(tmp_path / "agent.sock"), []
    listener = socket.socket(socket.AF_UNIX)
    listener.bind(path)
    listener.listen(8)

    def guest():
        while True:
            try:
                channel, _ = listener.accept()
            except OSError:
                return
            with channel:
                try:
                    asked = channel.recv(4096)
                    number = json.loads(asked.strip(b"\xff\n"))["arguments"]["id"]
                    channel.sendall(b"\xff" + json.dumps({"return": number}).encode() + b"\n")
                    channel.recv(4096)
                    channel.sendall(replies.pop() + b"\n")
                except (OSError, ValueError):
                    pass

    threading.Thread(target=guest, daemon=True).start()
    try:
        for number, chance in rounds("agent"):
            replies.append(damage(b'{"return": {"pid": 42, "exited": true}}', chance))
            try:
                GuestAgentClient(path, timeout=5).exchange("guest-info")
            except GuestAgentError:
                pass
            except Exception as error:
                pytest.fail(f"round {number}: {error!r}")
            replies.clear()
    finally:
        listener.close()


def test_deep_nesting_is_an_ordinary_refusal():
    from aether.untrusted import read_json

    for deep in ("[" * 16000, '{"a":' * 3000):
        with pytest.raises(ValueError):
            read_json(deep)
