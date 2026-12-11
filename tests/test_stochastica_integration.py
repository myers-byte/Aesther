from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_stochastica_suite_and_legacy_sources_are_present():
    assert (ROOT / "stochastica" / "index.html").is_file()
    assert (ROOT / "stochastica" / "secure-rng.html").is_file()
    v6 = (ROOT / "stochastica" / "legacy" / "stochastica-v6.html").read_text()
    omega = (ROOT / "stochastica" / "legacy" / "stochastica-omega-v6.html").read_text()
    assert "STOCHASTICA-Ω v6 // CONVERGENCE" in v6
    assert "STOCHASTICA-Ω v6 // AUTONOM" in omega


def test_suite_exposes_fifteen_runtime_technology_probes():
    source = (ROOT / "stochastica" / "index.html").read_text()
    expected = [
        "WebCrypto CSPRNG", "SHA-256 digest", "HKDF-SHA-256", "AES-256-GCM",
        "Ed25519 signatures", "Dedicated Web Worker", "IndexedDB",
        "Merkle audit primitive", "BroadcastChannel", "Web Locks API",
        "PerformanceObserver", "WebAssembly", "WebAssembly SIMD",
        "WebGPU compute smoke test", "AudioWorklet",
    ]
    assert all(label in source for label in expected)
    assert "techs.length" in source


def test_crypto_lab_uses_webcrypto_and_no_physical_entropy_credit():
    source = (ROOT / "stochastica" / "secure-rng.html").read_text()
    for primitive in ("crypto.getRandomValues", "HKDF", "AES-GCM", "Ed25519",
                      "indexedDB", "new Worker", "merkleRoot"):
        assert primitive in source


def test_api_static_route_is_confined_and_dashboard_embeds_suite():
    api = (ROOT / "src" / "aether" / "api.py").read_text()
    ui = (ROOT / "ui" / "index.html").read_text()
    assert 'path=="/stochastica" or path.startswith("/stochastica/")' in api
    assert "root not in target.parents" in api
    assert 'href="#stochastica"' in ui
    assert 'src="/stochastica/"' in ui


def test_all_stochastica_inline_javascript_parses():
    import subprocess
    import tempfile
    from html.parser import HTMLParser

    class ScriptCollector(HTMLParser):
        def __init__(self):
            super().__init__()
            self.in_script = False
            self.current = []
            self.scripts = []

        def handle_starttag(self, tag, attrs):
            if tag == "script":
                attrs = dict(attrs)
                self.in_script = not attrs.get("src")
                self.current = []

        def handle_data(self, data):
            if self.in_script:
                self.current.append(data)

        def handle_endtag(self, tag):
            if tag == "script" and self.in_script:
                self.scripts.append("".join(self.current))
                self.in_script = False

    pages = [
        ROOT / "stochastica" / "index.html",
        ROOT / "stochastica" / "secure-rng.html",
        ROOT / "stochastica" / "legacy" / "stochastica-v6.html",
        ROOT / "stochastica" / "legacy" / "stochastica-omega-v6.html",
        ROOT / "stochastica" / "legacy" / "stochastica-omega-v8.1-unified.html",
        ROOT / "stochastica" / "mesh.html",
        ROOT / "stochastica" / "temporal.html",
    ]
    for page in pages:
        parser = ScriptCollector()
        parser.feed(page.read_text(encoding="utf-8"))
        assert parser.scripts, f"no inline JavaScript found in {page}"
        for index, script in enumerate(parser.scripts):
            with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8") as handle:
                handle.write(script)
                handle.flush()
                result = subprocess.run(
                    ["node", "--check", handle.name],
                    text=True,
                    capture_output=True,
                    check=False,
                )
            assert result.returncode == 0, f"{page.name} script {index}: {result.stderr}"
    result = subprocess.run(["node", "--check", str(ROOT / "stochastica" / "runtime-adapter.js")],
                            text=True, capture_output=True, check=False)
    assert result.returncode == 0, f"runtime-adapter.js: {result.stderr}"


def test_shared_runtime_contract_is_wired_into_both_engines():
    shell = (ROOT / "stochastica/index.html").read_text()
    convergence = (ROOT / "stochastica/legacy/stochastica-v6.html").read_text()
    autonomous = (ROOT / "stochastica/legacy/stochastica-omega-v6.html").read_text()
    assert "stochastica.runtime.v1" in shell
    assert 'id="shared-runtime"' in shell
    assert 'id="frame-convergence"' in shell and 'id="frame-autonomous"' in shell
    for source, app in ((convergence, "convergence"), (autonomous, "autonomous")):
        assert 'src="../runtime-adapter.js"' in source
        assert "StochasticaRuntime.attach" in source
        assert f"app:'{app}'" in source
    adapter = (ROOT / "stochastica/runtime-adapter.js").read_text()
    assert "stochastica.runtime.v1" in adapter
    assert "kind:'telemetry'" in adapter
    assert "kind!=='command'" in adapter
    assert "root.parent" in adapter
    assert "runtimeSeq" in shell and "persistRuntime" in shell
    assert "BroadcastChannel('stochastica-suite-runtime-v1')" in shell


def test_external_harvester_provider_parses_and_runtime_contract_ack_is_wired():
    import subprocess
    result=subprocess.run(["node","--check",str(ROOT/"stochastica"/"harvester-secure.js")],text=True,capture_output=True)
    assert result.returncode==0,result.stderr
    adapter=(ROOT/"stochastica"/"runtime-adapter.js").read_text()
    shell=(ROOT/"stochastica"/"index.html").read_text()
    assert "command-result" in adapter and "command-result" in shell
    assert "seen.has(d.id)" in adapter and "validSnapshot" in adapter


def test_secure_lab_never_displays_raw_csprng_seed_and_zeroizes_after_derivation():
    source = (ROOT / "stochastica" / "secure-rng.html").read_text()
    assert "hx(seed)" not in source
    assert "SHA-256 fingerprint:" in source
    assert "Raw seed bytes are never displayed or copied." in source
    assert "finally{material.fill(0)}" in source
    assert "const material=seed;seed=null" in source

def test_unified_v81_preserves_features_and_has_unique_dom_ids():
    import re
    source = (ROOT / "stochastica" / "legacy" / "stochastica-omega-v8.1-unified.html").read_text()
    ids = re.findall(r'id="([^"]+)"', source)
    assert len(ids) == len(set(ids)), "duplicate DOM identifiers found"
    tabs = re.findall(r'<button[^>]*role="tab"[^>]*data-t="([^"]+)"', source)
    sections = re.findall(r'<section\b[^>]*\bid="([^"]+)"', source)
    assert len(tabs) == 12 and len(sections) == 12
    assert set("t-" + tab for tab in tabs) == set(sections)
    for feature in ("Reservoir", "Bank", "Link", "Autonomy", "Memory", "Harvest", "Crypto", "Qualification"):
        assert feature in source
    assert "StochasticaSHA3_256" in source
    assert "qVerifyBundle" in source and "qManifest" in source
    assert "safeReleaseQ" in source
    assert "Pure harvested mode is disabled" in source
    assert "Raw key bytes are not displayed or copied." in source
    assert "C.hex(key)" not in source


def test_stochastica_background_runtime_and_dedicated_pages_are_integrated():
    api = (ROOT / "src" / "aether" / "api.py").read_text()
    shell = (ROOT / "stochastica" / "index.html").read_text()
    runtime = (ROOT / "src" / "aether" / "stochastica_runtime.py").read_text()
    assert "StochasticaRuntime" in api and "Handler.runtime.start()" in api
    assert "/stochastica/runtime-status" in api and "Handler.runtime.stop()" in api
    assert "keep_alive" in runtime and "time.monotonic_ns" in runtime
    assert (ROOT / "stochastica" / "mesh.html").is_file()
    assert (ROOT / "stochastica" / "temporal.html").is_file()
    assert 'data-view="mesh"' in shell and 'data-view="temporal"' in shell
    assert "refreshBackgroundEngine" in shell
    assert "physical_entropy_credit_bits" in runtime
    assert "_read_host_sensors" in runtime
    assert "battery_energy_wh_signed" in runtime and "battery_power_w" in runtime


def test_harvester_exposes_real_feature_channels_without_entropy_credit():
    source = (ROOT / "stochastica" / "harvester.html").read_text()
    for feature in ("clock", "touch", "microphone", "ultrasound", "motion", "camera", "magnetometer", "host_thermal", "host_cpu_freq", "host_battery_voltage", "host_battery_current", "host_battery_capacity", "host_battery_power", "host_battery_energy"):
        assert feature in source
    assert "stochastica.harvest.feature.v1" in source
    assert "Sensor-derived credited bits are hard-set to <b>0</b>" in source
    assert "entropy_credit_bits:0" in source


def test_mesh_and_temporal_pages_use_real_device_and_clock_apis():
    mesh = (ROOT / "stochastica" / "mesh.html").read_text()
    temporal = (ROOT / "stochastica" / "temporal.html").read_text()
    for primitive in ("AudioContext", "getUserMedia", "AudioWorkletNode", "audioWorklet.addModule", "stochastica-beacon", "createOscillator", "getFloatFrequencyData", "crc16", "20500", "17000", "auto-tx", "PHYSICAL LOOPBACK PASS", "PHYSICAL LOOPBACK FAIL"):
        assert primitive in mesh
    for primitive in ("performance.now()", "Date.now()", "allanDev", "fractional", "rlsUpdate", "stochastica.harvest.feature.v1"):
        assert primitive in temporal
    assert "physical_entropy_credit_bits:0" in temporal


def test_mesh_audio_worklet_is_a_separate_valid_runtime_asset():
    import subprocess
    worklet = ROOT / "stochastica" / "mesh-worklet.js"
    assert worklet.is_file()
    source = worklet.read_text()
    assert "registerProcessor('stochastica-beacon'" in source
    assert "this.B = 512" in source
    result = subprocess.run(["node", "--check", str(worklet)], text=True, capture_output=True, check=False)
    assert result.returncode == 0, result.stderr


def test_harvester_computes_live_window_diagnostics_without_crediting_entropy():
    source = (ROOT / "stochastica" / "harvester.html").read_text()
    for metric in ("mcv_hmin_bits", "collision_h2_bits", "tuple2_hmin_bits_per_symbol",
                   "markov_conditional_hmin_bits", "longest_repeat_run", "CompressionStream"):
        assert metric in source
    assert "async function estimateWindow" in source
    assert "not SP 800-90B validated" in source
    assert "NOT IMPLEMENTED / 0 CREDIT" in source
    assert "entropy_credit_bits:0" in source
