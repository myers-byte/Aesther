"""Keep the dashboard, commands, documentation and packaging consistent with the code."""

import re
from pathlib import Path

import pytest

import aether
from aether import console_routes, routes, stochastica_routes

ROOT = Path(__file__).resolve().parents[1]
MARKDOWN = [
    *ROOT.glob("*.md"),
    *(
        p
        for d in ("docs", "os", "android", "agents", "ai", "workers", "observability", "tests")
        for p in (ROOT / d).rglob("*.md")
    ),
]
TARGETS = set(re.findall(r"^([a-z][a-z0-9-]*):", (ROOT / "Makefile").read_text(), re.M))
DIRECT = {"/api/health", "/metrics", "/stochastica/cognition/status", "/stochastica/runtime-status"}
DIRECT |= {"/stochastica/features", "/stochastica/energy-sample", *stochastica_routes.LOCAL_ONLY_ROUTES}


def is_routed(path):
    return (
        path in DIRECT
        or path in routes.GET_ROUTES
        or path in routes.POST_ROUTES
        or path in console_routes.GET
        or path in console_routes.POST
        or routes.match_vm_action(path) is not None
        or routes.match_fleet_read(path) is not None
    )


@pytest.mark.parametrize("page", ["stochastica/index.html", "stochastica/engineering.html"])
def test_every_endpoint_a_page_calls_is_routed(page):
    source = (ROOT / page).read_text(encoding="utf-8")
    called = set(re.findall(r"""['"`](/(?:api|stochastica)/[a-z0-9/-]*[a-z0-9])['"`]""", source))
    assert not {path for path in called if not is_routed(path) and not (ROOT / path.lstrip("/")).exists()}


@pytest.mark.parametrize("path", MARKDOWN, ids=lambda p: str(p.relative_to(ROOT)))
def test_documentation_links_and_commands_resolve(path):
    text = path.read_text(encoding="utf-8")
    links = re.findall(r"\]\((?!https?:|mailto:|#)([^)#\s]+)", text)
    assert not [link for link in links if not (path.parent / link).exists()]
    commands = set(re.findall(r"(?:^|`)make ([a-z][a-z0-9-]*)", text, re.M))
    assert not commands - TARGETS
    files = set(re.findall(r"(?:bash|python3?|sudo python) ((?:scripts|os)/[\w./-]+\.(?:sh|py))", text))
    assert not [name for name in files if not (ROOT / name).exists()]


@pytest.mark.parametrize("path", MARKDOWN, ids=lambda p: str(p.relative_to(ROOT)))
def test_documented_api_routes_exist(path):
    text = path.read_text(encoding="utf-8")
    documented = set(re.findall(r"`?(?:GET|POST) `?(/api/[a-z0-9/-]*[a-z0-9])", text))
    assert not {route for route in documented if not is_routed(route)}


def test_every_doc_is_reachable_from_the_index():
    index = (ROOT / "docs/README.md").read_text(encoding="utf-8")
    assert not [p.name for p in (ROOT / "docs").glob("*.md") if p.name != "README.md" and f"({p.name})" not in index]


def test_make_targets_run_files_that_exist():
    recipe = (ROOT / "Makefile").read_text()
    files = set(re.findall(r"\b((?:scripts|os)/[\w./-]+\.(?:sh|py))", recipe))
    assert files and not [name for name in files if not (ROOT / name).exists()]


def test_operator_actions_point_at_real_scripts():
    assert not [script for script, _ in routes.ACTIONS.values() if not (ROOT / script).exists()]


def test_packaged_versions_agree():
    package = (ROOT / "os/buildroot-external/package/aether-control/aether-control.mk").read_text()
    assert f"AETHER_CONTROL_VERSION = {aether.__version__}\n" in package


def test_appliance_service_binds_to_loopback_only():
    overlay = ROOT / "os/buildroot-external/board/aether/rootfs-overlay"
    launcher = (overlay / "usr/bin/aether-control").read_text()
    unit = (overlay / "etc/systemd/system/aether-control.service").read_text()
    assert "AETHER_API_HOST=127.0.0.1" in launcher
    assert "Environment=AETHER_API_HOST=127.0.0.1" in unit
    assert "0.0.0.0" not in launcher + unit
    assert "AETHER_QEMU_GUEST_TEST" not in launcher + unit


def test_every_listed_make_target_is_defined():
    makefile = (ROOT / "Makefile").read_text()
    phony = set(re.search(r"^\.PHONY: (.*)$", makefile, re.M).group(1).split())
    assert phony == TARGETS
