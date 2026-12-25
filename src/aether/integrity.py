"""Notice when AETHER's own files change without a new version being installed."""

import hashlib
import json
import os
from pathlib import Path

from . import __version__
from .config import ROOT

PARTS = ("src/aether", "ui", "scripts")


def fingerprint(root=ROOT):
    whole, files = hashlib.sha256(), {}
    for part in PARTS:
        for path in sorted((Path(root) / part).rglob("*")):
            if path.is_file() and "__pycache__" not in path.parts:
                name = str(path.relative_to(root))
                files[name] = hashlib.sha256(path.read_bytes()).hexdigest()
                whole.update(f"{name}\0{files[name]}\n".encode())
    return whole.hexdigest(), files


class Integrity:
    """The first look at each version is kept in the signed ledger; later looks are compared with it."""

    def __init__(self, path, ledger, root=ROOT, version=__version__):
        self.path, self.ledger, self.root, self.version = Path(path), ledger, Path(root), version
        self.changed, self._ticks = [], 0

    def look(self, accept=False):
        if (self.root / ".git").exists():  # a developer's own copy, which is meant to change
            return self.status()
        digest, files = fingerprint(self.root)
        try:
            kept = json.loads(self.path.read_text())
        except (OSError, ValueError):
            kept = {}
        if accept or kept.get("version") != self.version:
            partial = self.path.with_suffix(".tmp")
            partial.write_text(json.dumps({"version": self.version, "digest": digest, "files": files}))
            os.replace(partial, self.path)
            details = {"version": self.version, "digest": digest}
            self.ledger.append("integrity", "files_recorded", "aether", details)
            kept = {"digest": digest, "files": files}
        else:
            recorded = self.ledger.entries(event="files_recorded", limit=5000)
            if not recorded or recorded[-1]["details"]["digest"] != kept["digest"]:
                self.changed = ["the record itself"]
                return self.status()
        self.changed = sorted(n for n in {*files, *kept["files"]} if files.get(n) != kept["files"].get(n))
        return self.status()

    def status(self):
        return {"version": self.version, "changed": self.changed[:50], "ok": not self.changed}

    def refresh(self, _running=None):
        self._ticks += 1
        if self._ticks % 120 == 1:  # every ten minutes
            self.look()

    def problems(self):
        return [("aether", ", ".join(self.changed[:5]))] if self.changed else []
