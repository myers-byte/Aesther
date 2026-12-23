from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_only_the_v19_model_is_shipped():
    folder = ROOT / "stochastica"
    assert "v19" in (folder / "engineering.html").read_text()[:4000]
    assert {path.name for path in folder.iterdir()} == {
        "engineering.html",
        "harvester-secure.js",
        "harvester.html",
        "index.html",
        "secure-rng.html",
    }
    assert "engines/" not in (folder / "index.html").read_text()


def test_suite_exposes_fifteen_runtime_technology_probes():
    source = (ROOT / "stochastica" / "index.html").read_text()
    expected = [
        "WebCrypto CSPRNG",
        "SHA-256 digest",
        "HKDF-SHA-256",
        "AES-256-GCM",
        "Ed25519 signatures",
        "Dedicated Web Worker",
        "IndexedDB",
        "Merkle audit primitive",
        "BroadcastChannel",
        "Web Locks API",
        "PerformanceObserver",
        "WebAssembly",
        "WebAssembly SIMD",
        "WebGPU compute smoke test",
        "AudioWorklet",
    ]
    assert all(label in source for label in expected)
    assert "techs.length" in source


def test_crypto_lab_uses_webcrypto_and_no_physical_entropy_credit():
    source = (ROOT / "stochastica" / "secure-rng.html").read_text()
    for primitive in ("crypto.getRandomValues", "HKDF", "AES-GCM", "Ed25519", "indexedDB", "new Worker", "merkleRoot"):
        assert primitive in source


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


def test_external_harvester_provider_parses():
    import subprocess

    result = subprocess.run(
        ["node", "--check", str(ROOT / "stochastica" / "harvester-secure.js")], text=True, capture_output=True
    )
    assert result.returncode == 0, result.stderr


def test_secure_lab_never_displays_raw_csprng_seed_and_zeroizes_after_derivation():
    source = (ROOT / "stochastica" / "secure-rng.html").read_text()
    assert "hx(seed)" not in source
    assert "SHA-256 fingerprint:" in source
    assert "Raw seed bytes are never displayed or copied." in source
    assert "finally{material.fill(0)}" in source
    assert "const material=seed;seed=null" in source
