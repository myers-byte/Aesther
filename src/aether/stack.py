"""Several guests in one file: which machines, which private network, and who may talk to whom.

.. code-block:: toml

    name = "shop"
    network = ["web may reach db on postgres"]

    [[machine]]
    name = "db"
    os = "debian"

    [[machine]]
    name = "web"
    os = "alpine"
    after = ["db"]
"""

import re

from .machine import MachineError, check, digest, parse
from .networks import Networks, understand

FIELDS = {"name", "network", "machine"}


def read(text):
    return check_stack(parse(text) if isinstance(text, str) else text)


def check_stack(stack):
    if not isinstance(stack, dict) or set(stack) - FIELDS or not isinstance(stack.get("machine"), list):
        raise MachineError(f"a stack has {', '.join(sorted(FIELDS))}")
    name, rules = stack.get("name"), stack.get("network", [])
    if not re.fullmatch(r"[a-z][a-z0-9-]{0,30}", str(name)):
        raise MachineError("the stack needs a name in lower-case letters, digits and dashes")
    if not 1 <= len(stack["machine"]) <= 32 or not isinstance(rules, list):
        raise MachineError("a stack has 1 to 32 machines, and network lists rules")
    machines, after = {}, {}
    for item in stack["machine"]:
        if not isinstance(item, dict) or not isinstance(item.get("after", []), list):
            raise MachineError("each machine is a table, and after lists names")
        spec = {key: value for key, value in item.items() if key != "after"}
        spec["features"] = {**spec.get("features", {}), "private_network": name}
        spec = check(spec)
        if spec["name"] in machines:
            raise MachineError(f"two machines are called {spec['name']}")
        machines[spec["name"]], after[spec["name"]] = spec, item.get("after", [])
    for rule in (understand(rule) for rule in rules):
        for end in (rule["from"], rule["to"]):
            if end != "*" and end not in machines:
                raise MachineError(f"the network rules name {end}, which is not in this stack")
    order = []
    while len(order) < len(machines):
        ready = [n for n in machines if n not in order and all(item in order for item in after[n])]
        if not ready:
            raise MachineError("these machines wait for each other or for one that does not exist")
        order += ready
    return {"name": name, "network": rules, "machines": [machines[item] for item in order]}


class Stacks:
    def __init__(self, machines, networks: Networks):
        self.machines, self.networks = machines, networks

    def _hosts(self, stack):
        """Members know each other by name."""
        lines = [f"{self.networks.join(stack['name'], spec['name'])} {spec['name']}" for spec in stack["machines"]]
        text = "\\n".join(lines)
        return f"printf '{text}\\n' >> /etc/hosts"

    def plan(self, stack):
        stack = read(stack)
        plans = [self.machines.plan(spec) for spec in stack["machines"]]
        steps = [f"set the rules of the network {stack['name']}"] + [step for plan in plans for step in plan["steps"]]
        blocked = [text for plan in plans for text in plan["blocked"]]
        return {"name": stack["name"], "digest": digest(stack), "steps": steps, "blocked": blocked, "stack": stack}

    def up(self, stack, check_cancelled=lambda: None):
        """Make everything match the file. Safe to repeat."""
        stack = read(stack)
        self.networks.set(stack["name"], stack["network"])
        hosts, made = self._hosts(stack), []
        for spec in stack["machines"]:
            check_cancelled()
            made.append(self.machines.up(spec, check_cancelled, first=[hosts]))
        return {"name": stack["name"], "machines": made, "network": self.networks.show(stack["name"])}
