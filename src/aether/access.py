"""Who may do what: accounts with roles, keys for programs, and guest links that open only what you choose.

Roles build on each other: a viewer looks, an operator also runs machines, an admin also manages people and settings.
A guest link is none of these. It names machines or tools, what may be done with each, and when it ends.
"""

import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import threading
import time
from contextvars import ContextVar
from pathlib import Path
from typing import NamedTuple

ROLES = ("viewer", "operator", "admin")
IDLE_S, LONGEST_S = 12 * 3600, 7 * 86400
RIGHTS = {
    "vm": {
        "watch": "See its console and screen",
        "use": "Type and click in it",
        "power": "Start, pause and stop it",
        "copy": "Save it, copy it and rewind it",
    },
    "lab": {"watch": "See it run", "use": "Type in it", "power": "Start and stop it"},
    "studio": {"use": "Write and run code in one machine"},
    "ai": {"use": "Talk to the local model"},
}
current = ContextVar("person", default=None)  # who the running request belongs to
SCHEMA = """
CREATE TABLE IF NOT EXISTS people(name TEXT PRIMARY KEY, role TEXT, salt BLOB, password BLOB, created REAL,
    disabled INTEGER DEFAULT 0, seen REAL);
CREATE TABLE IF NOT EXISTS sessions(token BLOB PRIMARY KEY, name TEXT, role TEXT, link TEXT, created REAL, seen REAL,
    device TEXT);
CREATE TABLE IF NOT EXISTS keys(id TEXT PRIMARY KEY, token BLOB UNIQUE, name TEXT, label TEXT, role TEXT, created REAL,
    ends REAL, seen REAL);
CREATE TABLE IF NOT EXISTS links(id TEXT PRIMARY KEY, token BLOB UNIQUE, label TEXT, items TEXT, created REAL,
    ends REAL, people INTEGER, made_by TEXT, revoked INTEGER DEFAULT 0);
"""


def named(actor):
    """Replace the general word for whoever is in charge by the person who is signed in."""
    person = current.get()
    if person is None or actor != "authenticated_operator":
        return actor
    return f"{'guest' if person.role == 'guest' else 'person'}:{person.name}"


class AccessError(ValueError):
    status = 400


class Refused(AccessError):
    status = 403


class NotSignedIn(AccessError):
    status = 401


class Person(NamedTuple):
    name: str
    role: str  # viewer, operator, admin, guest or agent
    items: tuple = ()
    link: str = ""

    def can(self, role):
        return self.role in ROLES and ROLES.index(self.role) >= ROLES.index(role)

    def may(self, kind, name, right):
        """Whether this person has one right on one thing."""
        if self.role != "guest":
            return self.can("viewer" if right == "watch" else "operator")
        return any(i["kind"] == kind and i.get("id", "") in (name, "") and right in i["rights"] for i in self.items)


def _mark(token):
    return hashlib.sha256(token.encode()).digest()


def _hash(password, salt):
    return hashlib.scrypt(password.encode(), salt=salt, n=2**15, r=8, p=1, maxmem=64 << 20)


def _check_password(password):
    if not isinstance(password, str) or not 10 <= len(password) <= 256:
        raise AccessError("a password has at least 10 characters")


def check_items(items):
    if not isinstance(items, list) or not 1 <= len(items) <= 32:
        raise AccessError("choose at least one machine or tool to share")
    checked = []
    for item in items:
        kind, rights = item.get("kind"), item.get("rights")
        if kind not in RIGHTS or not isinstance(rights, list) or not rights or not set(rights) <= set(RIGHTS[kind]):
            raise AccessError(f"choose what guests may do: {json.dumps({k: list(v) for k, v in RIGHTS.items()})}")
        name = item.get("id", "")
        if kind != "ai" and not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,62}", str(name)):
            raise AccessError("name the machine or tool to share")
        checked.append(
            {
                "kind": kind,
                "id": "" if kind == "ai" else name,
                "rights": sorted(set(rights) | {"watch"} & set(RIGHTS[kind])),
            }
        )
    return checked


class Access:
    def __init__(self, path, audit=lambda *_: None, clock=time.time):
        self.path, self.audit, self.clock = Path(path), audit, clock
        self._lock, self._wrong = threading.RLock(), {}
        with self._db() as db:
            db.executescript(SCHEMA)
        self.path.chmod(0o600)

    def _db(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        return db

    def _all(self, query, *values):
        db = self._db()
        try:
            return [dict(row) for row in db.execute(query, values)]
        finally:
            db.close()

    def _do(self, query, *values):
        db = self._db()
        try:
            with db:
                return db.execute(query, values).rowcount
        finally:
            db.close()

    # --- first use ----------------------------------------------------------

    @property
    def ready(self):
        """Whether anyone has an account. Until then this is a private system on one computer."""
        return bool(self._all("SELECT 1 FROM people LIMIT 1"))

    @property
    def code_file(self):
        return self.path.with_name("setup-code")

    def setup_code(self):
        """A code that only someone who can read AETHER's own folder knows. It makes the first account."""
        if self.ready:
            return None
        if not self.code_file.exists():
            with os.fdopen(os.open(self.code_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as stream:
                stream.write(secrets.token_urlsafe(18))
        return self.code_file.read_text()

    def set_up(self, code, name, password, device=""):
        expected = self.setup_code()
        if expected is None or not hmac.compare_digest(str(code).encode(), expected.encode()):
            raise Refused("that set-up code is not right")
        self.add(name, "admin", password)
        self.code_file.unlink(missing_ok=True)
        return self.sign_in(name, password, device)

    # --- people -------------------------------------------------------------

    def people(self):
        rows = self._all("SELECT name, role, created, disabled, seen FROM people ORDER BY name")
        return {"people": [{**row, "disabled": bool(row["disabled"])} for row in rows]}

    def add(self, name, role, password):
        if not re.fullmatch(r"[a-z][a-z0-9._-]{1,31}", str(name)):
            raise AccessError("a name is 2 to 32 lower-case letters, digits, dots and dashes")
        if role not in ROLES:
            raise AccessError(f"a role is one of {', '.join(ROLES)}")
        _check_password(password)
        salt = secrets.token_bytes(16)
        try:
            self._do(
                "INSERT INTO people(name, role, salt, password, created) VALUES (?,?,?,?,?)",
                *(name, role, salt, _hash(password, salt), self.clock()),
            )
        except sqlite3.IntegrityError:
            raise AccessError("that name is taken") from None
        self.audit("authenticated_operator", "person_added", f"person:{name}", {"role": role})
        return {"name": name, "role": role}

    def _last_admin(self, name):
        others = self._all("SELECT 1 FROM people WHERE role='admin' AND disabled=0 AND name<>?", name)
        return not others

    def change(self, name, role=None, password=None, disabled=None):
        if not self._all("SELECT 1 FROM people WHERE name=?", name):
            raise AccessError("there is no such person")
        with self._lock:
            if (role not in (None, "admin") or disabled) and self._last_admin(name):
                raise AccessError("this is the last admin; make someone else an admin first")
            if role is not None:
                if role not in ROLES:
                    raise AccessError(f"a role is one of {', '.join(ROLES)}")
                self._do("UPDATE people SET role=? WHERE name=?", role, name)
            if password is not None:
                _check_password(password)
                salt = secrets.token_bytes(16)
                self._do("UPDATE people SET salt=?, password=? WHERE name=?", salt, _hash(password, salt), name)
            if disabled is not None:
                self._do("UPDATE people SET disabled=? WHERE name=?", int(bool(disabled)), name)
            self._do("DELETE FROM sessions WHERE name=? AND role<>'guest'", name)  # they sign in again
            if disabled:
                self._do("DELETE FROM keys WHERE name=?", name)
        changed = {"role": role, "password": password is not None, "disabled": disabled}
        self.audit("authenticated_operator", "person_changed", f"person:{name}", changed)
        return {"name": name, "changed": True}

    def remove(self, name, confirmation):
        if confirmation != f"REMOVE:{name}":
            raise AccessError(f"confirm with REMOVE:{name}")
        if self._last_admin(name):
            raise AccessError("this is the last admin; make someone else an admin first")
        for table in ("sessions", "keys", "people"):
            self._do(f"DELETE FROM {table} WHERE name=?", name)
        self.audit("authenticated_operator", "person_removed", f"person:{name}", {})
        return {"removed": name}

    # --- signing in ---------------------------------------------------------

    def _slow_down(self, key):
        count, last = self._wrong.get(key, (0, 0.0))
        wait = last + min(900, 2 ** max(0, count - 4)) - self.clock() if count >= 5 else 0
        if wait > 0:
            raise Refused(f"too many wrong tries; wait {int(wait) + 1} seconds")

    def _failed(self, key):
        with self._lock:
            if len(self._wrong) > 10000:
                self._wrong.clear()
            self._wrong[key] = (self._wrong.get(key, (0, 0))[0] + 1, self.clock())

    def _session(self, name, role, link, device):
        token = secrets.token_urlsafe(32)
        now = self.clock()
        row = (_mark(token), name, role, link, now, now, str(device)[:200])
        self._do("INSERT INTO sessions VALUES (?,?,?,?,?,?,?)", *row)
        return token

    def sign_in(self, name, password, device="", address=""):
        key = (str(name)[:64], address)
        self._slow_down(key)
        found = self._all("SELECT * FROM people WHERE name=? AND disabled=0", str(name))
        salt = found[0]["salt"] if found else b"\0" * 16
        right = hmac.compare_digest(_hash(str(password)[:256], salt), found[0]["password"] if found else b"\0" * 64)
        if not found or not right:
            self._failed(key)
            self.audit("access", "sign_in_refused", f"person:{str(name)[:64]}", {"address": address})
            raise NotSignedIn("the name or password is wrong")
        self._wrong.pop(key, None)
        self._do("UPDATE people SET seen=? WHERE name=?", self.clock(), name)
        self.audit(f"person:{name}", "signed_in", f"person:{name}", {"address": address})
        return self._session(name, found[0]["role"], "", device)

    def person(self, token):
        """Who a session token belongs to, or ``None``."""
        found = self._all("SELECT * FROM sessions WHERE token=?", _mark(token)) if token else []
        if not found:
            return None
        row, now = found[0], self.clock()
        if now - row["seen"] > IDLE_S or now - row["created"] > LONGEST_S:
            self.sign_out(token)
            return None
        if row["link"]:
            link = self._link(row["link"])
            if link is None:
                return None
            person = Person(row["name"], "guest", tuple(link["items"]), row["link"])
        else:
            person = Person(row["name"], row["role"])
        if now - row["seen"] > 60:
            self._do("UPDATE sessions SET seen=? WHERE token=?", now, _mark(token))
        return person

    def sign_out(self, token):
        self._do("DELETE FROM sessions WHERE token=?", _mark(token))

    def sessions(self):
        rows = self._all("SELECT rowid AS id, name, role, link, created, seen, device FROM sessions ORDER BY seen DESC")
        return {"sessions": [row for row in rows if self.clock() - row["seen"] < IDLE_S]}

    def end_session(self, number):
        if not self._do("DELETE FROM sessions WHERE rowid=?", number):
            raise AccessError("that session has already ended")
        self.audit("authenticated_operator", "session_ended", "session", {"id": number})
        return {"ended": number}

    # --- keys for programs --------------------------------------------------

    def add_key(self, person, label, role, days=90):
        if role not in ROLES or not person.can(role):
            raise Refused("a key cannot do more than you can")
        if not isinstance(label, str) or not 1 <= len(label) <= 60 or type(days) is not int or not 1 <= days <= 730:
            raise AccessError("a key needs a label and lasts 1 to 730 days")
        key, token = secrets.token_hex(4), "aek_" + secrets.token_urlsafe(32)
        now = self.clock()
        row = (key, _mark(token), person.name, label, role, now, now + days * 86400, None)
        self._do("INSERT INTO keys VALUES (?,?,?,?,?,?,?,?)", *row)
        self.audit("authenticated_operator", "key_added", f"key:{key}", {"label": label, "role": role})
        return {"id": key, "key": token, "role": role, "ends": now + days * 86400}

    def keys(self):
        return {"keys": self._all("SELECT id, name, label, role, created, ends, seen FROM keys ORDER BY created DESC")}

    def remove_key(self, key):
        if not self._do("DELETE FROM keys WHERE id=?", str(key)):
            raise AccessError("there is no such key")
        self.audit("authenticated_operator", "key_removed", f"key:{key}", {})
        return {"removed": key}

    def key_person(self, token):
        found = self._all("SELECT * FROM keys WHERE token=? AND ends>?", _mark(token), self.clock())
        if not found:
            return None
        owner = self._all("SELECT role FROM people WHERE name=? AND disabled=0", found[0]["name"])
        if not owner and found[0]["name"] != "operator":
            return None
        self._do("UPDATE keys SET seen=? WHERE id=?", self.clock(), found[0]["id"])
        role = found[0]["role"]
        if owner and ROLES.index(owner[0]["role"]) < ROLES.index(role):
            role = owner[0]["role"]
        return Person(found[0]["name"], role)

    # --- guest links --------------------------------------------------------

    def add_link(self, label, items, hours=24, people=5, made_by=""):
        if not isinstance(label, str) or not 1 <= len(label) <= 80:
            raise AccessError("give the link a short name")
        if (
            type(hours) not in (int, float)
            or not 0 < hours <= 24 * 90
            or type(people) is not int
            or not 1 <= people <= 100
        ):
            raise AccessError("a link lasts up to 90 days and serves 1 to 100 people")
        items = check_items(items)
        link, token, now = secrets.token_hex(4), secrets.token_urlsafe(24), self.clock()
        row = (link, _mark(token), label, json.dumps(items), now, now + hours * 3600, people, made_by, 0)
        self._do("INSERT INTO links VALUES (?,?,?,?,?,?,?,?,?)", *row)
        self.audit("authenticated_operator", "guest_link_added", f"link:{link}", {"label": label, "items": items})
        return {"id": link, "token": token, "ends": now + hours * 3600, "items": items}

    def _link(self, link):
        found = self._all("SELECT * FROM links WHERE id=? AND revoked=0 AND ends>?", link, self.clock())
        return {**found[0], "items": json.loads(found[0]["items"])} if found else None

    def links(self):
        rows = self._all(
            "SELECT id, label, items, created, ends, people, made_by, revoked FROM links ORDER BY created DESC"
        )
        joined = {}
        for row in self.sessions()["sessions"]:
            joined.setdefault(row["link"], []).append(row["name"])
        return {
            "links": [
                {
                    **r,
                    "items": json.loads(r["items"]),
                    "joined": joined.get(r["id"], []),
                    "open": bool(not r["revoked"] and r["ends"] > self.clock()),
                }
                for r in rows
            ],
            "rights": RIGHTS,
        }

    def revoke(self, link):
        if not self._do("UPDATE links SET revoked=1 WHERE id=?", str(link)):
            raise AccessError("there is no such link")
        self._do("DELETE FROM sessions WHERE link=?", str(link))
        self.audit("authenticated_operator", "guest_link_closed", f"link:{link}", {})
        return {"closed": link}

    def join(self, token, name, device="", address=""):
        self._slow_down(("link", address))
        found = self._all("SELECT id FROM links WHERE token=?", _mark(str(token)))
        link = self._link(found[0]["id"]) if found else None
        if link is None:
            self._failed(("link", address))
            raise NotSignedIn("this link has ended or was never made")
        name = " ".join(str(name).split())[:40]
        if not re.fullmatch(r"[\w .'-]{1,40}", name):
            raise AccessError("say who you are, in letters")
        with self._lock:
            seated = self._all("SELECT 1 FROM sessions WHERE link=? AND seen>?", link["id"], self.clock() - IDLE_S)
            if len(seated) >= link["people"]:
                raise Refused("everyone this link was made for has already joined")
            session = self._session(name, "guest", link["id"], device)
        self.audit(f"guest:{name}", "guest_joined", f"link:{link['id']}", {"address": address})
        return session
