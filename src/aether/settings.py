"""Settings that an admin changes in the console. Each stands for one environment variable.

A variable that was set outside wins, so a managed installation stays under its manager's control.
"""

import json
import os
from pathlib import Path
from typing import NamedTuple
from urllib.parse import urlsplit


class Setting(NamedTuple):
    env: str
    group: str
    title: str
    help: str
    kind: str = "text"  # text, number, switch, secret, url or list
    default: str = ""
    low: int = 0
    high: int = 0
    live: bool = False  # takes effect without a restart


SETTINGS = {
    item.env: item
    for item in (
        Setting(
            "AETHER_SHARE_LISTEN",
            "Access",
            "Address for guests",
            "Where guest links and sign-in are served to other devices over HTTPS, for example 0.0.0.0:8788. Empty keeps AETHER private.",
        ),
        Setting(
            "AETHER_SHARE_URL",
            "Access",
            "Address guests type",
            "Only if it differs, for example https://vm.example.com behind a tunnel or proxy.",
            "url",
            live=True,
        ),
        Setting(
            "AETHER_ALLOWED_HOSTS",
            "Access",
            "Extra host names",
            "Names this console may be opened under, separated by commas.",
            "list",
            live=True,
        ),
        Setting(
            "AETHER_VM_MAX_INSTANCES",
            "Machines",
            "Most machines",
            "How many machines may exist at once.",
            "number",
            "32",
            1,
            256,
        ),
        Setting(
            "AETHER_VM_FLEET_MAX_MEMORY_MIB",
            "Machines",
            "Memory for machines",
            "Together, in MiB. Empty uses what the computer has.",
            "number",
            "",
            512,
            4194304,
        ),
        Setting(
            "AETHER_VM_FLEET_MAX_VCPUS",
            "Machines",
            "Processors for machines",
            "Together. Empty decides by itself.",
            "number",
            "",
            1,
            1024,
        ),
        Setting(
            "AETHER_VM_HOST_MEMORY_RESERVE_MIB",
            "Machines",
            "Memory kept for this computer",
            "In MiB. Machines never get it.",
            "number",
            "1024",
            128,
            65536,
        ),
        Setting("AETHER_WORKERS", "Jobs", "Workers", "How many jobs run side by side.", "number", "2", 1, 16),
        Setting("AETHER_MODEL_DIR", "AI", "Model folder", "Where GGUF model files are."),
        Setting("AETHER_LLAMA_SERVER", "AI", "llama-server program", "Empty looks in the usual places."),
        Setting("AETHER_NODE_NAME", "Other machines", "This computer's name", "How paired computers know it."),
        Setting(
            "AETHER_NODE_LISTEN",
            "Other machines",
            "Listen for paired computers",
            "For example 0.0.0.0:8790. Empty accepts none.",
        ),
        Setting(
            "AETHER_NODE_ACCEPT", "Other machines", "Work accepted from them", "Job types, separated by commas.", "list"
        ),
        Setting(
            "AETHER_ALERT_WEBHOOK",
            "Watching",
            "Send alerts to",
            "An address that takes JSON, such as a Slack or Discord webhook.",
            "url",
            live=True,
        ),
        Setting(
            "AETHER_OTLP_ENDPOINT",
            "Watching",
            "Send traces to",
            "An OpenTelemetry collector, for example http://127.0.0.1:4318.",
            "url",
            live=True,
        ),
        Setting(
            "AETHER_CARBON_G_PER_KWH",
            "Watching",
            "Grams of CO₂ per kWh",
            "Of your electricity, to show emissions.",
            "number",
            "",
            1,
            2000,
            live=True,
        ),
        Setting(
            "AETHER_OFFSITE_ENDPOINT",
            "Off-site backups",
            "S3 address",
            "For example https://s3.eu-west-2.amazonaws.com.",
            "url",
            live=True,
        ),
        Setting("AETHER_OFFSITE_BUCKET", "Off-site backups", "Bucket", "With object lock turned on.", live=True),
        Setting("AETHER_OFFSITE_REGION", "Off-site backups", "Region", "", default="us-east-1", live=True),
        Setting("AETHER_OFFSITE_KEY", "Off-site backups", "Access key", "", live=True),
        Setting("AETHER_OFFSITE_SECRET", "Off-site backups", "Secret key", "", "secret", live=True),
        Setting(
            "AETHER_OFFSITE_LOCK_DAYS",
            "Off-site backups",
            "Days locked",
            "Nobody can delete a copy before this, not even you. 0 does not lock.",
            "number",
            "30",
            0,
            3650,
            live=True,
        ),
        Setting("AETHER_REGISTRY_USER", "Image registry", "User", "", live=True),
        Setting("AETHER_REGISTRY_PASSWORD", "Image registry", "Password or token", "", "secret", live=True),
        Setting("AETHER_KUBEVIRT_NAMESPACE", "Clusters", "KubeVirt namespace", "", default="aether-vms"),
        Setting("AETHER_LIBVIRT_URI", "Clusters", "libvirt address", "For example qemu:///system."),
        Setting("AETHER_OLLAMA_URL", "AI", "Ollama address", "If you use Ollama as well.", "url"),
        Setting("AETHER_NATS_URL", "Clusters", "NATS address", "For the message bus."),
        Setting(
            "AETHER_NATIVE_ENABLED", "Advanced", "Native runtime", "The experimental capability runtime.", "switch"
        ),
        Setting("AETHER_ENABLED", "Advanced", "Echo journal: allow", "Needed by the setting below.", "switch"),
        Setting(
            "AETHER_ECHO_SHADOW",
            "Advanced",
            "Echo journal: shadow requests",
            "Record a second, chained journal of requests.",
            "switch",
        ),
    )
}


class SettingError(ValueError):
    pass


def check(name, value):
    item = SETTINGS.get(name)
    if item is None:
        raise SettingError(f"there is no setting {name}")
    value = {True: "1", False: ""}.get(value, value) if item.kind == "switch" else value
    value = str(value if value is not None else "").strip()
    if len(value) > 2000 or any(ord(letter) < 32 for letter in value):
        raise SettingError(f"{item.title} must be one line of text")
    if value and item.kind == "number" and (not value.isdigit() or not item.low <= int(value) <= item.high):
        raise SettingError(f"{item.title} is a number from {item.low} to {item.high}")
    if value and item.kind == "url" and (urlsplit(value).scheme not in ("http", "https") or not urlsplit(value).netloc):
        raise SettingError(f"{item.title} must start with https:// or http://")
    if item.kind == "switch" and value not in ("", "1"):
        raise SettingError(f"{item.title} is on or off")
    return value


class Settings:
    def __init__(self, path, environ=os.environ):
        self.path, self.environ = Path(path), environ
        try:
            saved = json.loads(self.path.read_text())
        except (OSError, ValueError):
            saved = {}
        self.saved = {name: value for name, value in saved.items() if name in SETTINGS}
        self.outside = {name for name in SETTINGS if environ.get(name)} - set(
            json.loads(environ.get("AETHER_OWN", "[]"))
        )
        self.started = {}
        self._apply()
        self.started = {name: environ.get(name, "") for name in SETTINGS}

    def _apply(self, only_live=False):
        own = []
        for name, item in SETTINGS.items():
            if name in self.outside:
                continue
            own.append(name)
            if only_live and not item.live:
                continue
            value = self.saved.get(name, item.default)
            if value:
                self.environ[name] = value
            else:
                self.environ.pop(name, None)
        self.environ["AETHER_OWN"] = json.dumps(own)  # so that a restart does not mistake these for outside ones

    def list(self):
        shown = []
        for name, item in SETTINGS.items():
            value = self.environ.get(name, "") if name in self.outside else self.saved.get(name, item.default)
            waiting = not item.live and name not in self.outside and value != self.started[name]
            shown.append(
                {
                    **item._asdict(),
                    "value": ("set" if value else "") if item.kind == "secret" else value,
                    "locked": name in self.outside,
                    "restart_needed": waiting,
                }
            )
        return {"settings": shown, "restart_needed": any(item["restart_needed"] for item in shown)}

    def change(self, changes):
        if not isinstance(changes, dict) or not changes:
            raise SettingError("choose at least one setting")
        checked = {name: check(name, value) for name, value in changes.items()}
        fixed = sorted(set(checked) & self.outside)
        if fixed:
            raise SettingError(f"{SETTINGS[fixed[0]].title} is set outside AETHER, by {fixed[0]}")
        self.saved |= checked
        partial = self.path.with_suffix(".tmp")
        with os.fdopen(os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as stream:
            json.dump(self.saved, stream, indent=2)
        os.replace(partial, self.path)
        self._apply(only_live=True)
        return self.list()
