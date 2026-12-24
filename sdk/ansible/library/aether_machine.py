#!/usr/bin/python
"""Ansible module: make a guest match a machine file."""

DOCUMENTATION = r"""
module: aether_machine
short_description: Create, update or stop an AETHER guest from a machine file
description:
  - Runs on the computer that hosts the control plane, where the aether package is installed.
options:
  machine: {description: The machine file as a dictionary., type: dict, required: true}
  state: {description: Whether the guest should run., choices: [running, stopped], default: running, type: str}
  url: {description: The control plane., default: "http://127.0.0.1:8787", type: str}
  token: {description: The operator token. Read from /etc/aether/aether.env when left out., type: str}
"""
EXAMPLES = r"""
- aether_machine:
    machine: {name: web, os: debian, packages: [nginx]}
"""

from ansible.module_utils.basic import AnsibleModule  # noqa: E402

try:
    from aether.client import ApiError, Client
except ImportError:
    Client = None


def main():
    module = AnsibleModule(
        argument_spec={
            "machine": {"type": "dict", "required": True},
            "state": {"choices": ["running", "stopped"], "default": "running"},
            "url": {"default": "http://127.0.0.1:8787"},
            "token": {"no_log": True},
        },
        supports_check_mode=True,
    )
    if Client is None:
        module.fail_json(msg="the aether package is not installed for this Python")
    wanted, client = module.params, Client(module.params["url"], module.params["token"])
    machine = {name: value for name, value in wanted["machine"].items() if value is not None}
    try:
        if wanted["state"] == "stopped":
            name = machine["name"]
            running = any(item["id"] == name and item["status"] != "stopped" for item in client.guests())
            if running and not module.check_mode:
                client.guest(name, "stop")
            module.exit_json(changed=running)
        plan = client.post("/api/machines/plan", machine=machine)
        if plan["blocked"]:
            module.fail_json(msg="; ".join(plan["blocked"]))
        if plan["steps"] and not module.check_mode:
            client.run_job("machine_up", {"machine": machine})
        module.exit_json(changed=bool(plan["steps"]), steps=plan["steps"], digest=plan["digest"])
    except (ApiError, KeyError, OSError) as error:
        module.fail_json(msg=str(error))


if __name__ == "__main__":
    main()
