import importlib.util
import json
from pathlib import Path

import pytest


MODULE_PATH = Path(__file__).parents[1] / "scripts" / "ostree-transaction.py"
SPEC = importlib.util.spec_from_file_location("ostree_transaction", MODULE_PATH)
ostree = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(ostree)


def test_stage_records_previous_and_verified_staged_deployment(tmp_path, monkeypatch):
    state = tmp_path / "state" / "transaction.json"
    monkeypatch.setattr(ostree, "STATE", state)
    monkeypatch.setattr(ostree.os, "geteuid", lambda: 0)
    calls = []
    monkeypatch.setattr(ostree, "run", lambda *args: calls.append(args) or "")
    snapshots = iter([
        ([{"checksum": "old", "booted": True}], {"checksum": "old", "booted": True}),
        ([{"checksum": "new", "booted": False},
          {"checksum": "old", "booted": True}], {"checksum": "old", "booted": True}),
    ])
    monkeypatch.setattr(ostree, "deployments", lambda: next(snapshots))

    ostree.stage("stable", "aetheros/x86_64/stable")

    saved = json.loads(state.read_text())
    assert saved["previous_checksum"] == "old"
    assert saved["staged_checksum"] == "new"
    assert saved["status"] == "staged"
    assert calls == [
        ("ostree", "pull", "stable", "aetheros/x86_64/stable"),
        ("ostree", "admin", "deploy", "stable:aetheros/x86_64/stable"),
    ]


def test_stage_refuses_existing_transaction_without_mutation(tmp_path, monkeypatch):
    state = tmp_path / "transaction.json"
    state.write_text(json.dumps({"previous_checksum": "old", "target": "stable:release",
                                "staged_checksum": "new", "status": "staged"}))
    monkeypatch.setattr(ostree, "STATE", state)
    monkeypatch.setattr(ostree.os, "geteuid", lambda: 0)
    with pytest.raises(ostree.TransactionError, match="transaction is still active"):
        ostree.stage("stable", "release")
    

def test_rollback_before_reboot_undeploys_only_staged_update(tmp_path, monkeypatch):
    state = tmp_path / "transaction.json"
    monkeypatch.setattr(ostree, "STATE", state)
    ostree.write_state({"previous_checksum": "old", "target": "stable:release",
                        "staged_checksum": "new", "status": "staged"})
    monkeypatch.setattr(ostree.os, "geteuid", lambda: 0)
    calls = []
    monkeypatch.setattr(ostree, "run", lambda *args: calls.append(args) or "")
    snapshots = iter([
        ([{"checksum": "old", "booted": True},
          {"checksum": "new", "booted": False}], {"checksum": "old", "booted": True}),
        ([{"checksum": "old", "booted": True}], {"checksum": "old", "booted": True}),
    ])
    monkeypatch.setattr(ostree, "deployments", lambda: next(snapshots))

    ostree.rollback()

    assert calls == [("ostree", "admin", "undeploy", "1")]
    assert json.loads(state.read_text())["status"] == "rolled_back_before_reboot"


def test_rollback_after_update_boot_stages_previous_deployment(tmp_path, monkeypatch):
    state = tmp_path / "transaction.json"
    monkeypatch.setattr(ostree, "STATE", state)
    ostree.write_state({"previous_checksum": "old", "target": "stable:release",
                        "staged_checksum": "new", "status": "staged"})
    monkeypatch.setattr(ostree.os, "geteuid", lambda: 0)
    calls = []
    monkeypatch.setattr(ostree, "run", lambda *args: calls.append(args) or "")
    snapshots = iter([
        ([{"checksum": "new", "booted": True}], {"checksum": "new", "booted": True}),
        ([{"checksum": "new", "booted": True},
          {"checksum": "old", "booted": False}], {"checksum": "new", "booted": True}),
    ])
    monkeypatch.setattr(ostree, "deployments", lambda: next(snapshots))

    ostree.rollback()

    assert calls == [("ostree", "admin", "deploy", "old")]
    assert json.loads(state.read_text())["status"] == "rollback_staged"


def test_rollback_refuses_unrecognized_booted_deployment(tmp_path, monkeypatch):
    state = tmp_path / "transaction.json"
    monkeypatch.setattr(ostree, "STATE", state)
    ostree.write_state({"previous_checksum": "old", "target": "stable:release",
                        "staged_checksum": "new", "status": "staged"})
    monkeypatch.setattr(ostree.os, "geteuid", lambda: 0)
    calls = []
    monkeypatch.setattr(ostree, "run", lambda *args: calls.append(args) or "")
    monkeypatch.setattr(ostree, "deployments", lambda: (
        [{"checksum": "other", "booted": True}], {"checksum": "other", "booted": True}))
    with pytest.raises(ostree.TransactionError, match="neither recorded version"):
        ostree.rollback()
    assert calls == []



@pytest.mark.parametrize("terminal_status", ["rolled_back_before_reboot", "rollback_staged"])
def test_stage_allows_new_update_after_verified_rollback(tmp_path, monkeypatch, terminal_status):
    state = tmp_path / "transaction.json"
    monkeypatch.setattr(ostree, "STATE", state)
    ostree.write_state({"previous_checksum": "old", "target": "stable:release",
                        "staged_checksum": "new", "status": terminal_status})
    monkeypatch.setattr(ostree.os, "geteuid", lambda: 0)
    calls = []
    monkeypatch.setattr(ostree, "run", lambda *args: calls.append(args) or "")
    snapshots = iter([
        ([{"checksum": "old", "booted": True}], {"checksum": "old", "booted": True}),
        ([{"checksum": "next", "booted": False},
          {"checksum": "old", "booted": True}], {"checksum": "old", "booted": True}),
    ])
    monkeypatch.setattr(ostree, "deployments", lambda: next(snapshots))

    ostree.stage("stable", "next-release")

    saved = json.loads(state.read_text())
    assert saved["status"] == "staged"
    assert saved["previous_checksum"] == "old"
    assert saved["staged_checksum"] == "next"
    assert calls == [
        ("ostree", "pull", "stable", "next-release"),
        ("ostree", "admin", "deploy", "stable:next-release"),
    ]
