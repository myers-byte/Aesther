import importlib.util
import json
from pathlib import Path

import pytest


MODULE_PATH = Path(__file__).parents[1] / "scripts" / "ostree-transaction.py"
SPEC = importlib.util.spec_from_file_location("ostree_transaction", MODULE_PATH)
ostree = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(ostree)

OLD = "a" * 64
NEW = "b" * 64
FALLBACK = "c" * 64
NEXT = "d" * 64


def _run_recorder(calls, resolved_checksum=None):
    def fake_run(*args):
        calls.append(args)
        if args[:2] == ("ostree", "rev-parse"):
            return resolved_checksum or ""
        return ""
    return fake_run


def test_stage_records_exact_requested_checksum_not_an_older_deployment(tmp_path, monkeypatch):
    state = tmp_path / "state" / "transaction.json"
    monkeypatch.setattr(ostree, "STATE", state)
    monkeypatch.setattr(ostree.os, "geteuid", lambda: 0)
    calls = []
    monkeypatch.setattr(ostree, "run", _run_recorder(calls, NEW))
    snapshots = iter([
        ([{"checksum": OLD, "booted": True}], {"checksum": OLD, "booted": True}),
        ([{"checksum": FALLBACK, "booted": False},
          {"checksum": NEW, "booted": False},
          {"checksum": OLD, "booted": True}], {"checksum": OLD, "booted": True}),
    ])
    monkeypatch.setattr(ostree, "deployments", lambda: next(snapshots))

    ostree.stage("stable", "aetheros/x86_64/stable")

    saved = json.loads(state.read_text())
    assert saved["previous_checksum"] == OLD
    assert saved["staged_checksum"] == NEW
    assert saved["status"] == "staged"
    assert calls == [
        ("ostree", "pull", "stable", "aetheros/x86_64/stable"),
        ("ostree", "rev-parse", "stable:aetheros/x86_64/stable"),
        ("ostree", "admin", "deploy", "stable:aetheros/x86_64/stable"),
    ]


def test_stage_rejects_invalid_resolved_checksum_before_deploy(tmp_path, monkeypatch):
    state = tmp_path / "transaction.json"
    monkeypatch.setattr(ostree, "STATE", state)
    monkeypatch.setattr(ostree.os, "geteuid", lambda: 0)
    calls = []
    monkeypatch.setattr(ostree, "run", _run_recorder(calls, "not-a-checksum"))
    monkeypatch.setattr(
        ostree, "deployments",
        lambda: ([{"checksum": OLD, "booted": True}],
                 {"checksum": OLD, "booted": True}),
    )

    with pytest.raises(ostree.TransactionError, match="valid 64-character checksum"):
        ostree.stage("stable", "release")

    assert calls == [
        ("ostree", "pull", "stable", "release"),
        ("ostree", "rev-parse", "stable:release"),
    ]
    assert not state.exists()


def test_stage_refuses_existing_transaction_without_mutation(tmp_path, monkeypatch):
    state = tmp_path / "transaction.json"
    state.write_text(json.dumps({"previous_checksum": OLD, "target": "stable:release",
                                "staged_checksum": NEW, "status": "staged"}))
    monkeypatch.setattr(ostree, "STATE", state)
    monkeypatch.setattr(ostree.os, "geteuid", lambda: 0)
    with pytest.raises(ostree.TransactionError, match="transaction is still active"):
        ostree.stage("stable", "release")


def test_rollback_before_reboot_undeploys_only_staged_update(tmp_path, monkeypatch):
    state = tmp_path / "transaction.json"
    monkeypatch.setattr(ostree, "STATE", state)
    ostree.write_state({"previous_checksum": OLD, "target": "stable:release",
                        "staged_checksum": NEW, "status": "staged"})
    monkeypatch.setattr(ostree.os, "geteuid", lambda: 0)
    calls = []
    monkeypatch.setattr(ostree, "run", _run_recorder(calls))
    snapshots = iter([
        ([{"checksum": OLD, "booted": True},
          {"checksum": NEW, "booted": False}], {"checksum": OLD, "booted": True}),
        ([{"checksum": OLD, "booted": True}], {"checksum": OLD, "booted": True}),
    ])
    monkeypatch.setattr(ostree, "deployments", lambda: next(snapshots))

    ostree.rollback()

    assert calls == [("ostree", "admin", "undeploy", "1")]
    assert json.loads(state.read_text())["status"] == "rolled_back_before_reboot"


def test_rollback_after_update_boot_stages_previous_deployment(tmp_path, monkeypatch):
    state = tmp_path / "transaction.json"
    monkeypatch.setattr(ostree, "STATE", state)
    ostree.write_state({"previous_checksum": OLD, "target": "stable:release",
                        "staged_checksum": NEW, "status": "staged"})
    monkeypatch.setattr(ostree.os, "geteuid", lambda: 0)
    calls = []
    monkeypatch.setattr(ostree, "run", _run_recorder(calls))
    snapshots = iter([
        ([{"checksum": NEW, "booted": True}], {"checksum": NEW, "booted": True}),
        ([{"checksum": NEW, "booted": True},
          {"checksum": OLD, "booted": False}], {"checksum": NEW, "booted": True}),
    ])
    monkeypatch.setattr(ostree, "deployments", lambda: next(snapshots))

    ostree.rollback()

    assert calls == [("ostree", "admin", "deploy", OLD)]
    assert json.loads(state.read_text())["status"] == "rollback_staged"


def test_rollback_refuses_unrecognized_booted_deployment(tmp_path, monkeypatch):
    state = tmp_path / "transaction.json"
    monkeypatch.setattr(ostree, "STATE", state)
    ostree.write_state({"previous_checksum": OLD, "target": "stable:release",
                        "staged_checksum": NEW, "status": "staged"})
    monkeypatch.setattr(ostree.os, "geteuid", lambda: 0)
    calls = []
    monkeypatch.setattr(ostree, "run", _run_recorder(calls))
    monkeypatch.setattr(ostree, "deployments", lambda: (
        [{"checksum": FALLBACK, "booted": True}],
        {"checksum": FALLBACK, "booted": True},
    ))
    with pytest.raises(ostree.TransactionError, match="neither recorded version"):
        ostree.rollback()
    assert calls == []


@pytest.mark.parametrize("terminal_status", ["rolled_back_before_reboot", "rollback_staged"])
def test_stage_allows_new_update_after_verified_rollback(tmp_path, monkeypatch, terminal_status):
    state = tmp_path / "transaction.json"
    monkeypatch.setattr(ostree, "STATE", state)
    ostree.write_state({"previous_checksum": OLD, "target": "stable:release",
                        "staged_checksum": NEW, "status": terminal_status})
    monkeypatch.setattr(ostree.os, "geteuid", lambda: 0)
    calls = []
    monkeypatch.setattr(ostree, "run", _run_recorder(calls, NEXT))
    snapshots = iter([
        ([{"checksum": OLD, "booted": True}], {"checksum": OLD, "booted": True}),
        ([{"checksum": NEXT, "booted": False},
          {"checksum": OLD, "booted": True}], {"checksum": OLD, "booted": True}),
    ])
    monkeypatch.setattr(ostree, "deployments", lambda: next(snapshots))

    ostree.stage("stable", "next-release")

    saved = json.loads(state.read_text())
    assert saved["status"] == "staged"
    assert saved["previous_checksum"] == OLD
    assert saved["staged_checksum"] == NEXT
    assert calls == [
        ("ostree", "pull", "stable", "next-release"),
        ("ostree", "rev-parse", "stable:next-release"),
        ("ostree", "admin", "deploy", "stable:next-release"),
    ]
