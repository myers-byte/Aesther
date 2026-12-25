"""The console's files agree with the server, and need nothing from outside."""

import re
from pathlib import Path

from aether import console_routes, routes
from aether.job_kinds import KINDS

UI = Path(__file__).resolve().parents[1] / "ui"
SOURCES = [*UI.glob("*.js"), *(UI / "pages").glob("*.js")]


def test_every_request_the_console_makes_exists():
    known = {*routes.GET_ROUTES, *routes.POST_ROUTES, *console_routes.GET, *console_routes.POST, "/api/health"}
    text = "\n".join(path.read_text() for path in SOURCES)
    called = {"/api/" + name for name in re.findall(r"\b(?:api|enter)\('([a-z][a-z0-9/.-]*)'", text)}
    assert len(called) > 50 and not {
        path
        for path in called
        if path not in known | {"/api/"} and not path.endswith("/") and not routes.match_vm_action(path)
    }
    actions = set(re.findall(r"\bact\((?:id|one\.id|one\.source|done\.copy), '([a-z-]+)'", text))
    assert len(actions) > 12 and not actions - set(routes.VM_ACTIONS)
    jobs = set(re.findall(r"\bjob\('([a-z_]+)'", text))
    assert len(jobs) > 8 and not jobs - set(KINDS)


def test_nothing_is_loaded_from_elsewhere_and_no_html_is_made_from_text():
    for path in [*SOURCES, UI / "app.css", UI / "index.html"]:
        text = path.read_text()
        assert not re.search(r"(?:src|href|url|import)[=(\s]*['\"]?https?://", text.replace("'https://osv.dev", "")), (
            path
        )
        assert not re.search(r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|eval\(", text), path


def test_shared_docker_context_keeps_control_center_build_inputs():
    root = UI.parent
    ignored = (root / ".dockerignore").read_text(encoding="utf-8")
    for required in ("src/", "ui/", "stochastica/"):
        assert required not in ignored.splitlines()
