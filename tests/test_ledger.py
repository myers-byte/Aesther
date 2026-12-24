import copy
import json
import random
import shutil
import sqlite3
import threading

import pytest

from aether import ledger as module
from aether.jobs import JobStore
from aether.ledger import Ledger, LedgerError, check_head, consistency_proof, inclusion_proof, leaf_hash, root_of


def test_known_answers_from_certificate_transparency():
    data = ["", "00", "10", "2021", "3031", "40414243", "5051525354555657", "606162636465666768696a6b6c6d6e6f"]
    leaves = [leaf_hash(bytes.fromhex(item)) for item in data]
    assert root_of([]).hex() == "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
    assert root_of(leaves).hex() == "5dc9da79a70659a9ad559cb701ded9a2ab9d823aad2f4960cfe370eff4604328"


def test_every_proof_up_to_forty_entries_and_no_forged_one():
    leaves = [leaf_hash(bytes([i])) for i in range(40)]
    chance = random.Random(1)
    for size in range(1, 41):
        tree, root = leaves[:size], root_of(leaves[:size])
        for index in range(size):
            proof = inclusion_proof(tree, index)
            assert module.verify_inclusion(tree[index], index, size, proof, root)
            assert not module.verify_inclusion(leaf_hash(b"other"), index, size, proof, root)
            assert not module.verify_inclusion(tree[index], index, size, [*proof, root], root)
        for old in range(size + 1):
            proof = consistency_proof(tree, old)
            assert module.verify_consistency(old, size, root_of(tree[:old]), root, proof)
            if 0 < old < size:
                wrong = leaf_hash(b"rewritten")
                assert not module.verify_consistency(old, size, wrong, root, proof)
                bent = [wrong if i == chance.randrange(len(proof)) else item for i, item in enumerate(proof)]
                assert bent == proof or not module.verify_consistency(old, size, root_of(tree[:old]), root, bent)


@pytest.fixture
def book(tmp_path):
    book = Ledger(tmp_path / "ledger.sqlite3")
    for number in range(23):
        book.append("operator", "test", f"/api/vms/web/{number}", {"n": number})
    return book


def test_the_quick_root_matches_the_slow_one_and_survives_many_writers(book):
    threads = [
        threading.Thread(target=lambda: [book.append("a", "b", "c") for _ in range(20)], daemon=True) for _ in range(5)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert book.verify()["size"] == 123


@pytest.mark.skipif(not shutil.which("openssl"), reason="needs openssl")
def test_changed_removed_or_replaced_history_is_noticed(book, tmp_path):
    kept = book.signed_head()
    assert check_head(kept)["size"] == 23
    book.append("operator", "test", "later")
    assert book.verify(kept)["size"] == 24
    forged = copy.deepcopy(kept)
    forged["head"]["size"] = 5
    with pytest.raises(ValueError, match="signature is wrong"):
        check_head(forged)

    db = sqlite3.connect(book.path)
    body = db.execute("SELECT body FROM entries WHERE seq=3").fetchone()[0]
    db.execute("UPDATE entries SET body=? WHERE seq=3", (body.replace(b'"n":3', b'"n":4'),))
    db.commit()
    with pytest.raises(LedgerError, match="entry 3 was changed"):
        book.verify()

    # Someone with the files rebuilds a whole consistent ledger, and even has the keys.
    fake = Ledger(tmp_path / "fake" / "ledger.sqlite3")
    for name in module.ALGORITHMS:
        key = book.path.with_name(f"ledger-{name.lower()}.pem")
        if key.exists():
            shutil.copy(key, fake.path.parent)
    for number in range(30):
        fake.append("operator", "test", f"/api/vms/web/{number}", {"n": -number})
    assert fake.verify()
    with pytest.raises(LedgerError, match="history before that head was changed"):
        fake.verify(kept)
    short = Ledger(tmp_path / "short" / "ledger.sqlite3")
    with pytest.raises(ValueError, match="history was removed"):
        short.since(23)


@pytest.mark.skipif(not shutil.which("openssl"), reason="needs openssl")
def test_a_head_signed_by_a_stranger_or_missing_a_key_is_refused(book, tmp_path):
    trusted = list(book.public_keys().values())
    other = Ledger(tmp_path / "other" / "ledger.sqlite3")
    with pytest.raises(ValueError, match="not one you trust"):
        check_head(other.signed_head(), trusted)
    with pytest.raises(ValueError, match="missing"):
        check_head(book.signed_head(), [*trusted, "another key"])


def test_one_entry_can_be_shown_without_the_others(book):
    shown = book.prove(7)
    assert shown["entry"]["details"] == {"n": 7}
    leaf = leaf_hash(module.canonical(shown["entry"]))
    proof = [bytes.fromhex(item) for item in shown["proof"]]
    assert module.verify_inclusion(leaf, 7, shown["size"], proof, bytes.fromhex(book.head()["root"]))


def test_history_and_lineage_outlive_the_guests(tmp_path):
    book = Ledger(tmp_path / "ledger.sqlite3")
    store = JobStore(tmp_path / "jobs.sqlite3", ledger=book)
    store.audit("o", "guest_created", "guest:web", {"result": {"id": "web", "image": "sha256:aa"}})
    store.audit("o", "vm_action", "/api/vms/web/checkpoint", {"result": {"name": "base", "source": "web"}})
    store.audit("o", "vm_action", "/api/timelines/fork", {"result": {"id": "b1", "checkpoint": "base"}})
    store.audit("o", "vm_action", "/api/vms/b1/discard", {"result": {"id": "b1"}})
    assert sorted(book.descendants("image:sha256:aa")) == ["checkpoint:base", "guest:b1", "guest:web"]
    assert [entry["subject"] for entry in book.entries(guest="b1")] == ["/api/timelines/fork", "/api/vms/b1/discard"]
    assert len(store.list_audit()) == 4 and json.dumps(book.lineage())


def test_backups_hold_the_ledger_and_a_damaged_database_can_be_replaced(tmp_path):
    from aether.jobs import restore_database

    book = Ledger(tmp_path / "ledger.sqlite3")
    store = JobStore(tmp_path / "jobs.sqlite3", ledger=book)
    store.audit("operator", "one", "x")
    made = store.backup()
    assert Ledger(made["ledger"]).verify()["size"] == 1
    for path, backup, table in ((store.path, made["file"], "jobs"), (book.path, made["ledger"], "entries")):
        with open(path, "r+b") as stream:
            stream.seek(100)
            stream.write(b"\xff" * 4000)
        kept = restore_database(backup, path, table)
        assert b"\xff" * 4000 in kept.read_bytes()
    assert Ledger(book.path).verify()["size"] == 1 and JobStore(store.path).list() == []


def test_a_damaged_ledger_says_so_instead_of_recording_wrongly(book):
    with sqlite3.connect(book.path) as db:
        db.execute("DELETE FROM entries WHERE seq=22")
    with pytest.raises(LedgerError, match="damaged"):
        for _ in range(4):
            book.append("a", "b", "c")
