import { page, api, h, part, facts, table, empty, press, sure, askFor, notice, can, size, chart, state, form, go } from '../core.js';
import { lab } from '../live.js';

const base64 = async file => { const bytes = new Uint8Array(await file.arrayBuffer()); let text = ''; for (let at = 0; at < bytes.length; at += 32768) text += String.fromCharCode(...bytes.subarray(at, at + 32768)); return btoa(text); };

page('microkernel', { group: 'Kernels', title: 'Microkernel', about: 'A small operating system in Rust, written for AETHER. Every driver is a separate program: crash one, and it comes back.', words: 'rust capability kernel shell wasm webassembly driver files smp arm64 lab' }, async view => {
  const box = view.add(lab(view, 'microkernel', { title: 'Microkernel', power: can('operator'), types: can('operator') }));
  const now = view.live(() => api('labs'), ({ labs }) => {
    const one = labs.find(item => item.id === 'microkernel'), on = one.status === 'running';
    if (one.missing.length) return h('p', { class: 'wrong' }, one.missing.join('; '));
    const say = line => press(line, async () => box.type(line + '\r'));
    return h('div', { class: 'halves', style: 'margin-top:1.5rem' },
      part('Try these', on ? [h('div', { class: 'row' }, ['help', 'ls', 'run primes', 'run mandelbrot', 'run life', 'ps', 'apps', 'crash disk', 'date'].map(say)), h('p', { class: 'soft small', style: 'margin-top:.6rem' }, '“crash disk” kills the disk driver on purpose. The next “ls” works again. “run life” is worth a look; Ctrl C ends it.')] : h('p', { class: 'soft' }, 'Start it first.'),
        can('operator') && h('div', { class: 'row', style: 'margin-top:1rem' }, on ? press('Turn it off', async () => { await api('labs/stop', { id: 'microkernel' }); now.again(); }) : press('Give it an empty disk', async () => { if (await sure('Empty its disk?', 'Its files are gone for good.', 'Empty it')) { await api('labs/erase', { id: 'microkernel', confirmation: 'ERASE:microkernel' }); notice('Its disk is empty.', 'good'); } }))),
      part('Its files', on ? files(view) : h('p', { class: 'soft' }, 'They are on its own disk, and stay when it is off.')));
  }, 3);
  view.add(now);
});
function files(view) {
  const place = h('div', {}, 'Reading…'), id = 'microkernel';
  const load = async () => {
    const { files: list } = await api('labs/files', { id });
    place.replaceChildren(table([['Name', one => one.name], ['Size', one => size(one.bytes), 'num'], ['', one => press('Get it', async () => { const got = await api('labs/read', { id, name: one.name }); const data = Uint8Array.from(atob(got.content_base64), letter => letter.charCodeAt(0)); const link = h('a', { href: URL.createObjectURL(new Blob([data])), download: one.name }); link.click(); setTimeout(() => URL.revokeObjectURL(link.href), 5000); }), 'acts']], list, 'No files yet.'));
  };
  load().catch(error => place.replaceChildren(h('p', { class: 'wrong' }, error.message)));
  const chosen = h('input', { type: 'file', hidden: true, onchange: async () => { const file = chosen.files[0]; if (!file) return; try { await api('labs/write', { id, name: file.name.replace(/[^A-Za-z0-9._-]/g, '-'), content_base64: await base64(file) }); notice(`${file.name} is on its disk.`, 'good'); load(); } catch (error) { notice(error.message, 'bad'); } chosen.value = ''; } });
  return h('div', { class: 'stack' }, place, can('operator') && h('div', { class: 'row' }, press('Send a file', async () => chosen.click()), press('Look again', load, 'plain'), chosen), h('p', { class: 'soft small' }, 'A WebAssembly program (.wasm) you send can run at once: type “run” and its name.'));
}

page('lattice', { group: 'Kernels', title: 'Lattice', about: 'A hypervisor in Rust that boots straight on the processor. It runs hostile machines beside the microkernel, and shows each attack being stopped.', words: 'hypervisor el2 stage 2 isolation fork linux arm64 lab' }, async view => {
  view.add(lab(view, 'lattice', { title: 'Lattice', power: can('operator'), types: false }), h('p', { class: 'soft', style: 'margin-top:1rem;max-width:46rem' }, 'It works by itself for about half a minute and then turns off. “ended: ReachedOutside” means that a machine touched memory that is not its own, and was stopped there. “PASS: lattice” at the end means that every machine behaved as the design promises.'));
});

page('native', { group: 'Kernels', title: 'Native runtime', about: 'An experimental scheduler for signed, capability-limited work inside AETHER’s own process.', words: 'capsule genome mesh echo capability' }, async view => {
  view.add(view.live(() => api('native/status'), one => {
    if (!one.enabled) return empty('It is off.', can('admin') && go('Turn it on in Settings', 'settings'));
    return h('div', { class: 'halves' }, part('Now', facts({ Clock: one.kernel.clock, ...Object.fromEntries(Object.entries(one.kernel.stats).map(([name, value]) => [name.replaceAll('_', ' '), value])), 'Journal entries': one.audit_entries, Capsules: one.fabric.capsules.length }), can('operator') && h('div', { class: 'row', style: 'margin-top:1rem' }, press('Run what waits', async () => { const done = await api('native/step', { max_tasks: 100 }); notice(`${done.tasks_stepped} pieces of work were done.`); }), press('Bring it in line', () => api('native/reconcile', {})), press('Register the probe', async () => { const made = await api('native/genomes/register', { genome: { name: 'status-probe', entry: 'status-probe' } }); notice(`Registered ${made.name}.`, 'good'); }))),
      part('Room', table([['Kind', ([name]) => name], ['In use', ([, room]) => room.used, 'num'], ['Free', ([, room]) => room.free, 'num']], Object.entries(one.kernel.mesh))));
  }, 3));
});

page('stochastica', { group: 'Kernels', title: 'STOCHASTICA', about: 'A measuring and learning runtime for sensors, energy and noise.', words: 'reservoir harvester entropy sensor energy cognition' }, async view => {
  view.actions.append(h('a', { class: 'button main', href: '/stochastica/' }, 'Open its workspace'));
  view.add(view.live(() => api('diagnostics'), ({ stochastica: one }) => h('div', { class: 'halves' }, part('Runtime', facts({ State: state(one.state), Ticks: one.ticks, Period: `${one.period_ms} ms`, Running: `${Math.round(one.uptime_seconds)} s`, 'Next beat, predicted': one.temporal_model && `${one.temporal_model.predicted_interval_ms?.toFixed(1)} ms`, 'Off by': one.temporal_model && `${one.temporal_model.prediction_error_ms?.toFixed(2)} ms` })),
    part('Sensors of this computer', facts({ Temperatures: one.host_sensors.thermal_c.map(value => `${value} °C`).join(', ') || 'None can be read', Battery: one.host_sensors.battery_capacity_pct != null ? `${one.host_sensors.battery_capacity_pct}%` : 'None', Harvester: one.energy_harvester.status.toLowerCase().replaceAll('_', ' ') }))), 2));
});
