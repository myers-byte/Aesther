import { phone, page, api, h, go, part, facts, state, table, empty, press, sure, askFor, form, notice, job, follow, plain, when, size, mib, short, chart, can, dialog } from '../core.js';
import { terminal, screen } from '../live.js';
import { track } from './start.js';

const act = (id, action, body = {}) => api(`vms/${id}/${action}`, body);
const live = one => ['running', 'paused'].includes(one.status);

export function power(one, again) {
  if (!can('operator')) return [];
  const run = (label, action, look = '') => press(label, async () => { await act(one.id, action, action === 'start' && one.memory_mib ? { memory_mib: one.memory_mib, cpus: one.cpus } : {}); again?.(); }, look);
  if (one.status === 'running') return [run('Pause', 'pause'), run('Stop', 'stop')];
  if (one.status === 'paused') return [run('Go on', 'resume', 'main'), run('Stop', 'stop')];
  return [run('Start', 'start', 'main')];
}

// --- all machines -------------------------------------------------------------

page('machines', { group: 'Machines', title: 'Machines', about: 'Whole computers in software. Each has its own disk, memory and network.', words: 'vm virtual kvm qemu guest linux ubuntu debian console terminal screen' }, async (view, id, tab) => {
  if (id === 'new') return create(view);
  if (id) return machine(view, id, tab);
  if (can('operator')) view.actions.append(go('New machine', 'machines/new', 'main'));
  const list = view.live(async () => { const [fleet, pulse, { jobs }] = await Promise.all([api('vms'), api('pulse'), api('jobs')]); return { fleet, pulse, made: jobs.find(one => one.kind === 'machine_up') }; }, ({ fleet, pulse, made }) => {
    const budget = fleet.resource_budget, shown = fleet.instances.filter(one => one.id !== 'default' || one.memory_mib);
    // The last attempt stays here until it works, because a notice goes away by itself.
    const working = made && ['queued', 'running'].includes(made.status), failed = made?.status === 'failed' && Date.now() / 1000 - made.finished < 86400;
    return [(working || failed) && h('div', { class: 'sheet', style: 'margin-bottom:1.25rem', role: 'status' }, h('p', {}, working ? 'A machine is being made. The first of its kind takes longer, because the system is downloaded.' : `The last machine could not be made. ${made.error}`), h('p', { class: 'small', style: 'margin-top:.5rem' }, h('a', { href: '#/jobs' }, 'See it in Jobs'))),
    table([
      ['Name', one => h('a', { href: `#/machines/${one.id}` }, one.id)],
      ['State', one => state(one.status)],
      ['Processor', one => { const now = pulse.guests[one.id]?.at(-1); return now ? `${Math.round(now.cpu)}%` : ''; }, 'num'],
      ['Memory', one => (one.memory_mib ? mib(one.memory_mib) : ''), 'num'],
      ['Processors', one => one.cpus || '', 'num'],
      ['', one => power(one, () => list.again()), 'acts'],
    ], shown, empty('You have no machines yet. A new one takes a minute or two: AETHER downloads the system from its publisher, checks it and starts it.', can('operator') && go('Make the first machine', 'machines/new', 'main'))),
    h('p', { class: 'soft small', style: 'margin-top:1rem' }, `${mib(budget.allocated_memory_mib)} of ${mib(budget.max_memory_mib)} memory and ${budget.allocated_vcpus} of ${budget.max_vcpus} processors are given out. `, can('admin') && h('a', { href: '#/settings' }, 'Change the limits'))];
  });
  view.add(list);
});

async function create(view) {
  const { images, systems } = await api('images'), networks = (await api('networks')).networks;
  view.root.querySelector('.head').replaceWith(h('div', { class: 'head' }, h('div', {}, h('h1', {}, 'New machine'), h('p', {}, 'Choose a system. Everything else has a sensible start.'))));
  const kept = Object.entries(images);
  const choices = { ...Object.fromEntries(Object.entries(systems).filter(([, one]) => one.how === 'cloud').map(([key, one]) => [key, one.title])), ...Object.fromEntries(kept.filter(([, one]) => !systems[one.name]).map(([digest, one]) => [digest, `${one.name} (yours)`])) };
  const fields = {
    os: { title: 'System', choices, value: phone ? 'alpine' : 'debian', help: 'Your own discs and images: see Operating systems.' },
    name: { title: 'Name', need: true, holder: 'web', help: 'Lower-case letters, digits and dashes.' },
    memory_mib: { title: 'Memory, MiB', kind: 'number', value: phone ? 768 : 2048, low: 512, high: 65536 },
    cpus: { title: 'Processors', kind: 'number', value: 2, low: 1, high: 64 },
    disk_gib: { title: 'Disk, GiB', kind: 'number', value: 20, low: 4, high: 512, help: 'It only takes the room it really uses.' },
    packages: { title: 'Install at the first start', holder: 'nginx git', help: 'Names, separated by spaces.' },
    run: { title: 'Then run', kind: 'long', rows: 3, holder: 'systemctl enable --now nginx', help: 'Shell commands, one on each line.' },
    ssh_key: { title: 'Your SSH key', holder: 'ssh-ed25519 AAAA…', help: 'Not needed for the console here.' },
    gpu: { title: 'Give it a screen', kind: 'switch', help: 'For desktops and installers. The console works without.' },
    isolated: { title: 'Cut it off from the internet', kind: 'switch' },
    network: { title: 'Private network', choices: { '': 'None', ...Object.fromEntries(networks.map(one => [one.name, one.name])) } },
  };
  const spec = values => {
    const made = { name: values.name, [values.os.startsWith('sha256:') ? 'image' : 'os']: values.os, memory_mib: values.memory_mib, cpus: values.cpus, disk_gib: values.disk_gib };
    const packages = values.packages.split(/[\s,]+/).filter(Boolean), run = values.run.split('\n').map(line => line.trim()).filter(Boolean);
    if (packages.length) made.packages = packages;
    if (run.length) made.run = run;
    if (values.ssh_key.trim()) made.ssh_key = values.ssh_key.trim();
    const features = { ...(values.gpu && { gpu: 'virtio' }), ...(values.isolated && { network: 'isolated' }), ...(values.network && { private_network: values.network }) };
    if (Object.keys(features).length) made.features = features;
    return made;
  };
  const make = async made => {
    const plan = await api('machines/plan', { machine: made });
    if (plan.blocked.length) throw new Error(plan.blocked.join('; '));
    const sent = await api('jobs', { kind: 'machine_up', payload: { machine: plan.spec } });
    follow(sent.id, `Making ${plan.name}`).then(() => { if (location.hash.startsWith('#/machines')) location.hash = `#/machines/${plan.name}`; }, error => notice(error.message, 'bad'));
    location.hash = '#/machines';
  };
  const file = h('div', { class: 'stack' }, h('p', { class: 'soft small' }, 'The same description as text. Keep it, and make the same machine again anywhere.'), form({ text: { title: 'Machine file', kind: 'long', rows: 14, need: true, value: 'name = "web"\nos = "debian"\nmemory_mib = 2048\ncpus = 2\npackages = ["nginx"]\n' } }, 'Make it', values => make(values.text), { extra: press('What would happen?', async () => {
    const plan = await api('machines/plan', { machine: file.querySelector('textarea').value });
    dialog('What would happen', h('div', { class: 'stack' }, h('ol', {}, [...plan.blocked, ...plan.steps].map(step => h('li', {}, step))), facts({ Fingerprint: short(plan.digest) })));
  }) }), press('Write it for me', () => askFor('Describe the machine', { request: { title: 'In your words', kind: 'long', need: true, holder: 'A small web server with nginx, cut off from the rest' } }, 'Write', async values => { const draft = await api('machines/draft', values); file.querySelector('textarea').value = JSON.stringify(draft.machine || draft, null, 2); }, 'The model on this computer writes a file. Read it before you use it.')));
  view.add(h('div', { class: 'halves' }, form(fields, 'Make the machine', values => make(spec(values))), part('Or write it down', file)));
}

// --- one machine ---------------------------------------------------------------------

const TABS = { console: 'Console', screen: 'Screen', readings: 'Readings', moments: 'Moments', hardware: 'Hardware', care: 'Care', network: 'Network', history: 'History' };

async function machine(view, id, tab = 'console') {
  const read = () => api('vms/' + id);
  let now = await read();
  const title = h('div', { class: 'head' });
  const head = view.live(read, one => { now = one; return h('div', { class: 'row' }, state(one.status), ...power(one, () => { head.again(); setTimeout(() => draw(tab), 600); }), can('operator') && live(one) && press('Save this moment', () => save(id)), can('operator') && one.id !== 'default' && !live(one) && press('Erase', async () => { if (await sure(`Erase ${id}?`, 'Its disk and its backups are gone for good. Moments saved from it stay, and can bring it back.', 'Erase it')) { await act(id, 'erase', { confirmation: 'ERASE:' + id }); location.hash = '#/machines'; } }, 'danger')); });
  title.append(h('div', {}, h('h1', {}, id), h('p', {}, h('a', { href: '#/machines' }, 'All machines'))), head);
  view.root.querySelector('.head').replaceWith(title);
  view.add(h('nav', { class: 'tabs', 'aria-label': `Parts of ${id}` }, Object.entries(TABS).map(([key, name]) => h('a', { href: `#/machines/${id}/${key}`, 'aria-current': key === tab ? 'page' : undefined }, name))));
  const place = view.add(h('div'));
  const draw = async which => { place.replaceChildren(); try { place.append(...[await DRAW[which](view, id, now)].flat().filter(Boolean)); } catch (error) { place.append(h('p', { class: 'wrong' }, error.message)); } };
  if (!DRAW[tab]) tab = 'console';
  await draw(tab);
}
const save = id => askFor('Save this moment', { name: { title: 'Name', need: true, holder: 'before-the-update' } }, 'Save', async values => { const made = await act(id, 'checkpoint', values); notice(`Saved. ${id} stood still for ${(made.pause_ms / 1000).toFixed(1)} s.`, 'good'); }, 'Memory, processor and disk are kept exactly as they are. You can come back here, or make copies that start from here.');

const DRAW = {
  console: (view, id, now) => (live(now) ? [terminal(view, `vms/${id}/console`, { title: id, types: can('operator') }), h('p', { class: 'soft small', style: 'margin-top:.75rem' }, 'You are the machine’s owner, so no password is asked. Everyone you share it with sees the same lines.')] : [empty('It is off. Its last words are below.'), part('', h('pre', { class: 'output' }, 'Loading…')), api(`vms/${id}/serial`).then(said => { const box = document.querySelector('.output'); if (box) box.textContent = said.log || 'It has not said anything yet.'; }) && null]),
  screen: (view, id, now) => {
    if (!live(now)) return empty('It is off. Start it to see its screen.');
    if ((now.features?.gpu || 'none') === 'none') return empty('This machine has no graphics card, so it has no screen. Servers do not need one: use the console. To add one, stop it and choose a card under Hardware.', go('Hardware', `machines/${id}/hardware`));
    return screen(view, id, { types: can('operator') });
  },
  readings: (view, id) => view.live(async () => ({ pulse: await api('pulse'), usage: await api('usage') }), ({ pulse, usage }) => {
    const rows = pulse.guests[id] || [], used = usage.guests[id], last = rows.at(-1) || {};
    if (!rows.length) return empty('Readings start when the machine does.');
    const rate = value => size(value) + '/s';
    return [h('div', { class: 'halves' }, part('Processor', chart(rows, [['cpu', 'Processor']], { unit: '%' })), part('Memory it holds', chart(rows, [['memory_mib', 'Memory']], { format: mib })), 'read_bps' in last && part('Disk', chart(rows, [['read_bps', 'Read'], ['write_bps', 'Written']], { format: rate }))),
      part('Since it was made', facts({ 'Processor time': used && `${Math.round(used.cpu_seconds)} s`, Energy: used?.joules != null ? `${(used.joules / 3600).toFixed(2)} Wh` : 'This computer does not measure it', 'CO₂': used?.grams_co2 != null && `${used.grams_co2} g` }))];
  }, 2),
  moments: async (view, id, now) => view.live(() => api('timelines'), all => {
    const mine = all.checkpoints.filter(one => one.source === id), copy = all.branches.find(one => one.id === id);
    return [copy && h('div', { class: 'sheet', style: 'margin-bottom:1.5rem' }, h('p', {}, `This is a copy, started from ${copy.checkpoint}. Of its own it holds ${size(copy.disk_changed_bytes)} on disk${copy.memory_own_bytes != null ? ` and ${size(copy.memory_own_bytes)} in memory; it shares ${size(copy.memory_shared_bytes)} with the original` : ''}.`), can('operator') && h('div', { class: 'row', style: 'margin-top:.75rem' }, press('Put it in the original’s place', async () => { if (await sure(`Let ${id} take over?`, 'The original is saved first, then continues as this copy.', 'Take over')) { const done = await act(id, 'promote', { confirmation: 'PROMOTE:' + id }); notice(`Done. ${done.id || ''}`, 'good'); location.hash = '#/machines'; } }, 'main'), press('Throw the copy away', async () => { if (await sure(`Throw ${id} away?`, 'The original is not touched.', 'Throw away')) { await act(id, 'discard', { confirmation: 'DISCARD:' + id }); location.hash = '#/machines'; } }, 'danger'))),
      moments(mine, all, id, live(now))];
  }, 4),
  hardware: async (view, id, now) => {
    const [{ features }, { images }] = await Promise.all([api(`vms/${id}/features`), api('images')]);
    const discs = { '': 'None', ...Object.fromEntries(Object.entries(images).filter(([, one]) => one.kind === 'iso').map(([digest, one]) => [digest, one.name])) };
    const words = { tpm: 'Security chip (TPM 2.0)', secure_boot: 'Secure Boot', encrypted_disk: 'Encrypted disk', rng: 'Random numbers', generation_id: 'Copy notice', balloon: 'Flexible memory', autosize_from_mib: 'Automatic memory, from MiB', secrets: 'Read its secrets', gpu: 'Graphics card', hardware: 'Kind of hardware', disc: 'Disc in the drive', watchdog: 'Watchdog', crash_notice: 'Crash notice', io_thread: 'Own disk thread', trim: 'Give back deleted space', shared_folder: 'Shared folder', network: 'Internet', private_network: 'Private network', ai: 'Local AI', pci_devices: 'Real devices', max_cpus: 'Room for more processors', cpu_pins: 'Fixed host processors', cpu_percent: 'Processor share, %' };
    const fields = Object.fromEntries(Object.entries(features).map(([name, one]) => {
      const base = { title: words[name] || plain(name), help: one.summary, value: one.value };
      if (name === 'disc') return [name, { ...base, choices: discs }];
      if (Array.isArray(one.value)) return [name, { ...base, value: one.value.join(' '), list: true }];
      if (one.choices && typeof one.choices[0] === 'boolean') return [name, { ...base, kind: 'switch' }];
      if (one.choices) return [name, { ...base, choices: Object.fromEntries(one.choices.map(choice => [choice, choice])) }];
      return [name, { ...base, kind: typeof one.value === 'number' ? 'number' : 'text' }];
    }));
    const on = live(now);
    const whole = form(fields, 'Save hardware', async values => {
      const changed = {};
      for (const [name, field] of Object.entries(fields)) {
        let value = values[name];
        if (field.list) value = value.split(/[\s,]+/).filter(Boolean).map(item => (name === 'cpu_pins' ? Number(item) : item));
        if (JSON.stringify(value) !== JSON.stringify(features[name].value)) changed[name] = value;
      }
      if (!Object.keys(changed).length) { notice('Nothing changed.'); return; }
      await act(id, 'features', changed);
      Object.entries(changed).forEach(([name, value]) => { features[name].value = value; });
      notice('Saved. It counts from the next start.', 'good');
    });
    if (on || !can('operator')) for (const input of whole.querySelectorAll('input, select, button')) input.disabled = true;
    const change = (label, action, field, title, value, help) => press(label, () => askFor(label, { [field]: { title, kind: 'number', need: true, value, help } }, label, async values => { await act(id, action, values); notice('Done.', 'good'); }));
    return h('div', { class: 'halves' }, h('div', { class: 'stack' }, on && h('p', { class: 'sheet' }, 'Stop the machine to change these.'), whole),
      h('div', { class: 'stack wide' }, part('It has now', facts({ Memory: now.memory_mib && mib(now.memory_mib), Processors: now.cpus, 'Runs with': now.accelerator && (now.accelerator === 'kvm' ? 'the processor’s own support (KVM)' : 'emulation, which is slower'), Disk: now.disk })),
        on && can('operator') && part('While it runs', h('div', { class: 'row' }, change('Change memory', 'set-memory', 'memory_mib', 'Memory, MiB', now.memory_mib, 'Up to what it started with.'), press('Add a processor', async () => { const made = await act(id, 'add-cpu'); notice(`It has ${made.cpus} processors now.`, 'good'); }), change('Grow the disk', 'grow-disk', 'size_gib', 'New size, GiB', '', 'A disk cannot shrink.'), press('Limit the disk', () => askFor('Limit the disk', { mib_per_second: { title: 'MiB a second', kind: 'number', value: 0 }, operations: { title: 'Operations a second', kind: 'number', value: 0, help: '0 means no limit.' } }, 'Limit', values => act(id, 'limit-disk', values))), change('Limit the processor', 'set-cpu', 'cpu_percent', 'Share, %', 100, '100 is one whole processor. 0 is no limit.')))));
  },
  care: async (view, id, now) => {
    const guard = view.live(() => api('guardian'), ({ guests }) => {
      const mine = guests[id];
      return part('Healing', h('p', { class: 'soft', style: 'margin-bottom:.75rem' }, 'AETHER saves the machine regularly, notices when it crashes or hangs, and takes it back to the last good moment.'), mine ? [facts({ State: state(mine.condition || mine.status), 'Saves every': `${mine.every_s} s`, Keeps: `${mine.keep} moments`, Healed: `${mine.healed} times` }), mine.events?.length > 0 && h('ul', { class: 'small soft' }, mine.events.slice(-5).map(one => h('li', {}, one.text || JSON.stringify(one)))), can('operator') && press('Turn healing off', async () => { await act(id, 'unguard'); guard.again(); })] : can('operator') && form({ every_s: { title: 'Save every, seconds', kind: 'number', value: 900 }, keep: { title: 'Keep', kind: 'number', value: 3, help: 'Moments' }, hang_after_s: { title: 'It hangs after, seconds of silence', kind: 'number', value: 60 } }, 'Turn healing on', async values => { await act(id, 'guard', values); guard.again(); }, { look: '' }));
    });
    const results = h('div', { class: 'stack' });
    const scan = async () => { const found = await job('vm_scan', { vm: id }, `Checking ${id}`); results.replaceChildren(h('p', {}, `${found.system}: ${found.vulnerabilities} known problems in ${found.packages} packages.`), table([['Package', one => one.package], ['Version', one => h('code', {}, one.version)], ['Known', one => h('span', {}, one.known.slice(0, 6).map((name, at) => [at > 0 && ', ', h('a', { href: 'https://osv.dev/vulnerability/' + name, target: '_blank', rel: 'noreferrer' }, name)]), one.known.length > 6 && ` and ${one.known.length - 6} more`)]], found.affected, 'Nothing is known against these packages.')); };
    const patch = async () => { const done = await job('vm_patch_trial', { vm: id }, `Updating a copy of ${id}`); results.replaceChildren(h('p', {}, `The copy ${done.copy} went from ${done.before} known problems to ${done.after}.`), h('div', { class: 'row' }, go('Look at the copy', 'machines/' + done.copy), press('Let it take over', async () => { await act(done.copy, 'promote', { confirmation: done.confirmation }); notice('The updated copy took over.', 'good'); location.hash = '#/machines'; }, 'main'), press('Throw it away', async () => { await act(done.copy, 'discard', { confirmation: 'DISCARD:' + done.copy }); results.replaceChildren(); }))); };
    const backups = view.live(() => api('backups'), ({ backups: all }) => table([['Made', one => when(one.at)], ['Kind', one => (one.kind === 'full' ? 'Whole disk' : 'Changes')], ['Size', one => size(one.bytes), 'num'], ['', one => can('operator') && press('Send off-site', () => job('offsite_copy', { vm: id, file: one.file }, 'Sending the backup')), 'acts']], all.filter(one => one.guest === id), 'No backups yet.'));
    const { guests, policies, presets } = await api('usage');
    return h('div', { class: 'halves' }, guard,
      part('Known vulnerabilities', h('p', { class: 'soft', style: 'margin-bottom:.75rem' }, 'Compares its packages with the public OSV database. “Try the updates” installs them in a copy first.'), can('operator') && h('div', { class: 'row', style: 'margin-bottom:1rem' }, press('Check now', scan, 'main'), press('Try the updates', patch)), results),
      part('Disk backups', h('p', { class: 'soft', style: 'margin-bottom:.75rem' }, 'The first is whole; later ones hold only what changed.'), can('operator') && live(now) && press('Back up now', async () => { await act(id, 'backup'); backups.again(); notice('Backed up.', 'good'); }, 'main'), backups),
      part('Policy', h('p', { class: 'soft', style: 'margin-bottom:.75rem' }, 'Rules the machine must keep. If it breaks one, it is paused and the evidence is kept.'), policies[id] ? h('pre', { class: 'sheet' }, JSON.stringify(policies[id].policy || policies[id], null, 2)) : h('p', {}, 'None.'), can('operator') && h('div', { class: 'row', style: 'margin-top:.75rem' }, press('Choose a policy', () => askFor('Choose a policy', { policy: { title: 'Policy', choices: { ...Object.fromEntries(Object.keys(presets).map(name => [name, plain(name)])), own: 'My own rules' } }, rules: { title: 'My own rules', kind: 'long', value: '{"max_cpus": 2}', help: 'Used if you chose your own.' } }, 'Set it', async values => { await act(id, 'policy', { policy: values.policy === 'own' ? JSON.parse(values.rules) : values.policy }); notice('The policy counts from now.', 'good'); location.reload(); })), policies[id] && press('Remove it', async () => { await act(id, 'policy', { policy: null, confirmation: 'REMOVE:' + id }); location.reload(); }))),
      can('operator') && live(now) && part('If it hangs', h('div', { class: 'row' }, press('Interrupt it', async () => { await act(id, 'interrupt'); notice('Sent. A Linux machine says on its console where it is stuck.'); }))));
  },
  network: async (view, id, now) => {
    const [{ networks }, { secrets }] = await Promise.all([api('networks'), can('operator') ? api('secrets') : { secrets: [] }]);
    const mine = networks.find(one => one.members.some(member => member.id === id)), read = secrets.filter(one => one.guests.includes(id));
    return h('div', { class: 'halves' }, part('Cable', h('p', { class: 'soft', style: 'margin-bottom:.75rem' }, 'Pull the internet cable out of a running machine, and put it back.'), live(now) && can('operator') ? h('div', { class: 'row' }, press('Pull it out', async () => { await act(id, 'cable', { connected: false }); notice('It is out.'); }), press('Put it back', async () => { await act(id, 'cable', { connected: true }); notice('It is in.', 'good'); })) : h('p', {}, 'Only while it runs.')),
      part('Private network', mine ? [facts({ Network: h('a', { href: '#/networks' }, mine.name), Address: mine.members.find(member => member.id === id).address }), h('ul', { class: 'small' }, mine.rules.map(rule => h('li', {}, rule)))] : h('p', {}, 'It is in none. Choose one under Hardware.')),
      part('Secrets it may read', read.length ? h('ul', {}, read.map(one => h('li', {}, h('code', {}, `http://10.0.2.100/v1/secrets/${one.name}`)))) : h('p', {}, 'None. ', h('a', { href: '#/secrets' }, 'Give it one'))));
  },
  history: (view, id) => view.live(() => api(`vms/${id}/history`), ({ entries }) => [h('p', { class: 'soft', style: 'margin-bottom:1rem' }, 'Signed as it was written. It cannot be changed without that showing. ', h('a', { href: '#/ledger' }, 'Check the signature')), table([['When', one => when(one.at)], ['Who', one => one.actor.replace(/^(person|guest):/, '').replace('authenticated_operator', 'operator')], ['What', one => plain(one.event)], ['Details', one => h('code', {}, JSON.stringify(one.details).slice(0, 200))]], [...entries].reverse(), 'Nothing yet.')], 5),
};

// --- moments ----------------------------------------------------------------------------------

export function moments(list, all, source, on) {
  const copies = name => all.branches.filter(one => one.checkpoint === name);
  return table([
    ['Moment', one => one.name],
    ['Of', one => !source && h('a', { href: '#/machines/' + one.source }, one.source)],
    ['Saved', one => when(one.created_at)],
    ['Stood still', one => (one.pause_ms ? `${(one.pause_ms / 1000).toFixed(1)} s` : ''), 'num'],
    ['Copies', one => copies(one.name).map(copy => h('a', { href: '#/machines/' + copy.id, style: 'margin-right:.5rem' }, copy.id))],
    ['', one => can('operator') && !one.error && [
      press('Copy from here', () => askFor('A copy that starts here', { id: { title: 'Its name', need: true, holder: one.source + '-2' } }, 'Make the copy', async values => { const made = await api('timelines/fork', { checkpoint: one.name, id: values.id }); notice(`${made.id} is running after ${made.fork_ms} ms.`, 'good', h('a', { href: '#/machines/' + made.id }, 'Open it')); }), 'main'),
      press('Go back', async () => { if (await sure(`Take ${one.source} back to ${one.name}?`, 'Its present state is saved first, so nothing is lost.', 'Go back')) { await act(one.source, 'rewind', { checkpoint: one.name, confirmation: 'REWIND:' + one.name }); notice(`${one.source} is back at ${one.name}.`, 'good'); } }),
      press('Delete', async () => { if (await sure(`Delete ${one.name}?`, 'You cannot come back to this moment afterwards.', 'Delete')) await api('timelines/delete', { checkpoint: one.name, confirmation: 'DELETE:' + one.name }); }),
    ], 'acts'],
  ], [...list].reverse(), empty('No moments are saved yet.', source && on && can('operator') && press('Save this moment', () => save(source), 'main')));
}

page('timelines', { group: 'Machines', title: 'Timelines', about: 'Save a running machine, go back to any saved moment, or let copies try different futures.', words: 'checkpoint fork branch rewind promote snapshot trial copy' }, async view => {
  const running = (await api('vms')).instances.filter(one => one.status === 'running');
  if (can('operator') && running.length) view.actions.append(press('Try something in copies', () => askFor('Try something in copies', {
    vm: { title: 'Machine', choices: Object.fromEntries(running.map(one => [one.id, one.id])) },
    first: { title: 'One way', need: true, holder: 'apt-get -y upgrade' }, second: { title: 'Another way', holder: 'apt-get -y install nginx' },
    check: { title: 'How to tell that it worked', holder: 'systemctl is-system-running' },
  }, 'Try', async values => {
    const mark = Date.now().toString(36).slice(-4), shell = text => ['/bin/sh', '-c', text];
    await api(`vms/${values.vm}/trial`, { candidates: { [`try-a-${mark}`]: shell(values.first), ...(values.second && { [`try-b-${mark}`]: shell(values.second) }) }, check: values.check ? shell(values.check) : null });
    notice('The copies are at work. Results appear below.');
  }, 'Each way runs in its own copy. The machine itself does not notice.')));
  view.add(view.live(async () => ({ fleet: await api('vms'), all: await api('timelines') }), ({ fleet, all }) => h('div', { class: 'stack wide' }, track(fleet.instances.filter(one => one.id !== 'default' || one.status !== 'stopped'), all), part('Saved moments', moments(all.checkpoints, all)),
    all.trials.length > 0 && part('Trials', table([['Machine', one => one.source], ['State', one => state(one.status)], ['Best', one => one.winner ? h('a', { href: '#/machines/' + one.winner }, one.winner) : one.status === 'completed' ? 'None passed' : ''], ['Results', one => (one.results || []).map(result => h('div', { class: 'small' }, `${result.id}: ${result.passed ? 'passed' : 'failed'} in ${result.duration_s ?? '?'} s`)).concat(one.error ? [h('span', { class: 'bad' }, one.error)] : [])]], all.trials)),
    can('operator') && all.checkpoints.length > 0 && part('When did it break?', h('p', { class: 'soft', style: 'margin-bottom:.75rem' }, 'Give a command that fails now. AETHER tries it in copies of the saved moments, and finds the first in which it fails.'), press('Find the moment', () => askFor('When did it break?', { vm: { title: 'Machine', choices: Object.fromEntries([...new Set(all.checkpoints.map(one => one.source))].map(id => [id, id])) }, command: { title: 'Command that should work', need: true, holder: 'curl -f localhost' } }, 'Find it', async values => { job('vm_when_broken', { vm: values.vm, command: ['/bin/sh', '-c', values.command] }, 'Searching').then(found => dialog('Found', h('pre', {}, JSON.stringify(found, null, 2))), error => notice(error.message, 'bad')); })))), 4));
});

page('systems', { group: 'Machines', title: 'Operating systems', about: 'Downloaded from their publishers and checked before use, or brought by you.', words: 'image iso ubuntu fedora debian windows alpine arch rocky alma centos opensuse freebsd registry oci import' }, async view => {
  if (can('operator')) view.actions.append(press('Use a file of mine', () => askFor('Use a file of mine', { file: { title: 'File name', need: true, holder: 'windows.iso' }, name: { title: 'Call it', need: true, holder: 'windows' }, raw: { title: 'It is a raw disk', kind: 'switch', help: 'Only if AETHER does not recognise it.' } }, 'Import', values => { job('image_import', values, 'Importing ' + values.file).then(() => list.again(), error => notice(error.message, 'bad')); }, 'Put a disk, a disc or an OVA into the folder images/incoming first.')),
    press('Get one from a registry', () => askFor('Get an image from a registry', { from: { title: 'Address', need: true, holder: 'registry.example.com/team/web:1.0' }, name: { title: 'Call it', need: true, holder: 'web' } }, 'Get it', values => { job('image_pull', values, 'Getting ' + values.name).then(() => list.again(), error => notice(error.message, 'bad')); }, 'Container registries can hold machine images too. Sign-in details are under Settings.')));
  const list = view.live(() => api('images'), ({ images, systems }) => {
    const here = Object.entries(images), have = name => here.find(([, one]) => one.name === name);
    return h('div', { class: 'stack wide' }, part('On this computer', table([['Name', ([, one]) => one.name], ['Kind', ([, one]) => (one.kind === 'iso' ? 'Installer disc' : 'Ready disk')], ['Size', ([, one]) => size(one.bytes), 'num'], ['Fingerprint', ([digest]) => short(digest)], ['Added', ([, one]) => when(one.at)], ['', ([digest, one]) => can('operator') && press('Send to a registry', () => askFor('Send to a registry', { to: { title: 'Address', need: true, holder: `registry.example.com/team/${one.name}:1.0` } }, 'Send', values => { job('image_push', { image: digest, to: values.to }, 'Sending ' + one.name).catch(error => notice(error.message, 'bad')); })), 'acts']], here, 'None yet. They are downloaded when a machine needs them.')),
      part('You can have', table([['System', ([, one]) => one.title], ['How', ([, one]) => ({ cloud: 'Ready to use', installer: 'You install it, on its screen' }[one.how] || 'You bring the disc')], ['For', ([, one]) => one.arches.join(', ')], ['Good to know', ([, one]) => one.note], ['', ([name, one]) => can('operator') && ['cloud', 'installer'].includes(one.how) && !have(name) && press('Download', () => { job('image_fetch', { os: name }, 'Downloading ' + one.title).then(() => list.again(), error => notice(error.message, 'bad')); }), 'acts']], Object.entries(systems))));
  }, 8);
  view.add(list);
});

page('networks', { group: 'Machines', title: 'Networks', about: 'Private networks between your machines. Nothing passes unless a rule says so.', words: 'firewall switch microsegmentation rules ports lan' }, async view => {
  const edit = one => askFor(one ? `Rules of ${one.name}` : 'New network', { ...(!one && { name: { title: 'Name', need: true, holder: 'shop' } }), rules: { title: 'Rules', kind: 'long', rows: 7, value: one?.rules.join('\n') || '', holder: 'web may reach db on postgres\n* may reach web on http, https', help: 'One on each line. Use a machine’s name, or * for all. Ports are numbers or names.' } }, 'Save the rules', async values => { await api('networks/set', { name: one?.name || values.name, rules: values.rules.split('\n').map(line => line.trim()).filter(Boolean) }); list.again(); });
  if (can('operator')) view.actions.append(press('New network', () => edit(), 'main'));
  const list = view.live(() => api('networks'), ({ networks }) => (networks.length ? networks.map(one => h('section', { class: 'sheet stack', style: 'margin-bottom:1.25rem' }, h('div', { class: 'row apart' }, h('h2', {}, one.name), can('operator') && h('div', { class: 'row' }, press('Change the rules', () => edit(one)), !one.members.length && press('Remove', async () => { await api('networks/remove', { name: one.name, confirmation: 'REMOVE:' + one.name }); list.again(); }, 'danger'))),
    h('div', { class: 'halves' }, h('div', {}, h('h3', {}, `Machines in ${one.subnet}`), one.members.length ? h('ul', {}, one.members.map(member => h('li', { class: 'row' }, state(member.connected ? 'on' : 'off'), h('a', { href: '#/machines/' + member.id }, member.id), h('code', {}, member.address)))) : h('p', { class: 'soft' }, 'None. Choose this network under a machine’s Hardware.')), h('div', {}, h('h3', {}, 'Rules'), one.rules.length ? h('ul', {}, one.rules.map(rule => h('li', {}, rule))) : h('p', { class: 'soft' }, 'None, so nothing passes.'))),
    one.events.length > 0 && h('details', {}, h('summary', {}, 'What passed and what did not'), table([['Result', event => state(event.verdict === 'blocked' ? 'stopped' : 'passed', event.verdict === 'blocked' ? 'bad' : 'run')], ['From', event => event.from], ['To', event => event.to], ['What', event => event.what + (event.times > 1 ? `, ${event.times} times` : '')]], one.events.slice(0, 20))))) : empty('No networks yet. Machines reach the internet without one; a private network lets them reach each other.')), 3);
  view.add(list);
});

const STACK = 'name = "shop"\nnetwork = ["web may reach db on postgres"]\n\n[[machine]]\nname = "db"\nos = "debian"\npackages = ["postgresql"]\n\n[[machine]]\nname = "web"\nos = "alpine"\nafter = ["db"]\n';
page('stacks', { group: 'Machines', title: 'Stacks', about: 'Several machines and their network in one file, made together.', words: 'compose infrastructure several machines file toml' }, async view => {
  const plan = h('div'), whole = form({ stack: { title: 'Stack file', kind: 'long', rows: 18, need: true, value: STACK } }, 'Make them all', async values => { const sent = await api('stacks/up', values); follow(sent.id, 'Making the stack').catch(error => notice(error.message, 'bad')); }, { extra: press('What would happen?', async () => { const found = await api('stacks/plan', whole.read()); plan.replaceChildren(part('What would happen', found.blocked.length > 0 && h('ul', { class: 'bad' }, found.blocked.map(text => h('li', {}, text))), h('ol', {}, found.steps.map(step => h('li', {}, step))), facts({ Fingerprint: short(found.digest) }))); }) });
  if (!can('operator')) whole.querySelector('button.main').disabled = true;
  view.add(h('div', { class: 'halves' }, whole, plan));
});

page('secrets', { group: 'Machines', title: 'Secrets', about: 'Passwords and keys, encrypted here and handed only to the machines you name.', role: 'operator', words: 'vault password token key' }, async view => {
  const machines = (await api('vms')).instances.filter(one => one.id !== 'default').map(one => one.id);
  const edit = one => askFor(one ? `Change ${one.name}` : 'New secret', { ...(!one && { name: { title: 'Name', need: true, holder: 'db-password' } }), value: { title: one ? 'New value' : 'Value', kind: 'secret', need: !one, help: one && 'Leave empty to keep the present one.' }, guests: { title: 'Machines that may read it', kind: 'several', value: one?.guests, choices: Object.fromEntries([...new Set([...machines, ...(one?.guests || [])])].map(id => [id, id])) } }, 'Save', async values => { await api('secrets/put', { name: one?.name || values.name, ...(values.value && { value: values.value }), guests: values.guests }); list.again(); });
  view.actions.append(press('New secret', () => edit(), 'main'), can('admin') && press('Change the key', async () => { const done = await api('secrets/rotate', {}); notice(`${done.rotated} secrets are encrypted with a new key.`, 'good'); }));
  const list = view.live(() => api('secrets'), ({ secrets }) => table([['Name', one => one.name], ['Version', one => one.version, 'num'], ['May read it', one => one.guests.join(', ') || 'Nobody'], ['', one => [press('Change', () => edit(one)), press('Delete', async () => { if (await sure(`Delete ${one.name}?`, 'Machines that use it stop working with it.', 'Delete')) { await api('secrets/delete', { name: one.name }); list.again(); } })], 'acts']], secrets, 'None yet.'), 0);
  view.add(list, h('p', { class: 'soft small', style: 'margin-top:1rem' }, 'A machine with “Read its secrets” turned on under Hardware reads them at http://10.0.2.100/v1/secrets/NAME. Every reading is recorded; values never are.'));
});

page('backups', { group: 'Machines', title: 'Backups', about: 'Disk backups here, and locked copies that nobody can delete early.', words: 's3 offsite object lock ransomware restore' }, async view => {
  view.add(h('div', { class: 'stack wide' }, part('On this computer', view.live(() => api('backups'), ({ backups }) => table([['Machine', one => h('a', { href: `#/machines/${one.guest}/care` }, one.guest)], ['Made', one => when(one.at)], ['Kind', one => (one.kind === 'full' ? 'Whole disk' : 'Changes')], ['Size', one => size(one.bytes), 'num'], ['', one => can('operator') && press('Send off-site', () => job('offsite_copy', { vm: one.guest, file: one.file }, 'Sending')), 'acts']], backups, 'None. Make one under a machine’s Care.'), 6)),
    can('operator') && part('Off-site', view.live(() => api('offsite'), ({ configured, copies }) => (configured ? table([['Copy', one => one.name.replace('aether/', '')], ['Size', one => size(one.bytes), 'num'], ['Sent', one => new Date(one.at).toLocaleString()], ['', one => press('Bring it back', async () => { const got = await job('offsite_fetch', { name: one.name }, 'Bringing it back'); notice(`It is in ${got.folder}. Import it under Operating systems.`, 'good'); }), 'acts']], copies, 'No copies yet.') : empty('Choose S3-compatible storage with object lock, and copies stay safe even if this computer is broken into.', can('admin') && go('Choose the storage', 'settings'))), 0))));
});
