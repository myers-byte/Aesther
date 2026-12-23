import subprocess
import textwrap
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_harvester_uses_only_os_csprng_and_chunks_large_requests():
    source = ROOT / "stochastica/harvester-secure.js"
    harness = textwrap.dedent(r"""
      const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
      const calls=[];const crypto={getRandomValues(a){calls.push(a.length);a.fill(7);return a;},subtle:{}};
      const window={crypto};vm.runInNewContext(fs.readFileSync(process.argv[1],'utf8'),{window,Uint8Array,Number,RangeError,Error,TextEncoder,Object});
      const out=window.StochasticaHarvester.bytes(140000);
      assert.equal(out.length,140000);assert.deepEqual(calls,[65536,65536,8928]);
      assert.throws(()=>window.StochasticaHarvester.bytes(65537*256),/16 MiB/);
      assert.equal(window.StochasticaHarvester.entropyCredit,'OS CSPRNG only; sensor/timing credit = 0');
      console.log('HARVESTER v2 checks passed');
    """)
    result = subprocess.run(["node", "-e", harness, str(source)], cwd=ROOT, text=True, capture_output=True)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "checks passed" in result.stdout
