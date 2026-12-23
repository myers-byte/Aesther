"""Throws damaged input at everything that reads data from outside.

Each parser may refuse, in the one way it promises to, but never fail differently or accept nonsense.
``AETHER_FUZZ_SECONDS`` makes each test run longer; the security workflow does that.
"""

import copy
import json
import os
import random
import time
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
