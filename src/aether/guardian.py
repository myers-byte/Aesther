"""Guests that heal themselves.

A guarded guest is checkpointed at intervals while it is healthy. If its kernel crashes, or its
agent stops answering, it is rewound to the last healthy moment without a reboot. The broken
state is kept as a checkpoint, so the crash can be opened and studied afterwards.

If the same moment fails again soon after, the next older one is used. When none is left, the
guest is left alone and the problem is reported, because repeating would hide it.
"""

import json
import re
import threading
import time

from .timelines import TimelineError, _write_json
from .vm import VMError
from .vmfleet import VMFleetError

LIMITS = {"every_s": (30, 86400, 300), "keep": (1, 8, 3), "hang_after_s": (15, 3600, 60)}
SOON_S = 60  # a failure this soon after healing means the checkpoint itself is bad
MAX_EVENTS = 50


class Guardian:
    def __init__(self, timelines, audit=lambda *_: None, clock=time.time):
        self.timelines, self.audit, self.clock = timelines, audit, clock
        self.file = timelines.root / "guardian.json"
        self._lock, self._stop = threading.Lock(), threading.Event()
        self._thread = None
        self._silent = {}

    def _state(self):
        try:
            return json.loads(self.file.read_text())
        except FileNotFoundError:
            return {}

    def _save(self, vm_id, changes):
        with self._lock:
            state = self._state()
            if vm_id in state:
                state[vm_id].update(changes)
                _write_json(self.file, state)

    def overview(self):
        return {"guests": self._state()}

    def guard(self, vm_id, options):
        """Start or change the guarding of one guest."""
        unknown = set(options) - set(LIMITS)
        if unknown:
            raise TimelineError("unknown setting: " + ", ".join(sorted(unknown)))
        chosen = {}
        for name, (low, high, usual) in LIMITS.items():
            chosen[name] = options.get(name, usual)
            if type(chosen[name]) is not int or not low <= chosen[name] <= high:
                raise TimelineError(f"{name} must be a whole number from {low} to {high}")
        if self.timelines.is_branch(vm_id):
            raise TimelineError("guard the original guest, not a branch")
        self.timelines.fleet.get(vm_id)
        with self._lock:
            state = self._state()
            before = state.get(vm_id, {"events": [], "healed": 0})
            state[vm_id] = {**before, **chosen, "status": "watching", "bad": [], "last_heal": 0, "last_save": 0}
            _write_json(self.file, state)
        return {"id": vm_id, **chosen}

    def release(self, vm_id):
        with self._lock:
            state = self._state()
            if state.pop(vm_id, None) is None:
                raise TimelineError("that guest is not guarded")
            _write_json(self.file, state)
        return {"id": vm_id, "guarded": False}

    # --- watching ------------------------------------------------------------

    def _condition(self, vm_id, settings):
        """``healthy``, ``crashed``, ``hung``, ``quiet`` (not answering yet) or ``away`` (stopped or paused by someone)."""
        manager = self.timelines.fleet.get(vm_id)
        if manager.status().get("status") != "running":
            return "away"
        seen = manager._qmp("query-status")["status"]
        if seen in ("guest-panicked", "internal-error", "io-error"):
            return "crashed"
        if seen != "running":
            return "away"
        if manager.guest_agent("guest-ping")["available"]:
            self._silent.pop(vm_id, None)
            return "healthy"
        if not self._moments(vm_id):
            return "quiet"  # it has not finished starting, or has no agent
        since = self._silent.setdefault(vm_id, self.clock())
        return "hung" if self.clock() - since >= settings["hang_after_s"] else "quiet"

    def _moments(self, vm_id):
        """This guest's healthy checkpoints, newest first."""
        pattern = re.compile(rf"guard-{re.escape(vm_id)}-\d+")
        return sorted((name for name in self.timelines._names() if pattern.fullmatch(name)), reverse=True)

    def _event(self, vm_id, text, **changes):
        events = [*self._state().get(vm_id, {}).get("events", []), {"at": self.clock(), "what": text}]
        self._save(vm_id, {"events": events[-MAX_EVENTS:], **changes})
        self.audit("guardian", "guest_guard", vm_id, {"what": text})

    def tick(self):
        """Look at every guarded guest once."""
        for vm_id, settings in self._state().items():
            if settings["status"] != "watching":
                continue
            try:
                condition = self._condition(vm_id, settings)
                if condition in ("crashed", "hung"):
                    self._heal(vm_id, settings, condition)
                elif condition == "healthy" and self.clock() - settings["last_save"] >= settings["every_s"]:
                    self._remember(vm_id, settings)
            except (VMError, VMFleetError, OSError) as error:
                if settings.get("problem") != str(error):
                    self._event(vm_id, f"could not guard this guest: {error}", problem=str(error))

    def _remember(self, vm_id, settings):
        name = f"guard-{vm_id}-{int(self.clock())}"
        self.timelines.checkpoint(vm_id, name)
        self._save(vm_id, {"last_save": self.clock(), "problem": None})
        for old in self._moments(vm_id)[settings["keep"] :]:
            try:
                self.timelines.delete_checkpoint(old, "DELETE:" + old)
            except TimelineError:
                pass  # still under a guest's disk; tried again next time

    def _heal(self, vm_id, settings, condition):
        now = self.clock()
        # Failing again at once means the moment we went back to was already doomed.
        bad = list(settings["bad"]) if now - settings["last_heal"] < SOON_S + settings["hang_after_s"] else []
        if bad or now - settings["last_heal"] < SOON_S + settings["hang_after_s"]:
            bad = sorted({*bad, *([settings["healed_to"]] if settings.get("healed_to") else [])})
        choice = next((name for name in self._moments(vm_id) if name not in bad), None)
        if choice is None:
            return self._event(vm_id, f"{condition}, and no healthy moment is left to go back to", status="gave up")
        kept = f"crash-{vm_id}-{int(now)}"[:48]
        self.timelines.heal(vm_id, choice, kept)
        self._silent.pop(vm_id, None)
        self._event(
            vm_id,
            f"{condition}; went back to {choice}. The broken state is in {kept}",
            bad=bad,
            healed=settings["healed"] + 1,
            healed_to=choice,
            last_heal=self.clock(),
            last_save=self.clock(),  # stay healthy for a while before trusting this moment
        )

    def start(self, seconds=5):
        def loop():
            while not self._stop.wait(seconds):
                try:
                    self.tick()
                except Exception as error:  # guarding must outlive any single surprise
                    print(f"aether-guardian: {type(error).__name__}: {error}", flush=True)

        self._thread = threading.Thread(target=loop, name="guardian", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=30)
