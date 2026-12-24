"""An append-only, signed history of everything that changes a guest.

Entries are leaves of a Merkle tree, as in Certificate Transparency (RFC 6962). One signed line, the tree head,
commits to every entry before it. Keep a head somewhere else, and any later change to history can be proved.
The audit trail, guest history, lineage, policies and usage records all live here.
"""

import base64
import hashlib
import json
import re
import shutil
import sqlite3
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from .access import named

GUEST = r"[a-z][a-z0-9-]{0,30}"
ALGORITHMS = ("ED25519", "ML-DSA-65")  # the second resists quantum computers; it needs OpenSSL 3.5
EMPTY = hashlib.sha256(b"").digest()


class LedgerError(RuntimeError):
    status = 503


def leaf_hash(data):
    return hashlib.sha256(b"\0" + data).digest()


def node_hash(left, right):
    return hashlib.sha256(b"\1" + left + right).digest()


def _split(count):
    """The largest power of two below ``count``."""
    return 1 << (count - 1).bit_length() - 1


def root_of(leaves):
    if not leaves:
        return EMPTY
    if len(leaves) == 1:
        return leaves[0]
    at = _split(len(leaves))
    return node_hash(root_of(leaves[:at]), root_of(leaves[at:]))


def inclusion_proof(leaves, index):
    if len(leaves) == 1:
        return []
    at = _split(len(leaves))
    if index < at:
        return [*inclusion_proof(leaves[:at], index), root_of(leaves[at:])]
    return [*inclusion_proof(leaves[at:], index - at), root_of(leaves[:at])]


def verify_inclusion(leaf, index, size, proof, root):
    if not 0 <= index < size:
        return False
    position, last, value = index, size - 1, leaf
    for item in proof:
        if last == 0:
            return False
        if position & 1 or position == last:
            value = node_hash(item, value)
            while not position & 1 and position:
                position, last = position >> 1, last >> 1
        else:
            value = node_hash(value, item)
        position, last = position >> 1, last >> 1
    return last == 0 and value == root


def consistency_proof(leaves, old_size):
    def walk(size, part, whole):
        if size == len(part):
            return [] if whole else [root_of(part)]
        at = _split(len(part))
        if size <= at:
            return [*walk(size, part[:at], whole), root_of(part[at:])]
        return [*walk(size - at, part[at:], False), root_of(part[:at])]

    return walk(old_size, leaves, True) if 0 < old_size < len(leaves) else []


def verify_consistency(old_size, new_size, old_root, new_root, proof):
    """Whether the newer tree only adds to the older one."""
    if old_size == new_size:
        return old_root == new_root and not proof
    if not 0 <= old_size < new_size:
        return False
    if old_size == 0:
        return not proof
    path = list(proof)
    if old_size & (old_size - 1) == 0:
        path.insert(0, old_root)
    if not path:
        return False
    position, last = old_size - 1, new_size - 1
    while position & 1:
        position, last = position >> 1, last >> 1
    old = new = path[0]
    for item in path[1:]:
        if last == 0:
            return False
        if position & 1 or position == last:
            old, new = node_hash(item, old), node_hash(item, new)
            while not position & 1 and position:
                position, last = position >> 1, last >> 1
        else:
            new = node_hash(new, item)
        position, last = position >> 1, last >> 1
    return last == 0 and old == old_root and new == new_root


# --- signatures ---------------------------------------------------------------


def _openssl(*arguments, data=None):
    done = subprocess.run(["openssl", *arguments], input=data, capture_output=True, timeout=30)
    if done.returncode:
        raise LedgerError("openssl: " + done.stderr.decode(errors="replace").strip()[-200:])
    return done.stdout


def verify_signature(public_pem, message, signature):
    with tempfile.TemporaryDirectory() as folder:
        folder = Path(folder)
        for name, content in (("key", public_pem.encode()), ("message", message), ("signature", signature)):
            (folder / name).write_bytes(content)
        try:
            _openssl(
                *("pkeyutl", "-verify", "-pubin", "-inkey", str(folder / "key"), "-rawin"),
                *("-in", str(folder / "message"), "-sigfile", str(folder / "signature")),
            )
        except LedgerError:
            return False
    return True


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def check_head(signed, public_keys=None):
    """Return the head if every signature is right. ``public_keys`` pins the keys you already trust."""
    head = signed["head"]
    if not signed["signatures"]:
        raise ValueError("the head is not signed")
    for item in signed["signatures"]:
        if public_keys is not None and item["public_key"] not in public_keys:
            raise ValueError(f"the {item['algorithm']} key is not one you trust")
        if not verify_signature(item["public_key"], canonical(head), base64.b64decode(item["signature"])):
            raise ValueError(f"the {item['algorithm']} signature is wrong")
    if public_keys is not None and {item["public_key"] for item in signed["signatures"]} != set(public_keys):
        raise ValueError("a signature you expect is missing")
    return head


# --- the ledger -----------------------------------------------------------------


def guest_of(subject, details):
    """The guest an entry is about, or an empty string."""
    match = re.match(rf"/api/vms/({GUEST})/", subject) or re.fullmatch(rf"guest:({GUEST})", subject)
    if match:
        return match[1]
    if subject.startswith("/api/vm/"):
        return "default"
    result = details.get("result") if isinstance(details.get("result"), dict) else details
    named = result.get("id")
    return named if isinstance(named, str) and re.fullmatch(GUEST, named) else ""


class Ledger:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        with self._db() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute(
                """CREATE TABLE IF NOT EXISTS entries(
                    seq INTEGER PRIMARY KEY, guest TEXT NOT NULL, event TEXT NOT NULL, body BLOB NOT NULL,
                    leaf BLOB NOT NULL)"""
            )
            db.execute("CREATE INDEX IF NOT EXISTS by_guest ON entries(guest, seq)")
            db.execute("CREATE TABLE IF NOT EXISTS peaks(size INTEGER PRIMARY KEY, hash BLOB NOT NULL)")

    def _db(self):
        db = sqlite3.connect(self.path, timeout=15, isolation_level=None)
        db.execute("PRAGMA synchronous=FULL")
        return db

    def append(self, actor, event, subject, details=None):
        actor, details = named(actor), details or {}
        with self._lock:
            db = self._db()
            try:
                db.execute("BEGIN IMMEDIATE")
                seq = db.execute("SELECT COALESCE(MAX(seq) + 1, 0) FROM entries").fetchone()[0]
                entry = {"seq": seq, "at": round(time.time(), 3), "actor": str(actor), "event": str(event)}
                entry |= {"subject": str(subject), "details": details}
                body = canonical(json.loads(json.dumps(entry, default=str)))
                leaf = leaf_hash(body)
                db.execute(
                    "INSERT INTO entries VALUES(?,?,?,?,?)",
                    (seq, guest_of(str(subject), details), str(event), body, leaf),
                )
                # Complete subtrees, so the root costs a few hashes however long the history is.
                size, value = 1, leaf
                while seq & size:
                    left = db.execute("SELECT hash FROM peaks WHERE size=?", (size,)).fetchone()[0]
                    db.execute("DELETE FROM peaks WHERE size=?", (size,))
                    value, size = node_hash(left, value), size * 2
                db.execute("INSERT INTO peaks VALUES(?,?)", (size, value))
                db.execute("COMMIT")
            except BaseException as error:
                if db.in_transaction:
                    db.execute("ROLLBACK")
                if isinstance(error, sqlite3.Error | TypeError):  # a missing peak is None, which cannot be subscripted
                    raise LedgerError(
                        f"the ledger is damaged, so nothing can be recorded; restore a backup ({error})"
                    ) from error
                raise
            finally:
                db.close()
        return seq

    def head(self):
        with self._db() as db:
            db.execute("BEGIN")
            size = db.execute("SELECT COUNT(*) FROM entries").fetchone()[0]
            peaks = [row[0] for row in db.execute("SELECT hash FROM peaks ORDER BY size")]
        root = peaks[0] if peaks else EMPTY
        for peak in peaks[1:]:
            root = node_hash(peak, root)
        return {"size": size, "root": root.hex()}

    def _keys(self):
        """This ledger's private keys, created once. Signing fails rather than quietly dropping one."""
        if not shutil.which("openssl"):
            raise LedgerError("openssl is not installed")
        found = {}
        for name in ALGORITHMS:
            key = self.path.with_name(f"ledger-{name.lower()}.pem")
            if not key.exists():
                with tempfile.TemporaryDirectory(dir=self.path.parent) as folder:
                    fresh = Path(folder) / "key"
                    try:
                        _openssl("genpkey", "-algorithm", name, "-out", str(fresh))
                    except LedgerError:
                        if name == ALGORITHMS[0]:
                            raise
                        continue  # this OpenSSL is too old for it
                    fresh.chmod(0o600)
                    fresh.replace(key)
            found[name] = key
        return found

    def public_keys(self):
        return {name: _openssl("pkey", "-in", str(key), "-pubout").decode() for name, key in self._keys().items()}

    def _retired(self):
        path = self.path.with_name("ledger-retired-keys.json")
        return json.loads(path.read_text()) if path.exists() else []

    def rotate_keys(self):
        """Start signing with new keys. The old ones sign the change, so heads you kept can still be checked."""
        old = self.public_keys()
        keys = self._keys()
        with tempfile.TemporaryDirectory(dir=self.path.parent) as folder:
            fresh = {}
            for name in keys:
                fresh[name] = Path(folder) / name
                _openssl("genpkey", "-algorithm", name, "-out", str(fresh[name]))
                fresh[name].chmod(0o600)
            new = {name: _openssl("pkey", "-in", str(key), "-pubout").decode() for name, key in fresh.items()}
            message = Path(folder) / "message"
            message.write_bytes(canonical(new))
            signed = {
                name: base64.b64encode(
                    _openssl("pkeyutl", "-sign", "-inkey", str(key), "-rawin", "-in", str(message))
                ).decode()
                for name, key in keys.items()
            }
            self.append("ledger", "ledger_keys_changed", "ledger", {"new": new, "old": old, "signed_by_old": signed})
            retired = self.path.with_name("ledger-retired-keys.json")
            partial = retired.with_suffix(".tmp")
            partial.write_text(json.dumps([*self._retired(), *old.values()]) + "\n")
            partial.replace(retired)
            for name, key in fresh.items():
                key.replace(keys[name])
        return {"changed": sorted(new), "retired": len(self._retired())}

    def signed_head(self):
        head = {**self.head(), "at": round(time.time(), 3)}
        signatures = []
        with tempfile.TemporaryDirectory() as folder:
            message = Path(folder) / "message"
            message.write_bytes(canonical(head))
            for name, key in self._keys().items():
                signature = _openssl("pkeyutl", "-sign", "-inkey", str(key), "-rawin", "-in", str(message))
                public = _openssl("pkey", "-in", str(key), "-pubout").decode()
                signatures.append(
                    {"algorithm": name, "public_key": public, "signature": base64.b64encode(signature).decode()}
                )
        return {"head": head, "signatures": signatures}

    def _leaves(self):
        with self._db() as db:
            return [row[0] for row in db.execute("SELECT leaf FROM entries ORDER BY seq")]

    def prove(self, seq):
        """Everything needed to show one entry is in the history, without the rest of it."""
        leaves = self._leaves()
        if type(seq) is not int or not 0 <= seq < len(leaves):
            raise ValueError("no such entry")
        with self._db() as db:
            body = db.execute("SELECT body FROM entries WHERE seq=?", (seq,)).fetchone()[0]
        proof = [item.hex() for item in inclusion_proof(leaves, seq)]
        return {"entry": json.loads(body), "size": len(leaves), "root": root_of(leaves).hex(), "proof": proof}

    def since(self, old_size):
        leaves = self._leaves()
        if type(old_size) is not int or not 0 <= old_size <= len(leaves):
            raise ValueError("this ledger is shorter than that head: history was removed")
        return {**self.head(), "proof": [item.hex() for item in consistency_proof(leaves, old_size)]}

    def verify(self, earlier=None):
        """Recompute everything. ``earlier`` is a signed head you kept."""
        leaves = []
        with self._db() as db:
            for expected, (seq, body, leaf) in enumerate(db.execute("SELECT seq,body,leaf FROM entries ORDER BY seq")):
                entry = json.loads(body)
                if seq != expected or entry["seq"] != seq or leaf_hash(body) != leaf or canonical(entry) != body:
                    raise LedgerError(f"entry {expected} was changed or removed")
                leaves.append(leaf)
        head = self.head()
        if root_of(leaves).hex() != head["root"]:
            raise LedgerError("the entries do not match the recorded tree")
        if earlier is not None:
            old = check_head(earlier, [*self.public_keys().values(), *self._retired()])
            proof = [bytes.fromhex(item) for item in self.since(old["size"])["proof"]]
            roots = bytes.fromhex(old["root"]), bytes.fromhex(head["root"])
            if not verify_consistency(old["size"], head["size"], *roots, proof):
                raise LedgerError("history before that head was changed")
        return head

    # --- questions ----------------------------------------------------------------

    def entries(self, guest=None, event=None, after=0.0, limit=500):
        clauses, values = ["1"], []
        for name, value in (("guest", guest), ("event", event)):
            if value is not None:
                clauses.append(f"{name}=?")
                values.append(value)
        with self._db() as db:
            query = f"SELECT body FROM entries WHERE {' AND '.join(clauses)} ORDER BY seq DESC LIMIT ?"
            rows = db.execute(query, (*values, max(1, min(int(limit), 5000)))).fetchall()
        return [entry for entry in (json.loads(row[0]) for row in reversed(rows)) if entry["at"] >= after]

    def lineage(self):
        """Which guest, checkpoint and image came from which, including ones that no longer exist."""
        nodes, edges = {}, []

        def link(parent, child, how, entry):
            nodes.setdefault(parent, None)
            nodes[child] = entry["at"]
            edges.append({"from": parent, "to": child, "how": how, "at": entry["at"], "entry": entry["seq"]})

        for entry in self.entries(event="vm_action", limit=5000) + self.entries(event="guest_created", limit=5000):
            result, subject = entry["details"].get("result", {}), entry["subject"]
            if not isinstance(result, dict):
                continue
            if subject.endswith("/checkpoint"):
                link(f"guest:{result['source']}", f"checkpoint:{result['name']}", "checkpoint", entry)
            elif subject.endswith("/fork"):
                link(f"checkpoint:{result['checkpoint']}", f"guest:{result['id']}", "fork", entry)
            elif subject.endswith("/rewind"):
                link(f"checkpoint:{result['resumed_from']}", f"guest:{result['id']}", "rewind", entry)
            elif entry["event"] == "guest_created" and result.get("image"):
                link(f"image:{result['image']}", f"guest:{result['id']}", "created from", entry)
        return {"nodes": [{"name": name, "at": at} for name, at in nodes.items()], "edges": edges}

    def descendants(self, name):
        """Everything that came from ``name``, for example every guest made from one image."""
        edges, found, queue = self.lineage()["edges"], [], [name]
        while queue:
            here = queue.pop()
            for edge in edges:
                if edge["from"] == here and edge["to"] not in found:
                    found.append(edge["to"])
                    queue.append(edge["to"])
        return found
