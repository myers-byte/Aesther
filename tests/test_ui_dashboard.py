from pathlib import Path


def test_dashboard_resource_navigation_has_a_real_target():
    dashboard = Path(__file__).resolve().parents[1] / "ui" / "index.html"
    source = dashboard.read_text(encoding="utf-8")
    assert '<a href="#resources">Resources</a>' in source
    assert '<section id="resources"' in source
    assert 'id="resource-data"' in source
    assert "$('resource-data').textContent=JSON.stringify(r,null,2);" in source


def test_dashboard_describes_worker_retries_and_read_only_cgroup_view():
    dashboard = Path(__file__).resolve().parents[1] / "ui" / "index.html"
    source = dashboard.read_text(encoding="utf-8")
    assert "persisted dead-letter streams" in source
    assert "Docker Compose applies fixed per-service CPU, memory and PID ceilings" in source
    assert "does not mutate host cgroups" in source


def test_shared_docker_context_keeps_control_center_build_inputs():
    root = Path(__file__).resolve().parents[1]
    ignored = (root / ".dockerignore").read_text(encoding="utf-8")
    for required in ("src/", "ui/", "stochastica/"):
        assert required not in ignored.splitlines()
