import ipaddress
import json
import struct

import pytest

from aether.networks import GATEWAY, Filter, NetworkError, Networks, mac_of, understand


def ip(text):
    return ipaddress.ip_address(text).packed


def frame(sender, source, target, protocol=6, ports=(40000, 5432), flags=2):
    body = struct.pack("!HH", *ports) + bytes(9) + bytes((flags,)) + bytes(6)
    if protocol == 1:
        body = b"\x08\0" + bytes(18)
    header = struct.pack("!BBHHHBBH", 0x45, 0, 20 + len(body), 0, 0, 64, protocol, 0) + ip(source) + ip(target)
    return GATEWAY + mac_of("lan", sender) + b"\x08\x00" + header + body


@pytest.fixture
def lan():
    clock = [0.0]
    members = {"web": "10.77.0.10", "db": "10.77.0.11", "spy": "10.77.0.12"}
    made = Filter(
        "lan",
        {"subnet": "10.77.0.0/24", "members": members, "rules": [understand("web may reach db on postgres")]},
        lambda: clock[0],
    )
    made.now = clock
    return made


def test_rules_read_like_sentences():
    assert understand("web may reach db on postgres, udp/53") == {
        "from": "web",
        "to": "db",
        "ports": ["tcp/5432", "udp/53"],
    }
    assert understand("* -> db") == {"from": "*", "to": "db", "ports": []}
    for wrong in (
        "web db",
        "web may reach db on magic",
        "web may reach db on tcp/99999",
        "Web! -> db",
        None,
        "a" * 400,
    ):
        with pytest.raises(NetworkError):
            understand(wrong)


def test_only_what_a_rule_allows_gets_through(lan):
    [(to, sent)] = lan.handle("web", frame("web", "10.77.0.10", "10.77.0.11"))
    assert to == "db" and sent[:6] == mac_of("lan", "db") and sent[6:12] == GATEWAY
    answer = frame("db", "10.77.0.11", "10.77.0.10", ports=(5432, 40000), flags=0x12)
    assert lan.handle("db", answer)[0][0] == "web"  # the reply
    assert lan.handle("web", frame("web", "10.77.0.10", "10.77.0.11", ports=(1, 22))) == []
    assert lan.handle("db", frame("db", "10.77.0.11", "10.77.0.10")) == []  # not the other way round
    assert lan.handle("spy", frame("spy", "10.77.0.12", "10.77.0.11")) == []
    assert lan.handle("web", frame("web", "10.77.0.10", "10.77.0.11", 1))  # ping, since web may reach db
    lan.now[0] = 4000
    assert lan.handle("db", answer) == []  # the connection was forgotten
    assert [event["verdict"] for event in lan.events][:2] == ["allowed", "blocked"]


def test_nobody_can_pretend_to_be_another_guest(lan):
    assert lan.handle("spy", frame("spy", "10.77.0.10", "10.77.0.11")) == []
    assert lan.handle("spy", frame("web", "10.77.0.10", "10.77.0.11")) == []
    lie = (
        frame("spy", "10.77.0.12", "10.77.0.11")[:12]
        + b"\x08\x06\0\x01\x08\0\x06\x04\0\x01"
        + mac_of("lan", "spy")
        + ip("10.77.0.10")
        + bytes(6)
        + ip("10.77.0.11")
    )
    assert lan.handle("spy", lie) == []
    assert lan.events[-1]["what"] == "a false address"


def test_addresses_are_given_out_and_looked_up(lan):
    mac = mac_of("lan", "db")
    asked = b"\x01\x01\x06\0" + b"abcd" + bytes(20) + mac + bytes(202) + b"\x63\x82\x53\x63\x35\x01\x01\xff"
    udp = struct.pack("!HHHH", 68, 67, 8 + len(asked), 0) + asked
    packet = struct.pack("!BBHHHBBH", 0x45, 0, 20 + len(udp), 0, 0, 64, 17, 0) + bytes(4) + b"\xff" * 4 + udp
    [(to, reply)] = lan.handle("db", b"\xff" * 6 + mac + b"\x08\0" + packet)
    assert to == "db" and reply[42 + 16 : 42 + 20] == ip("10.77.0.11") and reply[42 + 4 : 42 + 8] == b"abcd"
    question = b"\xff" * 6 + mac + b"\x08\x06\0\x01\x08\0\x06\x04\0\x01" + mac + ip("10.77.0.11") + bytes(6)
    [(_, found)] = lan.handle("db", question + ip("10.77.0.10"))
    assert found[22:28] == GATEWAY
    assert lan.handle("db", question + ip("10.77.0.99")) == []


def test_broken_frames_never_crash_it(lan):
    import random

    chance = random.Random(7)
    good = [frame("web", "10.77.0.10", "10.77.0.11"), frame("web", "10.77.0.10", "10.77.0.11", 17, (68, 67))]
    for _ in range(20000):
        data = bytearray(chance.choice(good))
        for _ in range(chance.randint(1, 4)):
            data[chance.randrange(12, len(data))] = chance.randrange(256)
        lan.handle("web", bytes(data[: chance.randint(0, len(data))]))


def test_networks_are_kept_and_guests_get_fixed_addresses(tmp_path):
    class Ledger:
        def append(self, *_):
            pass

    networks = Networks(tmp_path / "n.json", None, Ledger())
    networks.set("lan", ["web may reach db on http"])
    assert networks.join("lan", "web") == "10.77.0.10" and networks.join("lan", "db") == "10.77.0.11"
    assert networks.join("lan", "web") == "10.77.0.10"
    networks.set("other", [])
    with pytest.raises(NetworkError):
        networks.join("other", "web")
    again = Networks(tmp_path / "n.json", None, Ledger())
    assert again.show("lan")["rules"] == ["web may reach db on tcp/80"]
    with pytest.raises(NetworkError):
        again.remove("lan", "REMOVE:lan")
    again.leave("web"), again.leave("db")
    assert again.remove("lan", "REMOVE:lan") == {"removed": "lan"}
    assert list(json.loads((tmp_path / "n.json").read_text())) == ["other"]
