from pathlib import Path


def test_dashboard_resource_navigation_has_a_real_target():
    dashboard = Path(__file__).resolve().parents[1] / "ui" / "index.html"
    source = dashboard.read_text(encoding="utf-8")
    assert '<a href="#resources">Resources</a>' in source
    assert '<section id="resources"' in source
    assert 'id="resource-data"' in source
    assert "$('resource-data').textContent=JSON.stringify(r,null,2);" in source
