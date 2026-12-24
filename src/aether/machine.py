"""Machine files: a whole guest described in one small file, checked, compared and created from it.

The same file always gives the same digest, so two computers can show that they run the same description. A language
model may write a draft, but a draft is only text until the operator applies it.
"""

import json
import os
import re

from .guest_features import FeatureError, mac_of, validate
from .images import CATALOGUE, DIGEST, ImageError, user_data, write_seed
from .ledger import GUEST
from .untrusted import read_json, read_toml
from .warden import check_policy, digest

FIELDS = {
    "name": str,
    "os": str,
    "image": str,
    "memory_mib": int,
    "cpus": int,
    "disk_gib": int,
    "ssh_key": str,
    "packages": list,
    "run": list,
    "features": dict,
    "policy": (dict, str),
}
USUAL = {"memory_mib": 2048, "cpus": 2, "disk_gib": 20, "ssh_key": "", "packages": [], "run": [], "features": {}}
DRAFT = """Write one machine file for AETHER as a single JSON object and nothing else.
Fields: name (lower-case letters, digits, dashes), os (one of: {systems}), memory_mib (512-65536), cpus (1-64),
disk_gib (4-512), packages (list of package names), run (list of shell commands run once at first start),
features (object; may set network to "nat" or "isolated", tpm, watchdog, cpu_percent),
policy (one of "sealed", "offline", "sandbox"; leave it out if not asked for).
Use only these fields. Request: """


class MachineError(ImageError):
    pass


def parse(text):
    try:
        return read_json(text) if text.lstrip().startswith("{") else read_toml(text)
    except ValueError as error:
        raise MachineError(f"the machine file cannot be read: {error}") from None


def check(spec):
    """Return the complete, canonical description, or say what is wrong."""
    if not isinstance(spec, dict):
        raise MachineError("a machine file must be an object")
    unknown = sorted(set(spec) - set(FIELDS))
    if unknown:
        raise MachineError("unknown field: " + ", ".join(unknown))
    for name, value in spec.items():
        if type(value) is bool or not isinstance(value, FIELDS[name]):
            raise MachineError(f"{name} has the wrong type")
    if not re.fullmatch(GUEST, spec.get("name", "")) or spec["name"] == "default":
        raise MachineError("name must be lower-case letters, digits and dashes, and not default")
    if ("os" in spec) == ("image" in spec):
        raise MachineError("choose either os or image")
    if "os" in spec and (spec["os"] not in CATALOGUE or CATALOGUE[spec["os"]].how != "cloud"):
        raise MachineError(f"os must be one of: {', '.join(n for n, item in CATALOGUE.items() if item.how == 'cloud')}")
    if "image" in spec and not DIGEST.fullmatch(spec["image"]):
        raise MachineError("image must look like sha256:…")
    full = {**USUAL, **spec}
    for name, low, high in (("memory_mib", 512, 65536), ("cpus", 1, 64), ("disk_gib", 4, 512)):
        if not low <= full[name] <= high:
            raise MachineError(f"{name} must be from {low} to {high}")
    user_data(full["name"], full["ssh_key"], full["packages"], full["run"])
    try:
        if full["features"]:
            validate(full["features"])
    except FeatureError as error:
        raise MachineError(str(error)) from None
    if "policy" in full:
        full["policy"] = check_policy(full["policy"])
    return full


def two_cards(network, name):
    """Ask for an address on the ordinary card and on the private one."""
    cards = {"outside": "52:54:00:12:34:56", "private": mac_of(network, name).hex(":")}  # the first is QEMU's usual
    return {
        "version": 2,
        "ethernets": {
            key: {"match": {"macaddress": mac}, "dhcp4": True, "dhcp6": False, "optional": key == "private"}
            for key, mac in cards.items()
        },
    }


class Machines:
    def __init__(self, fleet, images, warden, arch):
        self.fleet, self.images, self.warden, self.arch = fleet, images, warden, arch

    def _record(self, name):
        path = self.fleet.root / name / "machine.json"
        try:
            return json.loads(path.read_text())
        except FileNotFoundError:
            return None

    def _keep(self, name, spec, image):
        path = self.fleet.root / name / "machine.json"
        partial = path.with_suffix(".tmp")
        partial.write_text(json.dumps({"spec": spec, "image": image}, indent=2) + "\n")
        os.replace(partial, path)

    def plan(self, spec):
        """What applying this file would do. Changes nothing."""
        spec = check(spec)
        name = spec["name"]
        image = spec.get("image") or self.images.find(spec["os"])
        steps, blocked = [], []
        existing = (self.fleet.root / name).exists()
        record = self._record(name) if existing else None
        if not existing:
            if image is None:
                steps.append(f"download {CATALOGUE[spec['os']].title}")
            steps.append(f"create {name}")
        elif record is None:
            blocked.append(f"{name} exists and was not made from a machine file")
        else:
            old = record["spec"]
            changed = sorted(key for key in {*old, *spec} if old.get(key) != spec.get(key))
            fixed = [key for key in changed if key in ("os", "image", "disk_gib", "ssh_key", "packages", "run")]
            if fixed:
                blocked.append(f"{', '.join(fixed)} can only be chosen when a guest is created; use another name")
            steps += [f"change {key}" for key in changed if key not in fixed]
        if not blocked and (not existing or self.fleet.get(name).status()["status"] != "running"):
            steps.append(f"start {name}")
        elif steps:
            steps.append(f"restart {name} yourself for the changes to take effect")
        locked = {**spec, "image": image} if image else spec
        return {
            "name": name,
            "digest": digest(locked),
            "image": image,
            "steps": steps,
            "blocked": blocked,
            "spec": spec,
        }

    def up(self, spec, check_cancelled=lambda: None, first=()):
        """Make the guest match the file. Safe to repeat. ``first`` runs before the file's own commands."""
        plan = self.plan(spec)
        if plan["blocked"]:
            raise MachineError("; ".join(plan["blocked"]))
        spec, name = plan["spec"], plan["name"]
        image = plan["image"] or self.images.fetch(spec["os"], self.arch, check_cancelled)["image"]
        if not (self.fleet.root / name).exists():
            data = user_data(name, spec["ssh_key"], spec["packages"], [*first, *spec["run"]])
            network = spec["features"].get("private_network")
            self.create(name, image, spec["disk_gib"], data, two_cards(network, name) if network else None)
            self._keep(name, spec, image)  # now, so that a second try continues instead of starting over
        manager = self.fleet.get(name)
        running = manager.status()["status"] == "running"
        if not running:
            system = CATALOGUE.get(spec.get("os", ""))
            wanted = {**(system.features if system else {}), **spec["features"]}
            if wanted:
                manager.set_features(wanted)
        if (spec.get("policy") is None) != (self.warden.policy(name) is None) or spec.get("policy"):
            self.warden.set_policy(name, spec.get("policy"), "REMOVE:" + name)
        locked = {**spec, "image": image}
        (self.fleet.root / name / "machine.json").write_text(
            json.dumps({"spec": spec, "image": image}, indent=2) + "\n"
        )
        if not running:
            self.fleet.start(name, spec["memory_mib"], spec["cpus"])
        return {"id": name, "image": image, "digest": digest(locked), "started": not running}

    def create(self, name, image, disk_gib, data=None, network=None):
        """A new stopped guest whose disk starts as ``image`` and stores only its own changes."""
        base = self.images.path(image)
        details = self.images.list()[image]
        disc = details["kind"] == "iso"
        if not disc and disk_gib << 30 < details["disk_bytes"]:
            raise MachineError(f"this image needs a disk of at least {-(-details['disk_bytes'] >> 30)} GiB")
        result = self.fleet.create(name, disk_gib, None if disc else base)
        if data and not disc:
            write_seed(self.fleet.root / name / "cloud-init", name, data, image)
            if network:
                (self.fleet.root / name / "cloud-init" / "network-config").write_text(json.dumps(network) + "\n")
        if disc:
            self.fleet.get(name).set_features({"disc": image})
        made = {"result": {"id": name, "image": image}}
        self.warden.ledger.append("authenticated_operator", "guest_created", f"guest:{name}", made)
        return {**result, "image": image}

    def draft(self, chat, request):
        """Ask the local model for a machine file. Returns it checked, and never applies it."""
        if not isinstance(request, str) or not 1 <= len(request) <= 2000:
            raise MachineError("describe the machine in up to 2000 characters")
        systems = ", ".join(name for name, item in CATALOGUE.items() if item.how == "cloud")
        messages = [{"role": "user", "content": DRAFT.format(systems=systems) + request}]
        problem = ""
        for _ in range(3):
            text = chat(messages, 700)["text"]
            found = re.search(r"\{.*\}", text, re.S)
            try:
                return {"spec": check(parse(found[0] if found else "")), "applied": False}
            except (ValueError, ImageError) as error:
                problem = str(error)
                messages += [
                    {"role": "assistant", "content": text or "(nothing)"},
                    {"role": "user", "content": f"That is not valid: {problem}. Send the corrected JSON object only."},
                ]
        raise MachineError(f"the model did not write a valid machine file: {problem}")
