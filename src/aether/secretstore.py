"""Secrets for guests: kept encrypted, handed only to the guests you name, and never written to the ledger."""

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import threading
from pathlib import Path

NAME = re.compile(r"[a-z][a-z0-9_-]{0,62}")
MAX_BYTES = 16384


class SecretError(ValueError):
    pass


def _stream(key, nonce, size):
    blocks = range(-(-size // 32))
    return b"".join(hmac.digest(key, nonce + n.to_bytes(8, "big"), "sha256") for n in blocks)[:size]


def _parts(key, name):
    """One key for hiding and one for checking, different for every secret."""
    return (hmac.digest(key, use + name.encode(), "sha256") for use in (b"hide:", b"check:"))


def seal(key, name, data):
    """HMAC-SHA256 as a counter-mode cipher, then a check over everything (encrypt-then-MAC)."""
    hide, check = _parts(key, name)
    nonce = secrets.token_bytes(24)
    hidden = bytes(a ^ b for a, b in zip(data, _stream(hide, nonce, len(data)), strict=True))
    return nonce + hidden + hmac.digest(check, nonce + hidden, "sha256")


def unseal(key, name, box):
    hide, check = _parts(key, name)
    nonce, hidden, mark = box[:24], box[24:-32], box[-32:]
    if len(box) < 56 or not hmac.compare_digest(mark, hmac.digest(check, nonce + hidden, "sha256")):
        raise SecretError(f"the stored secret {name} was changed, or its key is missing")
    return bytes(a ^ b for a, b in zip(hidden, _stream(hide, nonce, len(hidden)), strict=True))


class SecretStore:
    def __init__(self, folder, ledger):
        self.folder, self.ledger, self._lock = Path(folder), ledger, threading.RLock()
        self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.file, self.key_file = self.folder / "secrets.json", self.folder / "key"

    def _write(self, path, data):
        partial = path.with_suffix(".tmp")
        with os.fdopen(os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as stream:
            stream.write(data)
        os.replace(partial, path)

    def _key(self):
        if not self.key_file.exists():
            if self.file.exists():
                raise SecretError("the key of the secret store is missing")
            self._write(self.key_file, secrets.token_bytes(32))
        return self.key_file.read_bytes()

    def _load(self):
        return json.loads(self.file.read_text()) if self.file.exists() else {}

    def _save(self, items):
        self._write(self.file, (json.dumps(items, indent=2) + "\n").encode())

    def put(self, name, value=None, guests=None):
        """Store a secret, or only change who may read it."""
        if not isinstance(name, str) or not NAME.fullmatch(name):
            raise SecretError("a name is lower-case letters, digits, dashes and underscores")
        if guests is not None and not (isinstance(guests, list) and all(isinstance(item, str) for item in guests)):
            raise SecretError("guests must be a list of names")
        with self._lock:
            items = self._load()
            if value is None and name not in items:
                raise SecretError("a new secret needs a value")
            item = items.setdefault(name, {"guests": [], "version": 0})
            if value is not None:
                if not isinstance(value, str) or not 0 < len(value.encode()) <= MAX_BYTES:
                    raise SecretError(f"a secret is up to {MAX_BYTES} bytes of text")
                item["box"] = base64.b64encode(seal(self._key(), name, value.encode())).decode()
                item["version"] += 1
            if guests is not None:
                item["guests"] = sorted(set(guests))
            self._save(items)
        details = {"version": item["version"], "guests": item["guests"]}
        self.ledger.append("authenticated_operator", "secret_stored", f"secret:{name}", details)
        return {"name": name, **details}

    def list(self):
        """Never includes a value."""
        found = [{"name": n, "version": i["version"], "guests": i["guests"]} for n, i in self._load().items()]
        return {"secrets": sorted(found, key=lambda item: item["name"])}

    def delete(self, name):
        with self._lock:
            items = self._load()
            if items.pop(name, None) is None:
                raise SecretError("there is no such secret")
            self._save(items)
        self.ledger.append("authenticated_operator", "secret_deleted", f"secret:{name}", {})
        return {"deleted": name}

    def give(self, guest, name):
        """The value, for a guest that may have it. Every reading is recorded."""
        item = self._load().get(name)
        if item is None or guest not in item["guests"]:
            self.ledger.append("secret_store", "secret_refused", f"guest:{guest}", {"secret": str(name)[:64]})
            raise SecretError("this guest may not read that secret")
        value = unseal(self._key(), name, base64.b64decode(item["box"])).decode()
        self.ledger.append(
            "secret_store", "secret_read", f"guest:{guest}", {"secret": name, "version": item["version"]}
        )
        return value

    def rotate(self):
        """Encrypt everything again with a new key."""
        with self._lock:
            items, old, new = self._load(), self._key(), secrets.token_bytes(32)
            for name, item in items.items():
                value = unseal(old, name, base64.b64decode(item["box"]))
                item["box"] = base64.b64encode(seal(new, name, value)).decode()
            # The new key waits beside the old one until the new file is in place, so a crash loses nothing.
            self._write(self.folder / "key.next", new)
            self._write(self.folder / "secrets.next", (json.dumps(items, indent=2) + "\n").encode())
            self._finish_rotation()
        self.ledger.append("authenticated_operator", "secret_key_rotated", "secrets", {"secrets": len(items)})
        return {"rotated": len(items), "key": hashlib.sha256(new).hexdigest()[:12]}

    def _finish_rotation(self):
        box, key = self.folder / "secrets.next", self.folder / "key.next"
        if box.exists() and key.exists():
            os.replace(box, self.file)
        if key.exists() and not box.exists():
            os.replace(key, self.key_file)

    def recover(self):
        """Finish or forget a key change that a crash interrupted."""
        with self._lock:
            if (self.folder / "secrets.next").exists():
                self._finish_rotation()
            elif (self.folder / "key.next").exists():
                key = (self.folder / "key.next").read_bytes()
                try:
                    for name, item in self._load().items():
                        unseal(key, name, base64.b64decode(item["box"]))
                    self._finish_rotation()
                except SecretError:
                    (self.folder / "key.next").unlink()
