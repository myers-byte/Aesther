"""Private networks between guests. You say who may talk to whom; everything else is dropped.

Each member guest has a second network card whose cable ends here. This switch gives out addresses, answers
address lookups itself, checks that nobody pretends to be another guest, and passes on only what a rule allows
and the replies to it. Guests need no agent, and a guest cannot turn it off.
"""

import collections
import ipaddress
import json
import os
import re
import socket
import struct
import threading
import time
from pathlib import Path

from .guest_features import NETWORK_NAME as NAME
from .guest_features import mac_of
from .vm import VMError

RULE = re.compile(rf"\s*({NAME}|\*)\s+(?:may\s+reach|->)\s+({NAME}|\*)(?:\s+on\s+(.+?))?\s*\.?\s*", re.I)
SERVICES = {
    "ssh": 22,
    "http": 80,
    "https": 443,
    "postgres": 5432,
    "mysql": 3306,
    "redis": 6379,
    "dns": 53,
    "mqtt": 1883,
}
REMEMBER_S = {6: 3600, 17: 120, 1: 30}
GATEWAY = bytes.fromhex("52544eae0001")
BROADCAST = b"\xff" * 6
MAX_FRAME = 65550


class NetworkError(VMError):
    pass


def understand(text):
    """Turn "web may reach db on postgres, tcp/8080" into a rule."""
    found = RULE.fullmatch(text) if isinstance(text, str) and len(text) <= 300 else None
    if not found:
        raise NetworkError(f'write a rule like "web may reach db on tcp/5432", not {str(text)[:80]!r}')
    source, target, wanted = found[1].lower(), found[2].lower(), found[3]
    ports = []
    for item in re.split(r"\s*(?:,|\band\b)\s*", wanted.lower()) if wanted else []:
        item = item.removeprefix("port ").strip()
        protocol, _, port = item.partition("/") if "/" in item else ("tcp", "", item)
        port = str(SERVICES.get(port, port))
        if protocol not in ("tcp", "udp") or not port.isdigit() or not 1 <= int(port) <= 65535:
            raise NetworkError(f"unknown service {item!r}; use tcp/5432, udp/53 or one of {', '.join(SERVICES)}")
        ports.append(f"{protocol}/{int(port)}")
    return {"from": source, "to": target, "ports": ports}


def _checksum(data):
    data += b"\0" * (len(data) % 2)
    total = sum(struct.unpack(f"!{len(data) // 2}H", data))
    total = (total >> 16) + (total & 0xFFFF)
    return ~(total + (total >> 16)) & 0xFFFF


class Filter:
    """What one network does with one frame. No sockets, so every decision can be tested."""

    def __init__(self, network, spec, clock=time.monotonic):
        self.network, self.clock = network, clock
        self.subnet = ipaddress.ip_network(spec["subnet"])
        self.gateway = self.subnet[1].packed
        self.names = {ipaddress.ip_address(address).packed: name for name, address in spec["members"].items()}
        self.addresses = {name: address for address, name in self.names.items()}
        self.macs = {name: mac_of(network, name) for name in self.addresses}
        self.rules = spec["rules"]
        self.flows, self.counts = {}, collections.Counter()
        self.events = collections.deque(maxlen=200)

    def _seen(self, verdict, source, target, what):
        self.counts[verdict] += 1
        last = self.events[-1] if self.events else {}
        if (last.get("verdict"), last.get("from"), last.get("to"), last.get("what")) == (verdict, source, target, what):
            last["times"] += 1
        else:
            event = {"at": time.time(), "verdict": verdict, "from": source, "to": target, "what": what, "times": 1}
            self.events.append(event)

    def _drop(self, source, target, why):
        self._seen("blocked", source, target, why)
        return []

    def handle(self, sender, frame):
        """Return ``[(guest, frame)]`` to deliver."""
        if len(frame) < 34 or frame[6:12] != self.macs[sender]:
            return self._drop(sender, "", "a false hardware address") if len(frame) >= 34 else []
        kind = frame[12:14]
        if kind == b"\x08\x06":
            return self._lookup(sender, frame)
        if kind != b"\x08\x00" or frame[14] >> 4 != 4:
            return []  # IPv6 and the rest do not exist here
        header = (frame[14] & 15) * 4
        length = struct.unpack("!H", frame[16:18])[0]
        if header < 20 or length < header or len(frame) < 14 + length:
            return []
        body = frame[14 + header : 14 + length]
        if frame[23] == 17 and len(body) >= 8 and struct.unpack("!HH", body[:4]) == (68, 67):
            return self._lease(sender, body[8:])
        source, target = frame[26:30], frame[30:34]
        if source != self.addresses[sender]:
            return self._drop(sender, "", "a false address")
        other = self.names.get(target)
        if other is None or other == sender:
            return []  # no broadcasts, and nothing outside this network
        protocol = frame[23]
        if struct.unpack("!H", frame[20:22])[0] & 0x3FFF:
            return self._drop(sender, other, "a fragment")
        if protocol == 1 and len(body) >= 8:
            ports, what = (0, 0), "ping"
        elif protocol in (6, 17) and len(body) >= 8:
            ports = struct.unpack("!HH", body[:4])
            what = f"{'tcp' if protocol == 6 else 'udp'}/{ports[1]}"
        else:
            return self._drop(sender, other, f"protocol {protocol}")
        now, flow = self.clock(), (protocol, sender, other, *ports)
        back = (protocol, other, sender, *reversed(ports))
        known = next((item for item in (flow, back) if self.flows.get(item, 0) > now), None)
        if known is None:
            if protocol == 6 and body[13] & 0x12 != 2:  # only a first packet may open a connection
                return self._drop(sender, other, what)
            if not self._allowed(sender, other, what):
                return self._drop(sender, other, what)
            if len(self.flows) >= 65536:
                self.flows = {item: until for item, until in self.flows.items() if until > now}
                if len(self.flows) >= 65536:
                    return self._drop(sender, other, "too many connections")
            known = flow
            self._seen("allowed", sender, other, what)
        self.flows[known] = now + REMEMBER_S[protocol]
        self.counts["bytes"] += len(frame)
        return [(other, self.macs[other] + GATEWAY + frame[12:])]

    def _allowed(self, source, target, what):
        for rule in self.rules:
            if rule["from"] in ("*", source) and rule["to"] in ("*", target):
                open_to = rule["ports"]
                if not open_to or what == "ping" or what in open_to:
                    return True
        return False

    def _lookup(self, sender, frame):
        """Every address in this network is reached through the switch."""
        if len(frame) < 42 or frame[20:22] != b"\0\x01":
            return []
        source, target = frame[28:32], frame[38:42]
        if source not in (self.addresses[sender], bytes(4)):
            return self._drop(sender, "", "a false address")
        if source == bytes(4) or target not in (*self.names, self.gateway) or target == self.addresses[sender]:
            return []  # also how a guest finds its own address free
        mac = self.macs[sender]
        answer = mac + GATEWAY + b"\x08\x06" + b"\0\x01\x08\0\x06\x04\0\x02" + GATEWAY + target + mac + source
        return [(sender, answer.ljust(60, b"\0"))]

    def _lease(self, sender, data):
        """A small DHCP server: one fixed address for each guest."""
        if len(data) < 240 or data[0] != 1 or data[236:240] != b"\x63\x82\x53\x63" or data[28:34] != self.macs[sender]:
            return []
        wanted, at = None, 240
        while at + 1 < len(data) and data[at] != 255:
            if data[at] == 0:
                at += 1
                continue
            if data[at] == 53:
                wanted = data[at + 2 : at + 3]
            at += 2 + data[at + 1]
        kind = {b"\x01": 2, b"\x03": 5}.get(wanted)
        if kind is None:
            return []
        options = b"\x63\x82\x53\x63" + bytes((53, 1, kind, 54, 4)) + self.gateway + b"\x33\x04\x00\x01\x51\x80"
        options += b"\x01\x04" + self.subnet.netmask.packed + b"\xff"
        address = self.addresses[sender]
        reply = b"\x02\x01\x06\0" + data[4:8] + b"\0\0\x80\0" + bytes(4) + address + self.gateway + bytes(4)
        reply += data[28:44] + bytes(192) + options
        udp = struct.pack("!HHHH", 67, 68, 8 + len(reply), 0) + reply
        ip = struct.pack("!BBHHHBBH", 0x45, 0, 20 + len(udp), 0, 0, 64, 17, 0) + self.gateway + b"\xff" * 4
        ip = ip[:10] + struct.pack("!H", _checksum(ip)) + ip[12:]
        self.counts["leases"] += 1
        return [(sender, BROADCAST + GATEWAY + b"\x08\x00" + ip + udp)]


class Networks:
    """Keeps the networks, and one cable to each running member."""

    def __init__(self, path, fleet, ledger, source_of=lambda guest: None):
        self.path, self.fleet, self.ledger, self.source_of = Path(path), fleet, ledger, source_of
        self._lock = threading.RLock()
        self._saved = json.loads(self.path.read_text()) if self.path.exists() else {}
        self._filters = {name: Filter(name, spec) for name, spec in self._saved.items()}
        self._cables = {}

    def _save(self):
        partial = self.path.with_suffix(".tmp")
        partial.write_text(json.dumps(self._saved, indent=2) + "\n")
        os.replace(partial, self.path)

    def _get(self, name):
        if name not in self._saved:
            raise NetworkError(f"there is no network called {name}")
        return self._saved[name]

    def set(self, name, rules, actor="authenticated_operator"):
        """Create a network or replace its rules. Takes effect at once; open connections are checked again."""
        if not re.fullmatch(NAME, str(name)):
            raise NetworkError("a network's name is lower-case letters, digits and dashes")
        if not isinstance(rules, list) or len(rules) > 200:
            raise NetworkError("rules must be a list of up to 200")
        rules = [understand(rule) if isinstance(rule, str) else understand(describe(rule)) for rule in rules]
        with self._lock:
            if name not in self._saved:
                used = {spec["subnet"] for spec in self._saved.values()}
                free = (f"10.77.{n}.0/24" for n in range(256))
                subnet = next((item for item in free if item not in used), None)
                if subnet is None:
                    raise NetworkError("there is no room for another network")
                self._saved[name] = {"subnet": subnet, "members": {}, "rules": []}
            self._saved[name]["rules"] = rules
            self._changed(name)
        self.ledger.append(actor, "network_changed", f"network:{name}", {"rules": [describe(rule) for rule in rules]})
        return self.show(name)

    def _changed(self, name):
        self._save()
        old = self._filters.get(name)
        self._filters[name] = Filter(name, self._saved[name])
        if old:
            self._filters[name].events, self._filters[name].counts = old.events, old.counts

    def join(self, name, guest):
        """Give a guest its address. Its card appears at its next start."""
        with self._lock:
            spec = self._get(name)
            if any(guest in other["members"] for key, other in self._saved.items() if key != name):
                raise NetworkError(f"{guest} is already in another network")
            if guest not in spec["members"]:
                used = set(spec["members"].values())
                hosts = (str(item) for item in list(ipaddress.ip_network(spec["subnet"]).hosts())[9:])
                address = next((item for item in hosts if item not in used), None)
                if address is None:
                    raise NetworkError(f"{name} is full")
                spec["members"][guest] = address
                self._changed(name)
            return spec["members"][guest]

    def leave(self, guest):
        with self._lock:
            for name, spec in self._saved.items():
                if spec["members"].pop(guest, None):
                    self._changed(name)

    def remove(self, name, confirmation):
        with self._lock:
            if self._get(name)["members"]:
                raise NetworkError(f"{', '.join(self._saved[name]['members'])} still belong to {name}")
            if confirmation != "REMOVE:" + name:
                raise NetworkError(f"confirm with REMOVE:{name}")
            del self._saved[name], self._filters[name]
            self._save()
        self.ledger.append("authenticated_operator", "network_removed", f"network:{name}", {})
        return {"removed": name}

    def of(self, guest):
        return next((name for name, spec in self._saved.items() if guest in spec["members"]), None)

    def show(self, name):
        spec, active = self._get(name), self._filters[name]
        connected = {guest for guest, cable in self._cables.items() if cable["network"] == name}
        return {
            "name": name,
            "subnet": spec["subnet"],
            "members": [{"id": g, "address": a, "connected": g in connected} for g, a in spec["members"].items()],
            "rules": [describe(rule) for rule in spec["rules"]],
            "counts": dict(active.counts),
            "events": list(active.events)[-50:][::-1],
        }

    def overview(self):
        return {"networks": [self.show(name) for name in self._saved]}

    # --- cables -------------------------------------------------------------

    def refresh(self, running):
        """Plug in members that started, and forget those that stopped."""
        with self._lock:
            for guest in list(self._cables):
                if guest not in running or self.of(guest) != self._cables[guest]["network"]:
                    self._unplug(guest)
            for guest, state in running.items():
                name = state.get("features", {}).get("private_network")
                if not name or guest in self._cables or self.source_of(guest):
                    continue  # a copy still holds the original's address, so it gets no cable
                if self.of(guest) != name:
                    self.leave(guest)
                    if name not in self._saved:
                        self.set(name, [], "aether")
                    self.join(name, guest)
                self._plug(name, guest)

    def _plug(self, name, guest):
        link = socket.socket(socket.AF_UNIX)
        link.settimeout(2)
        try:
            link.connect(str(self.fleet.get(guest).agent_dir / "net.sock"))
        except OSError:
            link.close()
            return  # tried again at the next refresh
        link.settimeout(None)
        self._cables[guest] = {"network": name, "link": link, "lock": threading.Lock()}
        threading.Thread(target=self._read, args=(name, guest, link), daemon=True, name=f"net-{guest}").start()

    def _unplug(self, guest):
        cable = self._cables.pop(guest, None)
        if cable:
            cable["link"].close()

    def _read(self, name, guest, link):
        stream = link.makefile("rb")
        try:
            while head := stream.read(4):
                size = int.from_bytes(head, "big")
                if len(head) < 4 or not 0 < size <= MAX_FRAME:
                    break
                frame = stream.read(size)
                if len(frame) < size:
                    break
                with self._lock:
                    if name not in self._filters or guest not in self._filters[name].addresses:
                        break
                    out = self._filters[name].handle(guest, frame)
                for other, answer in out:
                    self._send(other, answer)
        except (OSError, ValueError):
            pass
        with self._lock:
            if self._cables.get(guest, {}).get("link") is link:
                self._unplug(guest)

    def _send(self, guest, frame):
        cable = self._cables.get(guest)
        if cable:
            try:
                with cable["lock"]:
                    cable["link"].sendall(len(frame).to_bytes(4, "big") + frame)
            except OSError:
                pass

    def stop(self):
        self.refresh({})


def describe(rule):
    if not isinstance(rule, dict) or not isinstance(rule.get("ports", []), list):
        raise NetworkError("a rule has from, to and ports")
    ports = ", ".join(map(str, rule.get("ports", [])))
    return f"{rule.get('from')} may reach {rule.get('to')}" + (f" on {ports}" if ports else "")
