from pathlib import Path
import subprocess
import textwrap


ROOT = Path(__file__).resolve().parents[1]


def test_shared_runtime_adapter_behaviour_in_node():
    adapter = ROOT / "stochastica" / "runtime-adapter.js"
    harness = textwrap.dedent(
        r"""
        const fs = require('node:fs');
        const vm = require('node:vm');
        const source = fs.readFileSync(process.argv[1], 'utf8');
        const outbound = [];
        let receive;
        let intervalMs;
        const parent = { postMessage: (data, origin) => outbound.push({data, origin}) };
        const root = {
          parent,
          location: { origin: 'https://aether.test' },
          addEventListener: (name, callback) => { if (name === 'message') receive = callback; },
          setInterval: (_callback, ms) => { intervalMs = ms; return 1; },
          Date,
        };
        const context = { window: root, Object, TypeError };
        vm.runInNewContext(source, context, { filename: 'runtime-adapter.js' });
        let command = null;
        let reads = 0;
        const timer = root.StochasticaRuntime.attach({
          app: 'convergence',
          read: () => ({ tick: ++reads, state: 'ok' }),
          command: action => { command = action; },
        });
        if (timer !== 1 || intervalMs !== 1000) throw new Error('unexpected telemetry cadence');
        if (outbound.length !== 1) throw new Error('initial telemetry was not published');
        const message = outbound[0];
        if (message.origin !== 'https://aether.test') throw new Error('telemetry origin mismatch');
        if (message.data.protocol !== 'stochastica.runtime.v1' ||
            message.data.kind !== 'telemetry' ||
            message.data.app !== 'convergence' ||
            message.data.seq !== 1 ||
            message.data.payload.tick !== 1) throw new Error('telemetry envelope invalid');
        const payload = action => ({
          source: parent,
          origin: 'https://aether.test',
          data: { protocol: 'stochastica.runtime.v1', kind: 'command', id: 'test-id', action },
        });
        receive(payload('arm'));
        if (command !== 'arm') throw new Error('valid arm command was not delivered');
        command = null;
        receive({ ...payload('disarm'), origin: 'https://attacker.test' });
        if (command !== null) throw new Error('cross-origin command was accepted');
        receive({ ...payload('disarm'), source: {} });
        if (command !== null) throw new Error('non-parent command was accepted');
        receive({ ...payload('shutdown') });
        if (command !== null) throw new Error('unknown command was accepted');
        receive({ ...payload('disarm'), data: { ...payload('disarm').data, id: 7 } });
        if (command !== null) throw new Error('invalid command identifier was accepted');
        receive(payload('disarm'));
        if (command !== 'disarm') throw new Error('valid disarm command was not delivered');
        console.log('runtime adapter behavioral checks passed');
        """
    )
    result = subprocess.run(
        ["node", "-e", harness, str(adapter)],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "behavioral checks passed" in result.stdout
