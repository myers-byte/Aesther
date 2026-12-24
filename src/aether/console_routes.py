"""Routes behind the console: people, settings, labs, code, networks, secrets and the readings pages show live.

They have the same shape as those in ``routes``: a function that returns ``(status, payload)``.
"""

import base64
import binascii
import itertools
import json
import os
import re
import shutil
import signal
import sys
import threading
import time

from . import __version__, languages, offsite, openapi, program, routes
from .access import RIGHTS, ROLES, AccessError, Refused, current
from .config import SETTINGS
from .guest_ops import screen, send_input
from .labs import LABS
from .networks import describe
from .stack import read as read_stack
from .vm import VMError
from .websocket import SocketClosed, WebSocket

COOKIE = "aether_session"
RESTART = threading.Event()
CODE_SECONDS = 120


def _person():
    person = current.get()
    if person is None:
        raise Refused("sign in first")
    return person


def session_cookie(h, token):
    ends = 7 * 86400 if token else 0
    secure = "; Secure" if h.secure else ""
    return (("Set-Cookie", f"{COOKIE}={token}; Path=/; Max-Age={ends}; HttpOnly; SameSite=Strict{secure}"),)


# --- signing in -------------------------------------------------------------


def me(h):
    """What the page needs before anything else. It is the only thing a stranger can read."""
    person = h.who()
    answer = {"ready": h.access.ready, "signed_in": person is not None, "version": __version__}
    answer["open"] = not h.private  # one person's own computer, before any account exists
    if person:
        answer |= {"name": person.name, "role": person.role, "can": [r for r in ROLES if person.can(r)]}
        if person.role == "guest":
            answer["items"] = list(person.items)
    return 200, answer


def _signed_in(h, token, name):
    return 200, {"signed_in": True, "name": name}, session_cookie(h, token)


def _device(h):
    return h.headers.get("User-Agent", "")


def set_up(h, data):
    code, name = data.get("code", ""), data.get("name")
    operator = os.environ.get("AETHER_OPERATOR_TOKEN", "")
    if operator and h.same(code, operator) and not h.access.ready:
        code = h.access.setup_code()  # whoever holds the operator's token already controls everything
    return _signed_in(h, h.access.set_up(code, name, data.get("password"), _device(h)), name)


def sign_in(h, data):
    name = data.get("name")
    token = h.access.sign_in(name, data.get("password"), _device(h), h.client_address[0])
    return _signed_in(h, token, name)


def join(h, data):
    name = data.get("name", "")
    return _signed_in(h, h.access.join(data.get("token"), name, _device(h), h.client_address[0]), name)


def sign_out(h, data):
    h.access.sign_out(h.session_token())
    connections.check()
    return 200, {"signed_in": False}, session_cookie(h, "")


def change_password(h, data):
    person = _person()
    h.access.sign_in(person.name, data.get("old"), "password change", h.client_address[0])  # proves it is them
    h.access.change(person.name, password=data.get("new"))
    return sign_in(h, {"name": person.name, "password": data.get("new")})


# --- people, keys and links ---------------------------------------------------


def access_overview(h):
    found = {**h.access.people(), **h.access.sessions(), **h.access.keys(), **h.access.links(), "roles": ROLES}
    return 200, {**found, "address": share_address(), "sharing": bool(os.environ.get("AETHER_SHARE_LISTEN"))}


def share_address():
    return os.environ.get("AETHER_SHARE_URL", "").rstrip("/")


def add_link(h, data):
    items = data.get("items")
    for item in items if isinstance(items, list) else ():
        if isinstance(item, dict) and item.get("kind") in ("vm", "studio") and item.get("id") != "default":
            h.vmfleet.get(str(item.get("id")))
        if isinstance(item, dict) and item.get("kind") == "lab" and item.get("id") not in LABS:
            raise AccessError("there is no such lab")
    made = h.access.add_link(
        data.get("label"), items, data.get("hours", 24), data.get("people", 5), getattr(current.get(), "name", "")
    )
    return 201, {**made, "path": f"/#join={made['token']}", "address": share_address()}


def _access(operation, *names):
    def route(h, data):
        result = getattr(h.access, operation)(*(data.get(name) for name in names))
        connections.check()
        return 200, result

    return route


def add_key(h, data):
    return 201, h.access.add_key(_person(), data.get("label"), data.get("role"), data.get("days", 90))


# --- settings -----------------------------------------------------------------


def change_settings(h, data):
    result = SETTINGS.change(data.get("changes"))
    h.store.audit("authenticated_operator", "settings_changed", "settings", {"names": sorted(data["changes"])})
    return 200, result


def restart(h, data):
    """Start AETHER again with its new settings. Machines keep running."""
    if data.get("confirmation") != "RESTART":
        raise ValueError("confirm with RESTART")
    h.store.audit("authenticated_operator", "restarted", "aether", {})
    RESTART.set()
    threading.Timer(0.5, os.kill, (os.getpid(), signal.SIGTERM)).start()
    return 202, {"restarting": True}


def system(h):
    """What this installation is and how much room it has."""
    usage = shutil.disk_usage(h.data_dir)
    return 200, {
        "version": __version__,
        "data": str(h.data_dir),
        "disk": {"total": usage.total, "free": usage.free},
        "integrity": h.integrity.status(),
        "restart_needed": SETTINGS.list()["restart_needed"],
    }


# --- labs -----------------------------------------------------------------------


def start_lab(h, data):
    name = data.get("id")
    started = h.labs.start(name)
    h.consoles.get(f"lab:{name}", h.labs.socket(name))  # it waits for this, so its first lines are kept
    return 200, started


def write_lab_file(h, data):
    try:
        content = base64.b64decode(str(data.get("content_base64", "")), validate=True)
    except binascii.Error:
        raise ValueError("content_base64 is not base64") from None
    return 200, h.labs.write(data.get("id"), data.get("name"), content)


def read_lab_file(h, data):
    content = h.labs.read(data.get("id"), data.get("name"))
    return 200, {"name": data.get("name"), "content_base64": base64.b64encode(content).decode()}


# --- code -----------------------------------------------------------------------


def run_code(h, data):
    """Run one program in a machine and return what it said. A stopped or missing machine says so."""
    vm_id = str(data.get("vm", ""))
    argv = languages.command(data.get("language"), data.get("source"), data.get("words", ()), data.get("input", ""))
    seconds = data.get("timeout_s", 30)
    if type(seconds) is not int or not 1 <= seconds <= CODE_SECONDS:
        raise ValueError(f"timeout_s is from 1 to {CODE_SECONDS}")
    h.vmfleet.get(vm_id)
    started = time.monotonic()
    run = h.timelines.run_in_branch if h.timelines.is_branch(vm_id) else h.timelines.run_in_guest
    done = run(vm_id, argv, seconds, keep=256 * 1024)
    details = {"language": data["language"], "exit_code": done["exit_code"]}
    h.store.audit("authenticated_operator", "code_run", f"guest:{vm_id}", details)
    return 200, {**done, "seconds": round(time.monotonic() - started, 2)}


def installed_languages(h, vm_id):
    """Which languages a running machine has."""
    lines = [f"command -v {tool} >/dev/null && echo {key}" for key, tool in languages.tools().items()]
    said = h.timelines.run_in_guest(vm_id, ["/bin/sh", "-c", "\n".join([*lines, "true"])], 20)
    return 200, {"id": vm_id, "installed": sorted(set(said["output"].split()) & set(languages.LANGUAGES))}


def developer_machine(h, data):
    """Queue a machine with the chosen languages ready to use."""
    spec = languages.developer(data.get("name", "dev"), data.get("languages") or None)
    for name in ("memory_mib", "cpus"):
        if name in data:
            spec[name] = data[name]
    h.machines.plan(spec)
    job = h.store.submit("machine_up", {"machine": spec})
    h.store.audit("authenticated_operator", "job_requested", job["kind"], {"job_id": job["id"]})
    return 202, {**job, "machine": spec}


# --- networks, stacks, secrets, questions ------------------------------------------


def set_network(h, data):
    return 200, h.networks.set(data.get("name"), data.get("rules", []))


def plan_stack(h, data):
    return 200, h.stacks.plan(data.get("stack"))


def stack_up(h, data):
    job = h.store.submit("stack_up", {"stack": written(read_stack(data.get("stack")))})
    h.store.audit("authenticated_operator", "job_requested", job["kind"], {"job_id": job["id"]})
    return 202, job


def written(stack):
    """A checked stack as it would be written, so that a job can check it again."""
    machines = [dict(spec) for spec in stack["machines"]]
    for before, after in itertools.pairwise(machines):
        after["after"] = [before["name"]]  # keep the order it was given
    return {"name": stack["name"], "network": [describe(rule) for rule in stack["network"]], "machine": machines}


def put_secret(h, data):
    return 200, h.secrets.put(data.get("name"), data.get("value"), data.get("guests"))


def ask(h, data):
    return 200, h.knowledge.ask(str(data.get("question", "")), data.get("guest") or None)


def offsite_list(h):
    if not os.environ.get("AETHER_OFFSITE_ENDPOINT"):
        return 200, {"configured": False, "copies": []}
    return 200, {"configured": True, "copies": offsite.from_settings().list("aether/")}


def machines(h):
    """The machine file each guest was made from."""
    found = {item["id"]: h.machines.record(item["id"]) for item in h.vmfleet.list_instances()["instances"]}
    return 200, {"machines": {name: record for name, record in found.items() if record}}


def backups(h):
    """Every disk backup on this computer."""
    found = []
    for item in h.vmfleet.list_instances()["instances"]:
        folder = h.vmfleet.get(item["id"]).vm_dir / "disk-backups"
        for path in sorted(folder.glob("*.qcow2")) if folder.is_dir() else ():
            made, _, kind = path.stem.partition("-")
            size = path.stat().st_blocks * 512
            found.append({"guest": item["id"], "file": path.name, "kind": kind, "at": int(made) / 1000, "bytes": size})
    return 200, {"backups": sorted(found, key=lambda item: -item["at"])}


def features(h):
    names = ("area", "technology", "label", "note")
    listed = [dict(zip(names, (a, t, program.LABELS[label], n), strict=True)) for a, t, label, n in program.PROGRAM]
    return 200, {"technologies": listed, "labels": sorted(program.LABELS.values())}


# --- what a guest link opens -----------------------------------------------------------


def shared(h):
    """Everything this guest may use, and how each is doing."""
    person, found = _person(), []
    for item in person.items:
        shown = dict(item, about={right: RIGHTS[item["kind"]][right] for right in item["rights"]})
        try:
            if item["kind"] in ("vm", "studio"):
                state = h.vm.status() if item["id"] == "default" else h.vmfleet.get(item["id"]).status()
                shown |= {"title": item["id"], "status": state.get("status")}
            elif item["kind"] == "lab":
                state = h.labs.status(item["id"])
                shown |= {"title": state["title"], "status": state["status"]}
            else:
                shown |= {"title": "Local AI", "status": "running" if h.engine.status()["running"] else "stopped"}
        except (VMError, ValueError):
            shown |= {"title": item["id"], "status": "gone"}
        found.append(shown)
    link = h.access.links()["links"]
    ends = next((one["ends"] for one in link if one["id"] == person.link), None)
    return 200, {"name": person.name, "items": found, "ends": ends}


GUEST_POWER = {"start", "stop", "pause", "resume"}
GUEST_COPY = {"checkpoint", "rewind"}


def guest_may(person, path, action, data):
    """Whether a guest link covers this change. What is not listed here is refused."""
    if action:
        vm_id, name = action
        if name == "screen":
            return person.may("vm", vm_id, "watch")
        if name == "input":
            return person.may("vm", vm_id, "use")
        # Sizes and options stay the owner's choice.
        if name in GUEST_POWER:
            return not data and person.may("vm", vm_id, "power")
        return name in GUEST_COPY and person.may("vm", vm_id, "copy")
    if path in ("/api/labs/start", "/api/labs/stop"):
        return person.may("lab", data.get("id"), "power")
    if path == "/api/code/run":
        return person.may("studio", data.get("vm"), "use")
    return path == "/api/ai/chat" and person.may("ai", "", "use")


# --- live connections ----------------------------------------------------------------------


def _screen(h, viewer, vm_id, types):
    """Send the screen each time it changes, and take keys and movements."""
    manager, stopped = h.vm if vm_id == "default" else h.vmfleet.get(vm_id), threading.Event()

    def show():
        last, wait = None, 0.1
        while not stopped.wait(wait):
            try:
                picture = manager._locked_call(lambda: screen(manager, {}))["png_base64"]
            except (VMError, OSError):
                viewer.close(1000, "the machine stopped")
                return
            wait = 0.1 if picture != last else min(1.0, wait * 1.3)
            if picture != last:
                try:
                    viewer.send(base64.b64decode(picture))
                except SocketClosed:
                    return
                last = picture

    threading.Thread(target=show, daemon=True, name=f"screen-{vm_id}").start()
    try:
        while True:
            message = viewer.receive()
            if types and isinstance(message, str):
                manager._locked_call(lambda text=message: send_input(manager, json.loads(text)))
    except (SocketClosed, VMError, ValueError):
        pass
    finally:
        stopped.set()
        viewer.close()


class Connections:
    """Everyone who has a console or a screen open. Whoever loses their access loses it at once."""

    def __init__(self):
        self._open, self._lock = {}, threading.Lock()

    def add(self, viewer, still_allowed):
        with self._lock:
            self._open[viewer] = still_allowed

    def drop(self, viewer):
        with self._lock:
            self._open.pop(viewer, None)

    def check(self, _running=None):
        with self._lock:
            waiting = list(self._open.items())
        for viewer, still_allowed in waiting:
            if not still_allowed():
                viewer.close(1008, "your access has ended")


connections = Connections()


def open_live(h, path, person):
    """Serve ``/live/vms/ID/console``, ``/live/vms/ID/screen`` or ``/live/labs/ID/console``. ``None`` if it is neither."""
    match = re.fullmatch(r"/live/(vms|labs)/([a-z][a-z0-9-]{0,30})/(console|screen)", path)
    if not match or (match[1] == "labs" and match[3] == "screen"):
        return None
    kind, name = {"vms": "vm", "labs": "lab"}[match[1]], match[2]
    if not person.may(kind, name, "watch"):
        raise Refused("you may not see this")
    types, who = person.may(kind, name, "use"), person.name

    def still():
        now = h.who()
        return bool(now and now.may(kind, name, "watch") and (not types or now.may(kind, name, "use")))

    def connected():
        viewer = WebSocket(h)
        connections.add(viewer, still)
        return viewer

    viewer = None
    try:
        if match[3] == "screen":
            state = (h.vm if name == "default" else h.vmfleet.get(name)).status()
            if state.get("status") != "running":
                raise VMError(f"{name} is not running")
            viewer = connected()
            _screen(h, viewer, name, types)
        elif kind == "lab":
            console = h.consoles.get(f"lab:{name}", h.labs.socket(name))
            viewer = connected()
            h.consoles.serve(viewer, console, who, types)
        else:
            console = h.consoles.of_guest(name)
            viewer = connected()
            h.consoles.serve(viewer, console, who, types, lambda r, c: h.consoles.resize(name, r, c))
    finally:
        connections.drop(viewer)
    return True


GET = {
    "/api/me": me,
    "/api/access": access_overview,
    "/api/alerts": lambda h: (200, h.alerts.overview()),
    "/api/backups": backups,
    "/api/features": features,
    "/api/integrity": lambda h: (200, h.integrity.status()),
    "/api/labs": lambda h: (200, h.labs.list()),
    "/api/languages": lambda h: (200, {"languages": languages.catalogue()}),
    "/api/machines": machines,
    "/api/networks": lambda h: (200, h.networks.overview()),
    "/api/offsite": offsite_list,
    "/api/openapi.json": lambda h: (200, openapi.describe(routes, sys.modules[__name__])),
    "/api/plugins": lambda h: (200, h.plugins.list()),
    "/api/pulse": lambda h: (200, h.pulse.overview()),
    "/api/secrets": lambda h: (200, h.secrets.list()),
    "/api/settings": lambda h: (200, SETTINGS.list()),
    "/api/shared": shared,
    "/api/system": system,
    "/api/tracing": lambda h: (200, h.tracer.overview()),
}
POST = {
    "/api/ask": ask,
    "/api/code/machine": developer_machine,
    "/api/code/run": run_code,
    "/api/integrity/accept": lambda h, data: (200, h.integrity.look(accept=True)),
    "/api/join": join,
    "/api/keys/add": add_key,
    "/api/keys/remove": _access("remove_key", "id"),
    "/api/labs/erase": lambda h, data: (200, h.labs.erase(data.get("id"), data.get("confirmation"))),
    "/api/labs/files": lambda h, data: (200, h.labs.files(data.get("id"))),
    "/api/labs/read": read_lab_file,
    "/api/labs/start": start_lab,
    "/api/labs/stop": lambda h, data: (200, h.labs.stop(data.get("id"))),
    "/api/labs/write": write_lab_file,
    "/api/ledger/rotate": lambda h, data: (200, h.store.ledger.rotate_keys()),
    "/api/links/add": add_link,
    "/api/links/close": _access("revoke", "id"),
    "/api/me/password": change_password,
    "/api/networks/remove": lambda h, data: (200, h.networks.remove(data.get("name"), data.get("confirmation"))),
    "/api/networks/set": set_network,
    "/api/people/add": _access("add", "name", "role", "password"),
    "/api/people/change": _access("change", "name", "role", "password", "disabled"),
    "/api/people/remove": _access("remove", "name", "confirmation"),
    "/api/restart": restart,
    "/api/secrets/delete": lambda h, data: (200, h.secrets.delete(data.get("name"))),
    "/api/secrets/put": put_secret,
    "/api/secrets/rotate": lambda h, data: (200, h.secrets.rotate()),
    "/api/sessions/end": _access("end_session", "id"),
    "/api/settings/change": change_settings,
    "/api/setup": set_up,
    "/api/sign-in": sign_in,
    "/api/sign-out": sign_out,
    "/api/stacks/plan": plan_stack,
    "/api/stacks/up": stack_up,
}
PUBLIC = frozenset({"/api/setup", "/api/sign-in", "/api/join", "/api/sign-out"})
# Reads that always need a role, even on a private computer without accounts.
READ_ROLE = {
    "/api/access": "admin",
    "/api/settings": "admin",
    "/api/secrets": "operator",
    "/api/offsite": "operator",
    "/api/shared": "viewer",
}
# Changes need an operator, except these.
CHANGE_ROLE = {
    **dict.fromkeys(
        (
            *("/api/integrity/accept", "/api/ledger/rotate", "/api/nodes/add", "/api/nodes/remove", "/api/restart"),
            *("/api/people/add", "/api/people/change", "/api/people/remove", "/api/sessions/end"),
            *("/api/secrets/rotate", "/api/settings/change", "/api/links/add", "/api/links/close"),
        ),
        "admin",
    ),
    **dict.fromkeys(
        (
            *("/api/ask", "/api/labs/files", "/api/labs/read", "/api/ledger/prove", "/api/ledger/verify"),
            *("/api/lineage/descendants", "/api/machines/plan", "/api/stacks/plan", "/api/placement/plan"),
            *("/api/me/password", "/api/keys/add"),
        ),
        "viewer",
    ),
}
# Requests that carry a program or a file.
LARGE = {
    "/api/code/run": 256 << 10,
    "/api/labs/write": 6 << 20,
    "/api/stacks/plan": 64 << 10,
    "/api/stacks/up": 64 << 10,
}
