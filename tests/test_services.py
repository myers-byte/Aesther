"""The smaller services: scanning, questions, readings, automatic memory, alerts, traces, integrity and jobs."""

import json
import os
import subprocess
import time
import types
from pathlib import Path

import pytest

from aether import languages, vulnerabilities
from aether.alerts import Alerts
from aether.autosize import wanted
from aether.integrity import Integrity
from aether.knowledge import Knowledge
from aether.ledger import Ledger
from aether.machine import MachineError
from aether.plugins import PluginError, Plugins
from aether.pulse import Pulse
from aether.secretstore import SecretError, SecretStore
from aether.stack import check_stack
from aether.tracing import Tracer, parent_of

DEBIAN = 'ID=debian\nVERSION_ID="13"\n====\nopenssl 3.5.0-1\nzlib 1:1.3\n'


def test_scan_reads_every_page_and_counts_each_problem_once():
    asked = []

    def osv(queries):
        asked.append(queries)
        if "page_token" in queries[0]:
            return [{"vulns": [{"id": "CVE-2"}, {"id": "CVE-1"}]}]
        first = {"vulns": [{"id": "CVE-1"}], "next_page_token": "more"}
        return [first if q["package"]["name"] == "openssl" else {} for q in queries]

    found = vulnerabilities.scan(lambda argv: {"exit_code": 0, "output": DEBIAN}, osv)
    assert asked[0][0]["package"] == {"name": "openssl", "ecosystem": "Debian:13"}
    affected = [{"package": "openssl", "version": "3.5.0-1", "known": ["CVE-1", "CVE-2"]}]
    assert found == {"system": "Debian:13", "packages": 2, "vulnerabilities": 2, "affected": affected}
    with pytest.raises(vulnerabilities.ScanError, match="does not cover"):
        vulnerabilities.scan(lambda argv: {"exit_code": 0, "output": "ID=arch\n====\na 1\n"}, osv)


def test_questions_are_answered_from_the_guides_and_the_history(tmp_path):
    (tmp_path / "guide.md").write_text(
        "# Rewinding\nUse rewind to go back.\n```\n# not a heading\n```\n# Cats\nPurr.\n"
    )
    ledger = Ledger(tmp_path / "ledger")
    ledger.append("someone", "vm_started", "guest:web", {})
    asked = []
    engine = types.SimpleNamespace(
        status=lambda: {"running": True}, chat=lambda messages, _: asked.append(messages) or {"text": "Use rewind [2]."}
    )
    result = Knowledge([tmp_path], ledger, engine).ask("how to rewind?", "web")
    assert [item["title"] for item in result["passages"]] == ["History of web", "Rewinding"]
    assert "vm_started" in asked[0][0]["content"] and result["answer"] == "Use rewind [2]."
    assert Knowledge([tmp_path], ledger).ask("rewind")["answer"] is None


def test_secrets_reach_only_their_guests_and_notice_tampering(tmp_path):
    ledger = Ledger(tmp_path / "ledger")
    store = SecretStore(tmp_path / "secrets", ledger)
    store.put("token", "open sesame", ["web"])
    assert store.give("web", "token") == "open sesame"
    with pytest.raises(SecretError):
        store.give("db", "token")
    assert {e["event"] for e in ledger.entries(guest="db")} == {"secret_refused"}
    # A crash at either moment of a key change loses nothing.
    old = store.key_file.read_bytes()
    store.rotate()
    new = store.key_file.read_bytes()
    assert old != new and store.give("web", "token") == "open sesame"
    os.replace(store.key_file, store.folder / "key.next")
    store.key_file.write_bytes(old)
    SecretStore(tmp_path / "secrets", ledger).recover()
    assert store.give("web", "token") == "open sesame"
    items = json.loads(store.file.read_text())
    items["other"] = items["token"]  # one secret's box under another name
    store.file.write_text(json.dumps(items))
    with pytest.raises(SecretError, match="was changed"):
        store.give("web", "other")


def test_memory_follows_need_within_its_limits():
    assert wanted(4096, 3500, 512, 8192) < 4096  # mostly unused: give some back
    assert wanted(1024, 40, 512, 8192) > 1024  # nearly full: ask for more
    assert wanted(1024, 40, 512, 1024) == 1024 and wanted(4096, 4000, 2048, 8192) == 2048


def test_readings_come_every_second():
    pulse = Pulse(types.SimpleNamespace(get=lambda _: None))
    pulse.start()
    time.sleep(2.5)
    pulse.stop()
    readings = pulse.overview()["host"]
    assert len(readings) >= 2 and 0 <= readings[-1]["cpu"] <= 100


def test_a_phone_shows_what_aether_itself_uses(tmp_path, monkeypatch):
    """Android hides /proc/stat from apps."""
    (tmp_path / "7").mkdir()
    now, read = [0.0], Path.read_text

    def hidden(path, *args, **kwargs):
        if path == tmp_path / "stat":
            raise PermissionError(13, "Permission denied")
        return read(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", hidden)
    pulse = Pulse(None, clock=lambda: now[0], proc=tmp_path)
    for now[0], ticks in ((0.0, 0), (1.0, os.sysconf("SC_CLK_TCK") * os.cpu_count() // 2)):
        (tmp_path / "7/stat").write_text(f"7 (python3) S 1 {'0 ' * 9} {ticks} 0 0")
        pulse.tick()
    assert pulse.overview()["host"][-1] == {"at": 1.0, "cpu": 50.0, "cpu_is_own": True}


def test_alerts_start_once_say_what_to_do_and_end(tmp_path):
    told = []
    store = types.SimpleNamespace(
        ledger=Ledger(tmp_path / "ledger"), audit=lambda *a: told.append(a[1]), list=list, list_workers=list
    )
    guests = {"web": {"condition": "crashed"}}
    alerts = Alerts(store, types.SimpleNamespace(overview=lambda: {"guests": guests}), tmp_path)
    alerts.tick()
    alerts.tick()
    active = [item for item in alerts.overview()["active"] if item["name"] == "guest_crashed"]
    assert len(active) == 1 and "rewind" in active[0]["do"]
    guests.clear()
    alerts.tick()
    assert [name for name in told if name].count("alert_ended") == 1
    for _ in range(60):
        alerts.answered(500, 0.9)
    alerts.tick()
    assert {"slow_answers", "failed_answers"} <= {item["name"] for item in alerts.overview()["active"]}


def test_traces_join_the_callers_trace():
    assert parent_of("00-" + "a" * 32 + "-" + "b" * 16 + "-01") == ("a" * 32, "b" * 16)
    assert parent_of("nonsense") is None
    tracer = Tracer()
    with tracer.span("outer", ("a" * 32, "b" * 16)), tracer.span("inner"):
        pass
    inner, outer = tracer.recent
    assert inner["parentSpanId"] == outer["spanId"] and outer["parentSpanId"] == "b" * 16


def test_changed_program_files_are_noticed(tmp_path):
    root, ledger = tmp_path / "root", Ledger(tmp_path / "ledger")
    (root / "ui").mkdir(parents=True)
    (root / "ui/page").write_text("one")
    watch = Integrity(tmp_path / "kept.json", ledger, root, "1")
    assert watch.look()["ok"]
    (root / "ui/page").write_text("two")
    assert watch.look()["changed"] == ["ui/page"] and watch.problems()
    kept = json.loads(watch.path.read_text())
    watch.path.write_text(json.dumps(kept | {"digest": "forged"}))
    assert watch.look()["changed"] == ["the record itself"]
    assert Integrity(watch.path, ledger, root, "2").look()["ok"]  # a new version is recorded anew


def test_plugins_others_can_write_to_are_not_run(tmp_path):
    folder = tmp_path / "bad"
    folder.mkdir()
    (folder / "plugin.json").write_text('{"name": "bad", "run": ["true"]}')
    folder.chmod(0o777)
    assert "someone else" in Plugins(tmp_path).list()["plugins"][0]["problem"]
    with pytest.raises(PluginError):
        Plugins(tmp_path).run("bad", {})


def test_stacks_refuse_circles_and_strangers():
    def machine(name, after):
        return {"name": name, "os": "debian", "after": after}

    for wrong in (
        {"name": "s", "machine": [machine("a", ["b"]), machine("b", ["a"])]},
        {"name": "s", "machine": [machine("a", [])], "network": ["a may reach c on 80"]},
    ):
        with pytest.raises(MachineError):
            check_stack(wrong)


@pytest.mark.parametrize("key", ["python", "bash", "c"])
def test_a_program_gets_its_words_and_input_and_leaves_nothing(key):
    source = {
        "python": "import sys\nprint(sys.argv[1:], input())",
        "bash": "read line; echo \"['$1', '$2'] $line\"",
        "c": '#include <stdio.h>\nint main(int n, char **a){char b[9]; scanf("%8s", b);'
        " printf(\"['%s', '%s'] %s\\n\", a[1], a[2], b);}",
    }[key]
    done = subprocess.run(languages.command(key, source, ["a b", "$HOME"], "hi"), capture_output=True, text=True)
    assert done.stdout == "['a b', '$HOME'] hi\n", done.stderr


def test_what_the_language_catalogue_refuses():
    for wrong in ({"language": "klingon"}, {"source": "x" * 70000}, {"words": [1]}):
        with pytest.raises(languages.LanguageError):
            languages.command(**{"language": "c", "source": "x", **wrong})
    done = subprocess.run(languages.command("c", "not c"), capture_output=True, text=True)
    assert done.returncode == 125 and "error" in done.stderr
