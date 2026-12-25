import { phone, page, api, h, go, part, facts, state, table, empty, press, form, notice, can, when, plain, size, mib, chart, ago } from '../core.js';

page('readings', { group: 'Watch', title: 'Readings', about: 'One reading a second for this computer and every running machine, for ten minutes.', words: 'monitoring metrics cpu memory network disk prometheus graph' }, async view => {
  view.actions.append(h('a', { class: 'button', href: '/metrics' }, 'For Prometheus'));
  const rate = value => size(value) + '/s';
  view.add(view.live(() => api('pulse'), ({ host, guests }) => h('div', { class: 'stack wide' }, h('div', { class: 'halves' }, part('Processor', chart(host, [['cpu', host.at(-1)?.cpu_is_own ? 'AETHER’s part' : 'Processor']], { top: 100, unit: '%' })), part('Memory', chart(host, [['memory_mib', 'In use']], { top: host.at(-1)?.memory_total_mib, format: mib })), part('Network', chart(host, [['received_bps', 'Received'], ['sent_bps', 'Sent']], { format: rate }))),
    Object.keys(guests).length > 0 && part('Machines', h('div', { class: 'halves' }, Object.entries(guests).map(([id, rows]) => h('div', {}, h('h3', {}, h('a', { href: `#/machines/${id}/readings` }, id)), chart(rows, [['cpu', 'Processor']], { unit: '%' })))))), 2));
});

page('alerts', { group: 'Watch', title: 'Alerts', about: 'What needs you, and what to do about it.', words: 'warning notify webhook slack slo objective runbook' }, async view => {
  view.add(view.live(() => api('alerts'), ({ active, past, objectives: goal }) => h('div', { class: 'stack wide' }, part('Now', active.length ? active.map(one => h('div', { class: 'sheet', style: 'margin-bottom:.75rem' }, h('h3', {}, state(one.name, 'bad')), h('p', {}, `${one.subject}: ${one.text}`), h('p', { class: 'soft' }, one.do), h('p', { class: 'soft small' }, 'Since ', when(one.since)))) : h('p', {}, 'Nothing needs you.')),
    h('div', { class: 'halves' }, part('What the API promises', goal.answers ? facts({ 'Answers in the last hour': goal.answers, Succeeded: `${goal.succeeded_percent}% (goal ${goal.goal_percent}%)`, 'Slowest 1 in 20': `${goal.slowest_5_percent_ms} ms (goal ${goal.goal_ms} ms)` }) : h('p', { class: 'soft' }, 'Not enough answers yet.')), part('Send them somewhere', h('p', { class: 'soft', style: 'margin-bottom:.75rem' }, 'Slack, Discord and anything else that takes a JSON message.'), can('admin') && go('Choose where', 'settings'))),
    part('Earlier', table([['When', one => when(one.at)], ['What', one => plain(one.name)], ['', one => (one.what === 'started' ? 'began' : 'ended')], ['About', one => `${one.subject}: ${one.text}`]], past, 'None.'))), 5));
});

page('usage', { group: 'Watch', title: 'Usage and energy', about: 'What each machine has used since it was made.', words: 'billing cost carbon co2 power joules accounting' }, async view => {
  view.add(view.live(() => api('usage'), one => h('div', { class: 'stack' }, table([['Machine', ([id]) => h('a', { href: `#/machines/${id}/readings` }, id)], ['Processor time', ([, used]) => `${Math.round(used.cpu_seconds)} s`, 'num'], ['Energy', ([, used]) => (used.joules != null ? `${(used.joules / 3600).toFixed(2)} Wh` : ''), 'num'], ['CO₂', ([, used]) => (used.grams_co2 != null ? `${used.grams_co2} g` : ''), 'num'], ['Since', ([, used]) => when(used.since)]], Object.entries(one.guests), 'Nothing has run yet.'), h('p', { class: 'soft small' }, `Energy comes from: ${one.energy_source}. CO₂ needs the figure for your electricity, under Settings. Totals are written to the signed ledger every hour.`)), 5));
});

page('tracing', { group: 'Watch', title: 'Traces', about: 'Each request and job, step by step. They can go to any OpenTelemetry collector.', words: 'opentelemetry otlp jaeger tempo spans' }, async view => {
  view.add(view.live(() => api('tracing'), one => h('div', { class: 'stack' }, h('p', { class: 'soft' }, one.endpoint ? `Sent to ${one.endpoint}: ${one.sent}. Lost: ${one.lost}.` : 'They stay here. Give a collector’s address under Settings to send them on.'), table([['When', span => when(span.at)], ['What', span => span.name], ['Took', span => `${span.ms} ms`, 'num'], ['Result', span => state(span.ok ? 'fine' : 'failed', span.ok ? 'run' : 'bad')], ['Trace', span => h('code', {}, span.trace.slice(0, 12))]], one.recent.slice(0, 100), 'None yet.')), 3));
});

page('diagnostics', { group: 'Watch', title: 'Diagnostics', about: 'Every part of AETHER looks at itself. Some can be repaired here.', words: 'health check repair status problem' }, async view => {
  const box = view.live(async () => ({ all: await api('diagnostics'), advice: can('viewer') || (await api('me')).open ? await api('meta/assessment') : null }), ({ all, advice }) => h('div', { class: 'stack wide' }, table([['Part', one => plain(one.name)], ['State', one => state(one.status)], ['What it says', one => one.detail], ['', one => one.repair && can('operator') && press('Repair', async () => { await api('diagnostics/repair', { target: one.repair.target || one.repair }); box.again(); notice('Repaired.', 'good'); }), 'acts']], all.checks),
    advice?.findings?.length > 0 && part('Advice', h('ul', { class: 'stack' }, advice.findings.map(one => h('li', {}, one.message))))), 6);
  view.add(box);
});

page('hardware', { group: 'Watch', title: 'Hardware', about: 'What this computer is made of, and what can be given to machines.', words: 'cpu gpu topology numa cache pci vfio mig isa avx sve device' }, async view => {
  view.add(view.live(async () => { const [host, map, isa, devices, room] = await Promise.all(['host', 'topology', 'cpu/features', 'host/devices', 'resources'].map(name => api(name))); return { host, map, isa, devices, room }; }, ({ host, map, isa, devices, room }) => h('div', { class: 'halves' },
    part('Computer', facts({ System: host.platform, Kind: host.machine, 'Processor threads': host.cpu_count, Cores: map.physical_cores_observed, Memory: size(host.memory_bytes.MemTotal), Load: host.load_average?.map(value => value.toFixed(2)).join(', ') })),
    part('It can', h('ul', {}, Object.entries({ kvm: 'Run machines at full speed (KVM)', iommu: 'Keep given devices apart (IOMMU)', vfio: 'Give real devices to machines (VFIO)', vulkan: 'Compute on graphics (Vulkan)', nvidia: 'NVIDIA graphics', rocm: 'AMD graphics (ROCm)', tpm: 'Security chip (TPM)', ebpf_btf: 'Watch the kernel (eBPF)', realtime_kernel_hint: 'Keep exact time (real-time kernel)' }).map(([key, name]) => h('li', {}, state(host.capabilities[key] ? 'present' : 'missing', host.capabilities[key] ? 'run' : ''), ' ', name)))),
    part('Processor extras', h('p', {}, isa.recognized_isa.map(one => one.name).join(', ') || 'None that AETHER knows.')),
    part('Caches', table([['Level', one => `${one.level} ${one.type || ''}`], ['Size', one => size(one.size_bytes), 'num'], ['Shared by threads', one => (one.shared_cpu_ids || []).join(', ')]], map.caches, 'They cannot be read here.')),
    part('Devices', table([['Address', one => h('code', {}, one.address)], ['Kind', one => one.kind], ['Driver', one => one.driver], ['Group', one => one.iommu_group ?? '', 'num']], devices.devices, 'None can be read.'), h('p', { class: 'soft small', style: 'margin-top:.6rem' }, 'To give one to a machine: sudo aether host assign ADDRESS, then name it under the machine’s Hardware.')),
    part('Best place for a machine', placement())), 20));
});
function placement() {
  const said = h('div');
  return h('div', { class: 'stack' }, form({ workload: { title: 'Kind of work', choices: { balanced: 'Balanced', latency: 'Must answer quickly', throughput: 'Must get much done', background: 'Can wait' } }, vcpu_count: { title: 'Processors', kind: 'number', value: 1, low: 1, high: 64 }, memory_mib: { title: 'Memory, MiB', kind: 'number', value: 1024, low: 128, high: 65536 } }, 'Advise me', async values => { const plan = await api('placement/plan', values); said.replaceChildren(h('p', {}, plan.feasible ? `Use processor threads ${plan.selected_cpu_ids.join(', ')}.` : 'It does not fit.'), h('p', { class: 'soft small' }, plan.reason || (plan.reasons || []).join(' '))); }, { look: '' }), said);
}

if (phone) page('phone', { group: 'Watch', title: 'This phone', about: 'Test the real processor, memory, graphics, sensors, battery and security chip, and get a report the phone signs.', words: 'sensor battery thermal device lab benchmark' }, async view => {
  view.actions.append(press('Test this phone', async () => phone.device(), 'main'));
  view.add(h('p', { class: 'soft', style: 'max-width:44rem' }, 'It opens beside the console, works without the internet, and takes about a minute. Nothing leaves the phone unless you send it.'));
});
