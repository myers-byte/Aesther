from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STO = ROOT / "stochastica"


def test_active_engines_are_safe_forks_and_originals_are_preserved():
    shell = (STO / "index.html").read_text()
    conv = (STO / "legacy/stochastica-v7-safe.html").read_text()
    auto = (STO / "legacy/stochastica-omega-v7-safe.html").read_text()
    assert 'src="legacy/stochastica-v7-safe.html"' in shell
    assert 'src="legacy/stochastica-omega-v7-safe.html"' in shell
    assert (STO / "legacy/stochastica-v6.html").exists()
    assert (STO / "legacy/stochastica-omega-v6.html").exists()
    assert "credit: 0" in conv
    assert "credited entropy rate · disabled" in conv
    assert "Physical-source cryptographic credit is disabled." in conv
    assert "return; await LED.ready" in conv
    assert 'id="bKeyG" disabled' in conv and 'id="bOtp" disabled' in conv
    assert "credit=0" in auto
    assert "return;await ready" in auto
    assert 'id="bKeyG" disabled' in auto and 'id="bOtp" disabled' in auto


def test_harvester_is_diagnostic_only_and_audit_is_serialized():
    page = (STO / "harvester.html").read_text()
    shell = (STO / "index.html").read_text()
    assert 'data-view="harvester"' in shell
    assert 'src="harvester.html"' in shell
    assert "Sensor-derived credited bits are hard-set to" in page
    assert "const lanes=Array.from({length:32}" in page
    assert "auditQueue=Promise.resolve()" in page
    assert "e.previous!==prev" in page
    assert "async function merkle64" in page
    assert "events.length%64===0" in page
    assert "merkleBatches.length===Math.floor(events.length/64)" in page
    assert "NIST SP 800-90B validation is claimed here" in page
    assert "Fortuna 32-pool generator" in page
    assert "crypto.getRandomValues(new Uint8Array(32))" in page
    assert "AES-256-CTR from physical pool" in page


def test_platform_matrix_contains_thirty_runtime_capabilities():
    shell = (STO / "index.html").read_text()
    assert "SharedArrayBuffer + Atomics" in shell
    assert "Origin Private File System" in shell
    assert "WebCodecs video configuration" in shell
    assert "Worker transferable buffer" in shell
    start = shell.index("const techs=[")
    run_probes = shell.index("async function runProbes", start)
    end = shell.rindex("];", start, run_probes)
    entries = [line for line in shell[start:end].splitlines() if line.strip().startswith("['")]
    assert len(entries) == 30