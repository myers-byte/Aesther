import { page, api, h, go, part, facts, state, table, empty, press, sure, askFor, form, notice, can, when, plain, size, dialog, session } from '../core.js';
const ROLES = { viewer: 'Viewer: looks at everything', operator: 'Operator: also runs machines', admin: 'Admin: also people and settings' };
const reload = () => setTimeout(() => location.reload(), 400);

page('guests', { group: 'Admin', title: 'Guest links', about: 'Let someone into one machine or tool, for a while, without an account. They see nothing else.', role: 'admin', words: 'share invite socket access link visitor customer temporary' }, async view => {
  const make = async () => {
    const [{ instances }, { labs }, { rights }] = await Promise.all([api('vms'), api('labs'), api('access')]);
    const things = { ...Object.fromEntries(instances.map(one => ['vm:' + one.id, `Machine ${one.id}`])), ...Object.fromEntries(instances.filter(one => one.id !== 'default').map(one => ['studio:' + one.id, `Studio, running in ${one.id}`])), ...Object.fromEntries(labs.map(one => ['lab:' + one.id, one.title])), 'ai:': 'Local AI' };
    const chosen = h('div', { class: 'stack' }), wrong = h('p', { class: 'wrong' });
    const rows = [];
    const add = first => {
      const what = h('select', { 'aria-label': 'What to share' }, Object.entries(things).map(([key, name]) => h('option', { value: key, selected: key === first }, name))), boxes = h('div', { class: 'picks' });
      const show = () => { const kind = what.value.split(':')[0]; boxes.replaceChildren(...Object.entries(rights[kind]).map(([right, about]) => h('label', {}, h('input', { type: 'checkbox', value: right, checked: ['watch', 'use'].includes(right) }), about))); };
      what.addEventListener('change', show); show();
      const row = h('div', { class: 'sheet stack' }, what, boxes, rows.length > 0 && press('Leave this out', async () => { rows.splice(rows.indexOf(item), 1); row.remove(); }, 'plain'));
      const item = () => { const [kind, id] = what.value.split(/:(.*)/); return { kind, id, rights: [...boxes.querySelectorAll(':checked')].map(box => box.value) }; };
      rows.push(item); chosen.append(row);
    };
    add(Object.keys(things).find(key => key.startsWith('vm:') && key !== 'vm:default') || 'lab:microkernel');
    const box = dialog('New guest link', h('div', { class: 'stack' }, chosen, press('Share something else too', async () => add(), 'plain'), wrong, form({ label: { title: 'Name of the link', need: true, holder: 'Training on Tuesday', help: 'Only you see it.' }, hours: { title: 'It ends after, hours', kind: 'number', value: 24, low: 1, high: 2160 }, people: { title: 'For how many people', kind: 'number', value: 1, low: 1, high: 100 } }, 'Make the link', async values => { const made = await api('links/add', { ...values, items: rows.map(item => item()) }); box.close(); list.again(); shown(made); })), { broad: true });
  };
  const shown = made => {
    const address = (made.address || location.origin) + made.path, field = h('input', { value: address, readOnly: true, 'aria-label': 'Link', onfocus: event => event.target.select() });
    dialog('The link is ready', h('div', { class: 'stack' }, h('p', {}, 'Copy it now: it is not shown again. Whoever has it can come in until it ends or you close it.'), field, h('div', { class: 'row' }, press('Copy', async () => { await navigator.clipboard.writeText(address); notice('Copied.', 'good'); }, 'main'), navigator.share && press('Send', () => navigator.share({ url: address, title: 'AETHER' }))), !made.address && ['localhost', '127.0.0.1'].includes(location.hostname) && h('p', { class: 'sheet' }, 'This address only works on this computer. To let other devices in, set “Address for guests” under Settings, and open AETHER at that address before you make the link.')));
  };
  view.actions.append(press('New guest link', make, 'main'));
  const list = view.live(() => api('access'), ({ links, sharing }) => [!sharing && h('p', { class: 'sheet', style: 'margin-bottom:1.25rem' }, 'Other devices cannot reach this AETHER yet. ', h('a', { href: '#/settings' }, 'Set the address for guests')), table([['Link', one => one.label], ['Opens', one => one.items.map(item => h('div', {}, `${item.id || 'Local AI'}: ${item.rights.map(right => ({ watch: 'see', use: 'use', power: 'start and stop', copy: 'save and rewind' })[right]).join(', ')}`))], ['Ends', one => (one.open ? new Date(one.ends * 1000).toLocaleString() : 'Closed')], ['Here now', one => one.joined.join(', ') || (one.open ? 'Nobody' : '')], ['', one => one.open && press('Close it', async () => { await api('links/close', { id: one.id }); list.again(); notice('Closed. Whoever was inside is out.', 'good'); }), 'acts']], links, 'No links yet.')], 4);
  view.add(list);
});

page('people', { group: 'Admin', title: 'People', about: 'Who may sign in, and what each may do.', role: 'admin', words: 'user account role permission rbac session' }, async view => {
  view.actions.append(press('Add someone', () => askFor('Add someone', { name: { title: 'Name', need: true, holder: 'grace', help: 'Lower-case letters.' }, role: { title: 'Role', choices: ROLES, value: 'operator' }, password: { title: 'First password', kind: 'secret', need: true, help: 'At least 10 characters. They can change it.', auto: 'new-password' } }, 'Add', async values => { await api('people/add', values); list.again(); }), 'main'));
  const list = view.live(() => api('access'), ({ people, sessions }) => h('div', { class: 'stack wide' }, table([['Name', one => one.name], ['Role', one => one.role], ['State', one => state(one.disabled ? 'locked out' : 'open', one.disabled ? 'bad' : 'run')], ['Last here', one => when(one.seen)], ['', one => [press('Change', () => askFor(`Change ${one.name}`, { role: { title: 'Role', choices: ROLES, value: one.role }, password: { title: 'New password', kind: 'secret', help: 'Leave empty to keep it.', auto: 'new-password' }, disabled: { title: 'Lock them out', kind: 'switch', value: one.disabled } }, 'Save', async values => { await api('people/change', { name: one.name, role: values.role !== one.role ? values.role : undefined, password: values.password || undefined, disabled: values.disabled !== one.disabled ? values.disabled : undefined }); list.again(); }, 'They are signed out and sign in again.')), one.name !== session.me.name && press('Remove', async () => { if (await sure(`Remove ${one.name}?`, 'What they did stays in the ledger.', 'Remove')) { await api('people/remove', { name: one.name, confirmation: 'REMOVE:' + one.name }); list.again(); } })], 'acts']], people, 'Nobody yet.'),
    part('Signed in now', table([['Who', one => one.name], ['As', one => (one.link ? 'guest' : one.role)], ['With', one => one.device.slice(0, 90)], ['Active', one => when(one.seen)], ['', one => press('Sign them out', async () => { await api('sessions/end', { id: one.id }); list.again(); }), 'acts']], sessions, 'Nobody.'))), 6);
  view.add(list);
});

page('keys', { group: 'Admin', title: 'Access keys', about: 'For programs: scripts, Terraform, Kubernetes and your own tools.', words: 'token api secret programmatic' }, async view => {
  if (!session.me.signed_in) { view.add(empty('Make the first account, then keys for your programs.')); return; }
  view.actions.append(press('New key', () => askFor('New key', { label: { title: 'What it is for', need: true, holder: 'terraform' }, role: { title: 'It may do', choices: Object.fromEntries(Object.entries(ROLES).filter(([role]) => can(role))) }, days: { title: 'Days it works', kind: 'number', value: 90, low: 1, high: 730 } }, 'Make it', async values => { const made = await api('keys/add', values); list?.again(); dialog('Your new key', h('div', { class: 'stack' }, h('p', {}, 'Copy it now: it is not shown again.'), h('input', { value: made.key, readOnly: true, 'aria-label': 'Key', onfocus: event => event.target.select() }), press('Copy', async () => { await navigator.clipboard.writeText(made.key); notice('Copied.', 'good'); }, 'main'))); }), 'main'));
  const list = can('admin') && view.live(() => api('access'), ({ keys }) => table([['For', one => one.label], ['Whose', one => one.name], ['May', one => one.role], ['Ends', one => new Date(one.ends * 1000).toLocaleDateString()], ['Last used', one => when(one.seen) || 'Never'], ['', one => press('Take it back', async () => { await api('keys/remove', { id: one.id }); list.again(); }), 'acts']], keys, 'No keys yet.'), 8);
  view.add(list || h('p', { class: 'soft' }, 'Programs send a key as: Authorization: Bearer aek_…'));
});

page('settings', { group: 'Admin', title: 'Settings', about: 'How this AETHER works. Most count at once; the others after a restart.', role: 'admin', words: 'configuration options environment limits storage sharing address' }, async view => {
  const again = async () => {
    if (!await sure('Restart AETHER?', 'It takes a few seconds. Machines keep running.', 'Restart')) return;
    await api('restart', { confirmation: 'RESTART' });
    notice('Restarting…');
    await new Promise(done => setTimeout(done, 2500));
    for (let tries = 0; tries < 60; tries++) { try { await api('me', undefined, { quiet: true }); return reload(); } catch { await new Promise(done => setTimeout(done, 1000)); } }
    notice('It has not come back. Look at its log.', 'bad');
  };
  const wait = h('div'), show = needed => wait.replaceChildren(...(needed ? [h('p', { class: 'sheet row apart', style: 'margin-bottom:1.5rem' }, 'Some changes wait for a restart.', press('Restart now', again, 'main'))] : []));
  const { settings, restart_needed } = await api('settings');
  show(restart_needed);
  const groups = [...new Set(settings.map(one => one.group))];
  view.actions.append(press('Restart AETHER', again));
  view.add(wait, h('div', { class: 'halves' }, groups.map(group => {
    const inside = settings.filter(one => one.group === group);
    return part(group, form(Object.fromEntries(inside.map(one => [one.env, { title: one.title, help: [one.help, one.locked && `Set outside AETHER, by ${one.env}.`, one.kind === 'secret' && one.value && 'One is stored; leave empty to keep it.', !one.live && !one.locked && 'Counts after a restart.'].filter(Boolean).join(' '), kind: { number: 'number', switch: 'switch', secret: 'secret' }[one.kind], value: one.kind === 'secret' ? '' : one.kind === 'switch' ? one.value === '1' : one.value, low: one.low || undefined, high: one.high || undefined, locked: one.locked }])), 'Save', async values => {
      const changes = {};
      for (const one of inside) { const value = values[one.env]; if (one.locked || (one.kind === 'secret' && !value)) continue; const text = one.kind === 'switch' ? (value ? '1' : '') : String(value ?? ''); if (text !== one.value) { changes[one.env] = text; } }
      if (!Object.keys(changes).length) { notice('Nothing changed.'); return; }
      const now = await api('settings/change', { changes });
      for (const one of inside) one.value = now.settings.find(item => item.env === one.env).value;
      show(now.restart_needed); notice('Saved.', 'good');
    }, { look: '' }));
  })));
});

page('audit', { group: 'Admin', title: 'Audit trail', about: 'Who did what, newest first.', words: 'log events security record' }, async view => {
  view.add(view.live(() => api('audit'), ({ events }) => table([['When', one => when(one.created)], ['Who', one => one.actor.replace('authenticated_operator', 'operator')], ['What', one => plain(one.event)], ['On', one => one.subject], ['Details', one => h('code', {}, JSON.stringify(one.details).slice(0, 180))]], events, 'Nothing yet.'), 4), h('p', { class: 'soft small', style: 'margin-top:1rem' }, 'The full record is in the ', h('a', { href: '#/ledger' }, 'ledger'), ', and cannot be changed without that showing.'));
});

page('system', { group: 'Admin', title: 'About', about: 'This installation, and what each of its technologies has been shown to do.', words: 'version feature matrix coverage status technology list license' }, async view => {
  const [one, coverage] = await Promise.all([api('system'), api('coverage')]), found = coverage.program;
  const words = { 'VERIFIED-HW': 'Seen working on the real hardware', 'VERIFIED-TEST': 'A test runs the real thing', PARTIAL: 'Some of it works', UNVERIFIED: 'Written, never run where it matters', 'SPEC-ONLY': 'Not built' };
  const tone = { 'VERIFIED-HW': 'run', 'VERIFIED-TEST': 'run', PARTIAL: 'wait', UNVERIFIED: 'wait', 'SPEC-ONLY': '' };
  const pick = h('select', { 'aria-label': 'Show', style: 'max-width:20rem' }, h('option', { value: '' }, 'All'), Object.entries(words).map(([label, text]) => h('option', { value: label }, `${text} (${found.counts[label] || 0})`))), place = h('div');
  const show = () => place.replaceChildren(table([['Technology', item => item.name], ['Area', item => item.area], ['Shown', item => state(words[item.label], tone[item.label])], ['How, or what is missing', item => item.evidence]], found.items.filter(item => !pick.value || item.label === pick.value)));
  pick.addEventListener('change', show); show();
  view.add(h('div', { class: 'stack wide' }, h('div', { class: 'halves' }, facts({ Version: one.version, Keeps: h('code', {}, one.data), 'Room left': `${size(one.disk.free)} of ${size(one.disk.total)}`, 'Program files': state(one.integrity.ok ? 'as installed' : 'changed', one.integrity.ok ? 'run' : 'bad') }), h('p', { class: 'soft' }, 'MIT licence. Outside parts: ', h('a', { href: '/ui/vendor/LICENSES.txt' }, 'xterm.js, CodeMirror and Archivo'), '.')), part('Technologies', h('p', { class: 'soft', style: 'margin-bottom:.75rem' }, 'An honest list. “Not built” means exactly that.'), pick, h('div', { style: 'height:1rem' }), place)));
});

page('api', { group: 'Admin', title: 'API', about: 'Every request this console makes, for you to make as well.', words: 'openapi rest http reference curl try' }, async view => {
  const all = await api('openapi.json'), rows = Object.entries(all.paths).flatMap(([path, one]) => ['get', 'post'].filter(method => one[method]).map(method => ({ path, method, ...one[method] })));
  view.actions.append(h('a', { class: 'button', href: '/api/openapi.json', download: 'aether-openapi.json' }, 'Download it'));
  const words = h('input', { type: 'search', placeholder: 'Find a request', 'aria-label': 'Find a request', style: 'max-width:24rem;margin-bottom:1rem' }), place = h('div');
  const run = one => {
    const said = h('pre', { class: 'output' }, 'The answer appears here.'), needs = [...one.path.matchAll(/\{(\w+)\}/g)].map(found => found[1]);
    const schema = one.requestBody?.content['application/json'].schema.properties;
    dialog(`${one.method.toUpperCase()} ${one.path}`, h('div', { class: 'stack' }, form({ ...Object.fromEntries(needs.map(name => [name, { title: name, need: true }])), ...(one.method === 'post' && { body: { title: 'Body', kind: 'long', value: '{}', help: schema && `It takes ${Object.keys(schema).join(', ') || 'nothing'}.` } }) }, 'Send', async values => { const path = needs.reduce((path, name) => path.replace(`{${name}}`, encodeURIComponent(values[name])), one.path).replace('/api/', ''); said.textContent = JSON.stringify(await api(path, one.method === 'post' ? JSON.parse(values.body) : undefined), null, 2); }), said), { broad: true });
  };
  const show = () => place.replaceChildren(table([['Request', one => h('code', {}, `${one.method.toUpperCase()} ${one.path}`)], ['Does', one => one.summary], ['', one => press('Try it', async () => run(one)), 'acts']], rows.filter(one => (one.path + one.summary).toLowerCase().includes(words.value.toLowerCase()))));
  words.addEventListener('input', show); show();
  view.add(words, place);
});
