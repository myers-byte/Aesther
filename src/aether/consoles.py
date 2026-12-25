"""Live consoles. Several people can watch one, each by name, and those allowed to can type."""

import collections
import json
import re
import socket
import threading
import time

from .guest_agent import GuestAgentClient, GuestAgentError
from .vm import VMError
from .websocket import SocketClosed

KEEP = 256 * 1024  # what someone who joins later still sees


class Console:
    """One serial line, held open while its machine runs."""

    def __init__(self, name, path, on_close):
        self.name, self.path, self._on_close = name, path, on_close
        self.link = socket.socket(socket.AF_UNIX)
        self.link.settimeout(3)
        self.link.connect(str(path))
        self.link.settimeout(None)
        self.past, self.size = collections.deque(), 0
        self.viewers, self._lock, self.open = {}, threading.RLock(), True
        threading.Thread(target=self._read, daemon=True, name=f"console-{name}").start()

    def _read(self):
        try:
            while data := self.link.recv(65536):
                with self._lock:
                    self.past.append(data)
                    self.size += len(data)
                    while self.size > KEEP:
                        self.size -= len(self.past.popleft())
                    viewers = list(self.viewers)
                for viewer in viewers:
                    self._tell(viewer, data)
        except OSError:
            pass
        self.close()

    def _tell(self, viewer, data):
        try:
            viewer.send(data)
        except SocketClosed:
            self.leave(viewer)

    def _present(self):
        people = [{"name": who, "types": types} for who, types in self.viewers.values()]
        text = json.dumps({"people": people})
        for viewer in list(self.viewers):
            self._tell(viewer, text)

    def join(self, viewer, who, types):
        with self._lock:
            past = b"".join(self.past)
            self.viewers[viewer] = (who, types)
        if past:
            self._tell(viewer, past)
        self._present()

    def leave(self, viewer):
        with self._lock:
            if self.viewers.pop(viewer, None):
                self._present()

    def type(self, data):
        self.link.sendall(data)

    def close(self):
        with self._lock:
            if not self.open:
                return
            self.open = False
            viewers = list(self.viewers)
            self.viewers.clear()
        self.link.close()
        self._on_close(self)
        for viewer in viewers:
            viewer.close(1000, "the machine stopped")


class Consoles:
    def __init__(self, fleet, audit):
        self.fleet, self.audit = fleet, audit
        self._open, self._lock = {}, threading.Lock()

    def _forget(self, console):
        with self._lock:
            if self._open.get(console.name) is console:
                del self._open[console.name]

    def get(self, name, path):
        with self._lock:
            console = self._open.get(name)
            if console and console.open:
                return console
            try:
                self._open[name] = Console(name, path, self._forget)
            except OSError:
                raise VMError(f"{name} has no console now; is it running?") from None
            return self._open[name]

    def of_guest(self, vm_id):
        manager = self.fleet.get(vm_id)
        if manager.status().get("status") not in ("running", "paused"):
            raise VMError(f"{vm_id} is not running")
        return self.get(f"vm:{vm_id}", manager.agent_dir / "console.sock")

    def refresh(self, running):
        """Attach to new guests at once, so that their first lines are kept."""
        for vm_id in running:
            if f"vm:{vm_id}" not in self._open:
                try:
                    self.of_guest(vm_id)
                except (VMError, OSError):
                    pass  # started before this version, or stopped meanwhile

    def resize(self, vm_id, rows, columns):
        """Tell the guest how large the window is, through its agent. Full-screen programs then fit."""
        if not (2 <= rows <= 500 and 2 <= columns <= 1000):
            return
        script = f"for t in ttyS0 ttyAMA0 ttyu0; do [ -c /dev/$t ] && stty rows {rows} columns {columns} </dev/$t; done"
        try:
            GuestAgentClient(self.fleet.get(vm_id).agent_dir / "agent.sock", timeout=2).exchange(
                "guest-exec", {"path": "/bin/sh", "arg": ["-c", script]}
            )
        except (GuestAgentError, OSError, VMError):
            pass

    def serve(self, viewer, console, who, types, resize=lambda rows, columns: None):
        """Join one browser to a console until either goes away."""
        self.audit(who, "console_opened", console.name, {"types": types})
        console.join(viewer, who, types)
        started = time.monotonic()
        try:
            while True:
                message = viewer.receive()
                if isinstance(message, str):
                    found = re.fullmatch(r'\{"rows":(\d{1,3}),"columns":(\d{1,4})\}', message)
                    if found and types:
                        resize(int(found[1]), int(found[2]))
                elif types and message:
                    console.type(message)
        except (SocketClosed, OSError):
            pass
        finally:
            console.leave(viewer)
            viewer.close()
            self.audit(who, "console_closed", console.name, {"seconds": round(time.monotonic() - started)})

    def stop(self):
        for console in list(self._open.values()):
            console.close()
