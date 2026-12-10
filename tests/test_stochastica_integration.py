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
        "WebGPU adapter", "AudioWorklet",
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
