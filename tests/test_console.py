"""The console's server, used as people use it: a first account, colleagues, guests, settings and live kernels."""

import base64
import json
import os
import random
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest
from console_client import Aether, Browser

from aether import cli
from aether.labs import LABS, QEMU, find

LONG = "correct horse battery"


@pytest.fixture(scope="module")
def aether(tmp_path_factory):
    running = Aether(tmp_path_factory.mktemp("aether"))
    yield running
    running.stop()


@pytest.fixture(scope="module")
def admin(aether):
    """The first account, made with the code only this computer's owner can read."""
    browser = Browser(aether.base)
    assert browser.ask("/api/me")[1] | {"version": ""} == {
        "ready": False,
        "signed_in": False,
        "version": "",
        "open": True,
    }
    assert browser.ask("/api/host")[0] == 200  # one person's own computer
    assert browser.ask("/api/settings")[0] == 503  # but nothing may change before there is an account
    assert browser.ask("/api/setup", {"code": "guess", "name": "ada", "password": LONG})[0] == 403
    code = (aether.folder / "setup-code").read_text()
    assert (aether.folder / "setup-code").stat().st_mode & 0o077 == 0
    assert browser.ask("/api/setup", {"code": code, "name": "ada", "password": LONG})[0] == 200
    assert not (aether.folder / "setup-code").exists()
    assert browser.ask("/api/me")[1]["can"] == ["viewer", "operator", "admin"]
    return browser


def test_setup_shows_the_address_once(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cli, "DATA_DIR", tmp_path)
    assert cli.setup() == 1 and "aether serve" in capsys.readouterr().err
    (tmp_path / "setup-code").write_text("abc")
    assert cli.setup() == 0 and "/#setup=abc" in capsys.readouterr().out
    (tmp_path / "setup-code").unlink()
    (tmp_path / "access.sqlite3").touch()
    assert cli.setup() == 0 and "an account already" in capsys.readouterr().out


def person(admin, name, role):
    assert admin.ask("/api/people/add", {"name": name, "role": role, "password": LONG})[0] == 200
    browser = Browser(admin.base)
    assert browser.ask("/api/sign-in", {"name": name, "password": LONG})[0] == 200
    return browser


def test_everyone_needs_an_account_once_there_is_one(admin):
    stranger = Browser(admin.base)
    assert stranger.ask("/api/host")[0] == 401 and stranger.ask("/api/vms/create", {})[0] == 401
    assert stranger.ask("/api/health")[0] == 200
    assert stranger.ask("/api/sign-in", {"name": "ada", "password": "wrong wrong"})[0] == 401
    stranger.cookie = "aether_session=" + "x" * 43
    assert stranger.ask("/api/host")[0] == 401


def test_roles(admin):
    viewer, operator = person(admin, "vera", "viewer"), person(admin, "otto", "operator")
    assert viewer.ask("/api/host")[0] == 200
    assert viewer.ask("/api/vms/create", {"id": "web"})[0] == 403
    assert viewer.ask("/api/ask", {"question": "how do I rewind a guest"})[1]["passages"]
    assert operator.ask("/api/vms/create", {"id": "web"})[0] == 201
    # The console acts on the name it is given here, so it must be the machine's own.
    assert operator.ask("/api/vms/web")[1]["id"] == operator.ask("/api/vms/web/stop", {})[1]["id"] == "web"
    for browser in (viewer, operator):
        assert browser.ask("/api/settings")[0] == 403 and browser.ask("/api/access")[0] == 403
        assert browser.ask("/api/people/add", {"name": "eve", "role": "admin", "password": LONG})[0] == 403
        assert browser.ask("/api/links/add", {"label": "x", "items": [{"kind": "ai", "rights": ["use"]}]})[0] == 403
    made = next(e for e in admin.ask("/api/audit")[1]["events"] if e["event"] == "vm_action")
    assert made["actor"] == "person:otto"
    history = admin.ask("/api/vms/web/history")[1]["entries"]
    assert any(entry["actor"] == "person:otto" for entry in history)
    assert admin.ask("/api/people/change", {"name": "otto", "disabled": True})[0] == 200
    assert operator.ask("/api/host")[0] == 401


def test_keys_for_programs(admin):
    status, made = admin.ask("/api/keys/add", {"label": "terraform", "role": "operator", "days": 1})
    assert status == 201
    program = Browser(admin.base)
    bearer = {"Authorization": f"Bearer {made['key']}", "Origin": ""}
    assert program.ask("/api/vms/reconcile", {}, bearer)[0] == 200
    assert program.ask("/api/settings", None, bearer)[0] == 403
    assert made["key"] not in json.dumps(admin.ask("/api/access")[1])
    assert admin.ask("/api/keys/remove", {"id": made["id"]})[0] == 200
    assert program.ask("/api/host", None, bearer)[0] == 401


def test_requests_from_other_pages_are_refused(admin):
    assert admin.ask("/api/vms/reconcile", {}, {"Origin": "http://evil.example"})[0] == 403
    assert admin.ask("/api/sign-in", {"name": "ada", "password": LONG}, {"Origin": ""})[0] in (401, 403)
    assert admin.live("/live/labs/microkernel/console", origin="http://evil.example").status == 403


def test_secrets_networks_and_stacks(admin, aether):
    assert admin.ask("/api/secrets/put", {"name": "db-password", "value": "hunter2", "guests": ["web"]})[0] == 200
    assert admin.ask("/api/secrets")[1]["secrets"] == [{"name": "db-password", "version": 1, "guests": ["web"]}]
    assert admin.ask("/api/secrets/rotate", {})[1]["rotated"] == 1
    assert not any(b"hunter2" in path.read_bytes() for path in Path(aether.folder).rglob("*") if path.is_file())
    status, network = admin.ask("/api/networks/set", {"name": "shop", "rules": ["web may reach db on postgres"]})
    assert status == 200 and network["rules"] == ["web may reach db on tcp/5432"]
    assert admin.ask("/api/networks/set", {"name": "shop", "rules": ["web can do anything"]})[0] == 400
    stack = {"name": "shop", "network": ["web may reach db on 5432"], "machine": []}
    stack["machine"] = [{"name": "web", "os": "alpine", "after": ["db"]}, {"name": "db", "os": "debian"}]
    plan = admin.ask("/api/stacks/plan", {"stack": stack})[1]
    assert [machine["name"] for machine in plan["stack"]["machines"]] == ["db", "web"]
    assert admin.ask("/api/networks/remove", {"name": "shop", "confirmation": "REMOVE:shop"})[0] == 200


def test_every_page_has_something_to_read(admin):
    for path in ("alerts", "backups", "integrity", "labs", "languages", "plugins", "pulse", "system"):
        status, answer = admin.ask(f"/api/{path}")
        assert status == 200 and answer, path
    assert len(admin.ask("/api/languages")[1]["languages"]) >= 40
    time.sleep(2)
    assert admin.ask("/api/pulse")[1]["host"]
    assert any(item["name"].startswith("POST ") for item in admin.ask("/api/tracing")[1]["recent"])


def test_a_plugin_runs_as_a_job(admin, aether):
    folder = aether.folder / "plugins" / "greet"
    folder.mkdir(parents=True, mode=0o700)
    (folder / "plugin.json").write_text(json.dumps({"name": "greet", "run": ["./greet"], "fields": {"who": "str"}}))
    (folder / "greet").write_text("#!/bin/sh\nread x; env | grep -c AETHER >&2; echo '{\"hello\": true}'\n")
    for path in folder.iterdir():
        path.chmod(0o700)
    assert admin.ask("/api/plugins")[1]["plugins"][0]["ready"]
    job = admin.ask("/api/jobs", {"kind": "plugin", "payload": {"name": "greet", "data": {"who": "Ada"}}})[1]
    for _ in range(100):
        job = admin.ask(f"/api/jobs/{job['id']}")[1]
        if job["status"] in ("completed", "failed"):
            break
        time.sleep(0.1)
    assert job["result"] == {"plugin": "greet", "answer": {"hello": True}}, job


def test_settings_guests_and_the_live_microkernel(admin, aether):
    """Open AETHER to guests, restart it from the console, and let a guest type into the microkernel and nothing else."""
    if not (find("AETHER_MICROKERNEL", LABS["microkernel"].built) and __import__("shutil").which(QEMU)):
        assert os.environ.get("AETHER_REQUIRE_MICROKERNEL") != "1", "the microkernel or QEMU is missing"
        pytest.skip("run microkernel/build.sh and install qemu-system-aarch64")
    told = []

    class Hook(BaseHTTPRequestHandler):
        def do_POST(self):
            told.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            self.send_response(200)
            self.end_headers()

        def log_message(self, *_):
            pass

    collector = HTTPServer(("127.0.0.1", 0), Hook)
    threading.Thread(target=collector.serve_forever, daemon=True).start()
    changes = {
        "AETHER_SHARE_LISTEN": f"127.0.0.1:{aether.share}",
        "AETHER_OTLP_ENDPOINT": f"http://127.0.0.1:{collector.server_port}",
    }
    assert admin.ask("/api/settings/change", {"changes": {"AETHER_WORKERS": "many"}})[0] == 400
    assert admin.ask("/api/settings/change", {"changes": changes})[1]["restart_needed"]

    assert admin.ask("/api/labs/start", {"id": "microkernel"})[1]["status"] == "running"
    console = admin.live("/live/labs/microkernel/console")
    assert "4 processor(s)" in console.wait("aether>")
    console.send(b"write note.txt from the console\r")
    console.wait("aether>")

    assert admin.ask("/api/restart", {"confirmation": "RESTART"})[0] == 202
    time.sleep(2)
    aether.wait_ready()
    assert admin.ask("/api/me")[1]["signed_in"]  # sessions outlast a restart, and so do the machines
    assert admin.ask("/api/labs")[1]["labs"][0]["status"] == "running"

    items = [{"kind": "lab", "id": "microkernel", "rights": ["use"]}]
    link = admin.ask("/api/links/add", {"label": "for Bo", "items": items, "hours": 1, "people": 1})[1]
    guest = Browser(aether.shared_base)
    assert guest.ask("/api/host")[0] == 401 and guest.ask("/stochastica/runtime-status")[0] == 403
    assert guest.ask("/api/join", {"token": "x" * 32, "name": "Bo"})[0] == 401
    assert guest.ask("/api/join", {"token": link["token"], "name": "Bo"})[0] == 200
    assert Browser(aether.shared_base).ask("/api/join", {"token": link["token"], "name": "Cy"})[0] == 403  # one seat
    seen = guest.ask("/api/shared")[1]
    assert [(item["id"], item["status"], item["rights"]) for item in seen["items"]] == [
        ("microkernel", "running", ["use", "watch"])
    ]
    for path in ("/api/host", "/api/vms", "/api/settings", "/api/secrets", "/api/audit", "/metrics"):
        assert guest.ask(path)[0] == 403, path
    for path, data in (
        ("/api/labs/stop", {"id": "microkernel"}),
        ("/api/vms/web/start", {}),
        ("/api/vms/web/screen", {}),
        ("/api/code/run", {"vm": "web", "language": "c", "source": "x"}),
        ("/api/jobs", {"kind": "host_snapshot"}),
        ("/api/me/password", {"old": "", "new": LONG}),
    ):
        assert guest.ask(path, data)[0] == 403, path
    assert guest.live("/live/vms/web/console").status == 403

    theirs = guest.live("/live/labs/microkernel/console")
    ours = admin.live("/live/labs/microkernel/console")
    theirs.send(b"cat note.txt\r")
    theirs.wait("from the console")
    ours.wait("from the console")  # both watch the same line
    ours.company({"ada", "Bo"})

    program = random.Random(1).randbytes(100_000)
    sent = {"id": "microkernel", "name": "data", "content_base64": base64.b64encode(program).decode()}
    assert admin.ask("/api/labs/write", sent)[1]["bytes"] == len(program)
    assert {"name": "data", "bytes": len(program)} in admin.ask("/api/labs/files", {"id": "microkernel"})[1]["files"]
    back = admin.ask("/api/labs/read", {"id": "microkernel", "name": "data"})[1]["content_base64"]
    assert base64.b64decode(back) == program

    assert admin.ask("/api/links/close", {"id": link["id"]})[0] == 200
    assert guest.ask("/api/shared")[0] == 401
    while (frame := theirs.receive())[0] != 8:
        pass
    assert b"access has ended" in frame[1]  # what was already open closes as well
    assert admin.ask("/api/labs/stop", {"id": "microkernel"})[1]["status"] == "stopped"
    actors = {(e["actor"], e["event"]) for e in admin.ask("/api/audit")[1]["events"]}
    assert {("guest:Bo", "guest_joined"), ("person:ada", "lab_started"), ("Bo", "console_opened")} <= actors
    for _ in range(80):
        if told:
            break
        time.sleep(0.1)
    spans = told[0]["resourceSpans"][0]["scopeSpans"][0]["spans"]
    assert all(len(span["traceId"]) == 32 for span in spans)
    collector.shutdown()
