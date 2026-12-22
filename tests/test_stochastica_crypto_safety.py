from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_active_vaults_do_not_release_sensor_pool_material_as_keys_or_otps():
    convergence = (ROOT / "stochastica/engines/convergence.html").read_text()
    autonomous = (ROOT / "stochastica/engines/autonomous.html").read_text()
    c = convergence[convergence.index("async function releaseKey") : convergence.index("$('bPol')")]
    a = autonomous[autonomous.index("async function releaseKey") : autonomous.index("/* ============ RULE VM")]
    assert "crypto.getRandomValues(new Uint8Array(32))" in c
    assert "crypto.getRandomValues(new Uint8Array(32))" in a
    assert "drain(256)" not in c and "drain(32)" not in a
    assert "drain(24)" not in c and "drain(3)" not in a
    assert "navigator.clipboard.writeText" not in a
    assert "OS-CSPRNG OTP" in c and "OS-CSPRNG OTP" in a


def test_secure_crypto_lab_loads_harvester_v2():
    page = (ROOT / "stochastica/secure-rng.html").read_text()
    provider = (ROOT / "stochastica/harvester-secure.js").read_text()
    assert '<script src="harvester-secure.js"></script>' in page
    assert "StochasticaHarvester.bytes" in page
    assert "crypto.getRandomValues" in provider
    assert "sensor/timing credit = 0" in provider
