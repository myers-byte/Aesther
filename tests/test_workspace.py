"""The workspace must stay a closed directory, and its writes must be safe to repeat."""

import os
import threading

import pytest

from aether import workspace as module
from aether.workspace import ABSENT, Workspace, WorkspaceConflict, WorkspaceError, digest


@pytest.fixture
def workspace(tmp_path):
    return Workspace(tmp_path / "workspace")


def test_write_read_list_delete_restore(workspace):
    first = workspace.write("notes/today.txt", "one")
    second = workspace.write("notes/today.txt", "two", expected_sha256=first["sha256"])
    assert second["previous_sha256"] == first["sha256"]
    assert workspace.read("notes/today.txt")["content"] == "two"
    assert [item["path"] for item in workspace.list()["files"]] == ["notes/today.txt"]
    assert [item["path"] for item in workspace.list("notes")["files"]] == ["notes/today.txt"]
    workspace.delete("notes/today.txt", second["sha256"])
    assert workspace.list()["files"] == []
    workspace.restore("notes/today.txt", first["sha256"])
    assert workspace.read("notes/today.txt")["content"] == "one"


def test_repeated_writes_and_deletes_change_nothing(workspace):
    written = workspace.write("a", "x", expected_sha256=ABSENT)
    assert workspace.write("a", "x", expected_sha256=ABSENT)["changed"] is False
    workspace.delete("a", written["sha256"])
    assert workspace.delete("a", written["sha256"])["changed"] is False


def test_unexpected_versions_are_conflicts(workspace):
    workspace.write("a", "x")
    for call in (
        lambda: workspace.write("a", "y", expected_sha256=ABSENT),
        lambda: workspace.write("a", "y", expected_sha256=digest(b"other")),
        lambda: workspace.delete("a", digest(b"other")),
    ):
        with pytest.raises(WorkspaceConflict):
            call()
    assert workspace.read("a")["content"] == "x"


@pytest.mark.parametrize(
    "path", ["", "/etc/passwd", "../x", "a/../../x", "a//b", "./a", "a\0b", "a\nb", "a/" * 20 + "b", "é" * 150]
)
def test_unsafe_paths_are_refused(workspace, path):
    for call in (workspace.read, lambda p: workspace.write(p, "x")):
        with pytest.raises(WorkspaceError):
            call(path)


def test_links_and_special_files_are_never_followed(workspace, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret").write_text("secret")
    (workspace.root / "folder").symlink_to(outside)
    (workspace.root / "link").symlink_to(outside / "secret")
    os.mkfifo(workspace.root / "pipe")
    for path in ("folder/secret", "link", "pipe"):
        with pytest.raises(WorkspaceError):
            workspace.read(path)
        with pytest.raises(WorkspaceError):
            workspace.write(path, "changed")
    with pytest.raises(WorkspaceError):
        workspace.list("folder")
    assert workspace.list()["files"] == []
    assert (outside / "secret").read_text() == "secret" and len(list(outside.iterdir())) == 1


def test_only_one_of_many_competing_writers_wins(workspace):
    base = workspace.write("a", "base")["sha256"]
    outcomes = []

    def compete(index):
        try:
            workspace.write("a", f"writer {index}", expected_sha256=base)
            outcomes.append(index)
        except WorkspaceConflict:
            pass

    threads = [threading.Thread(target=compete, args=(index,)) for index in range(12)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(outcomes) == 1
    assert workspace.read("a")["content"] == f"writer {outcomes[0]}"


def test_a_failed_write_leaves_the_old_file(workspace, monkeypatch):
    workspace.write("a", "old")
    monkeypatch.setattr(module.os, "replace", lambda *a, **k: (_ for _ in ()).throw(OSError("full")))
    with pytest.raises(OSError):
        workspace.write("a", "new")
    monkeypatch.undo()
    assert workspace.read("a")["content"] == "old"
    assert os.listdir(workspace.root) == ["a"]


def test_history_is_bounded_and_verified(workspace, monkeypatch):
    monkeypatch.setattr(module, "MAX_HISTORY_BYTES", 25)
    versions = [workspace.write("a", str(index) * 10)["sha256"] for index in range(5)]
    assert len([name for name in os.listdir(workspace.history) if len(name) == 64]) == 2
    with pytest.raises(WorkspaceError, match="not in the workspace history"):
        workspace.restore("a", versions[0])
    (workspace.history / versions[3]).write_text("tampered")
    with pytest.raises(WorkspaceError, match="damaged"):
        workspace.restore("a", versions[3])


def test_total_size_and_file_count_are_limited(workspace, monkeypatch):
    monkeypatch.setattr(module, "MAX_WORKSPACE_BYTES", 10)
    monkeypatch.setattr(module, "MAX_WORKSPACE_FILES", 2)
    workspace.write("a", "x" * 8)
    with pytest.raises(WorkspaceError, match="limited to 10 bytes"):
        workspace.write("b", "x" * 3)
    workspace.write("a", "x" * 10)  # replacing counts only the difference
    workspace.write("a", "x")
    workspace.write("b", "x")
    with pytest.raises(WorkspaceError, match="already holds 2 files"):
        workspace.write("c", "x")


def test_size_and_encoding_limits(workspace):
    with pytest.raises(WorkspaceError, match="larger"):
        workspace.write("a", "x" * (module.MAX_FILE_BYTES + 1))
    (workspace.root / "binary").write_bytes(b"\xff\xfe")
    with pytest.raises(WorkspaceError, match="UTF-8"):
        workspace.read("binary")
