"""Plugins: programs in any language that add job types. They get JSON on standard input and answer with JSON.

A plugin is a folder in ``plugins/`` that only you can write to, with a ``plugin.json``:
``{"name": "greet", "summary": "Say hello", "run": ["./greet.py"], "fields": {"who": "str"}}``.
"""

import json
import os
import re
import subprocess
from pathlib import Path

TYPES = {"str": str, "int": int, "bool": bool, "list": list, "dict": dict}
MAX_ANSWER = 1 << 20


class PluginError(ValueError):
    pass


class Plugins:
    def __init__(self, folder):
        self.folder = Path(folder)

    def _read(self, folder):
        for item in (folder, folder / "plugin.json"):
            info = item.lstat()
            if item.is_symlink() or info.st_uid != os.getuid() or info.st_mode & 0o022:
                raise PluginError(f"{item.name} can be changed by someone else, so it is not used")
        try:
            spec = json.loads((folder / "plugin.json").read_text())
        except (OSError, ValueError) as error:
            raise PluginError(f"plugin.json cannot be read: {error}") from None
        if not isinstance(spec, dict) or not re.fullmatch(r"[a-z][a-z0-9-]{0,30}", str(spec.get("name"))):
            raise PluginError("plugin.json needs a name in lower-case letters, digits and dashes")
        if spec["name"] != folder.name:
            raise PluginError("the folder and the plugin must have the same name")
        run = spec.get("run")
        if not isinstance(run, list) or not run or not all(isinstance(part, str) and part for part in run):
            raise PluginError("run must list the program and its arguments")
        fields = spec.get("fields", {})
        if not isinstance(fields, dict) or not all(kind in TYPES for kind in fields.values()):
            raise PluginError(f"field types are {', '.join(TYPES)}")
        seconds = spec.get("timeout_s", 60)
        if type(seconds) is not int or not 1 <= seconds <= 3600:
            raise PluginError("timeout_s is from 1 to 3600")
        known = {"name": spec["name"], "summary": str(spec.get("summary", ""))[:200], "run": run}
        return {**known, "fields": fields, "timeout_s": seconds, "language": str(spec.get("language", ""))[:40]}

    def list(self):
        found = []
        for folder in sorted(self.folder.glob("*/")) if self.folder.is_dir() else ():
            try:
                found.append({**self._read(folder), "ready": True})
            except (PluginError, OSError) as error:
                found.append({"name": folder.name, "ready": False, "problem": str(error)})
        return {"folder": str(self.folder), "plugins": found}

    def run(self, name, data, check=lambda: None):
        if not re.fullmatch(r"[a-z][a-z0-9-]{0,30}", str(name)) or not (self.folder / name).is_dir():
            raise PluginError(f"there is no plugin called {name}")
        spec = self._read(self.folder / name)
        for field, value in data.items():
            if field not in spec["fields"] or type(value) is not TYPES[spec["fields"][field]]:
                raise PluginError(f"{name} takes {spec['fields'] or 'nothing'}")
        missing = sorted(set(spec["fields"]) - set(data))
        if missing:
            raise PluginError(f"{name} needs {', '.join(missing)}")
        # It sees none of AETHER's settings, so it never holds the operator's token.
        clean = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "LANG": "C.UTF-8", "HOME": str(self.folder / name)}
        try:
            done = subprocess.run(
                spec["run"],
                input=json.dumps(data).encode(),
                capture_output=True,
                timeout=spec["timeout_s"],
                cwd=self.folder / name,
                env=clean,
                start_new_session=True,
            )
        except subprocess.TimeoutExpired:
            raise PluginError(f"{name} did not finish in {spec['timeout_s']} seconds") from None
        except OSError as error:
            raise PluginError(f"{name} could not start: {error}") from None
        check()
        if done.returncode:
            raise PluginError(f"{name} failed: {done.stderr.decode(errors='replace')[-1000:]}")
        if len(done.stdout) > MAX_ANSWER:
            raise PluginError(f"{name} answered with more than {MAX_ANSWER} bytes")
        try:
            return {"plugin": name, "answer": json.loads(done.stdout or b"null")}
        except ValueError:
            raise PluginError(f"{name} did not answer with JSON") from None
