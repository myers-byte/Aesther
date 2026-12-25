import { page, api, h, go, part, facts, state, table, empty, press, askFor, form, notice, job, follow, can, when, plain, dialog, sure, ago } from '../core.js';

const LEVEL = ['Only looks', 'Changes the workspace', 'Works in a copy', 'Changes machines'];
page('jobs', { group: 'Automate', title: 'Jobs', about: 'Work that outlasts a click: queued, tried again if it is interrupted, and recorded.', words: 'queue workflow schedule worker retry cancel approve agent' }, async view => {
  const { kinds } = await api('jobs/kinds');
  const open = async one => {
    const all = await api('jobs/' + one.id);
    dialog(plain(one.kind), h('div', { class: 'stack' }, facts({ State: state(all.status), Asked: when(all.created), By: all.actor, Tries: all.attempts, Worker: all.worker, Error: all.error && h('span', { class: 'bad' }, all.error) }), h('h3', {}, 'What was asked'), h('pre', { class: 'output' }, JSON.stringify(all.payload, null, 2)), all.result && [h('h3', {}, 'Result'), h('pre', { class: 'output' }, all.result.output ?? JSON.stringify(all.result, null, 2))], h('h3', {}, 'Steps'), h('ul', { class: 'small' }, all.history.map(step => h('li', {}, when(step.at), ` ${plain(step.event)} ${step.detail || ''}`)))), { broad: true });
  };
  const ask = () => {
    const kind = h('select', { 'aria-label': 'Kind of job' }, Object.entries(kinds).filter(([, one]) => one.runnable).map(([name, one]) => h('option', { value: name }, one.summary))), place = h('div', { style: 'margin-top:1rem' });
    const box = dialog('New job', h('div', {}, kind, place));
    const show = () => {
      const { fields, level } = kinds[kind.value];
      place.replaceChildren(h('p', { class: 'soft small', style: 'margin-bottom:.75rem' }, LEVEL[level]), form(Object.fromEntries(Object.entries(fields).map(([name, one]) => [name, { title: plain(name), need: one.required && one.type !== 'bool', kind: { int: 'number', bool: 'switch', dict: 'long', list: 'text' }[one.type], help: { list: 'A command, with its words separated by spaces', dict: 'JSON' }[one.type] }])), 'Start', async values => {
        const payload = {};
        for (const [name, one] of Object.entries(fields)) { const value = values[name]; if (value === '' || value === undefined || (one.type === 'bool' && !value)) continue; payload[name] = one.type === 'dict' ? JSON.parse(value) : one.type === 'list' ? value.split(/\s+/).filter(Boolean) : value; }
        const sent = await api('jobs', { kind: kind.value, payload });
        box.close(); follow(sent.id, plain(sent.kind)).catch(error => notice(error.message, 'bad')); list.again();
      }));
    };
    kind.addEventListener('change', show); show();
  };
  if (can('operator')) view.actions.append(press('New job', async () => ask(), 'main'), press('Back up the queue', () => job('queue_backup', {}, 'Backing up the queue')));
  const act = (label, action, id) => press(label, async () => { await api('jobs/' + action, { id }); list.again(); });
  const list = view.live(async () => ({ all: await api('jobs'), workers: (await api('workers')).workers }), ({ all, workers }) => [table([
    ['Job', one => (can('operator') ? h('button', { class: 'plain', style: 'padding:0;min-height:0;text-align:left', onclick: () => open(one).catch(error => notice(error.message, 'bad')) }, kinds[one.kind]?.summary || plain(one.kind)) : kinds[one.kind]?.summary || plain(one.kind))],
    ['State', one => state(one.status)], ['Asked', one => when(one.created)], ['Took', one => (one.finished && one.started ? `${(one.finished - one.started).toFixed(1)} s` : ''), 'num'], ['Problem', one => one.error && h('span', { class: 'bad' }, one.error.slice(0, 160))],
    ['', one => can('operator') && [one.status === 'awaiting_operator' && one.needs_approval && act('Allow', 'approve', one.id), ['queued', 'running', 'blocked', 'awaiting_operator'].includes(one.status) && act('Cancel', 'cancel', one.id), ['failed', 'cancelled'].includes(one.status) && act('Try again', 'retry', one.id)], 'acts'],
  ], all.jobs, 'No jobs yet.'), h('p', { class: 'soft small', style: 'margin-top:1rem' }, `${workers.filter(one => one.healthy).length} of ${workers.length} workers are well.`)], 2);
  view.add(list);
});

page('plugins', { group: 'Automate', title: 'Plugins', about: 'Your own programs, in any language, that AETHER can run as jobs.', role: 'operator', words: 'extension program script custom' }, async view => {
  view.add(view.live(() => api('plugins'), ({ folder, plugins }) => h('div', { class: 'stack wide' }, table([['Name', one => one.name], ['Does', one => one.summary || h('span', { class: 'bad' }, one.problem)], ['Written in', one => one.language], ['', one => one.ready && press('Run', () => askFor(`Run ${one.name}`, Object.fromEntries(Object.entries(one.fields).map(([name, type]) => [name, { title: plain(name), need: type !== 'bool', kind: { int: 'number', bool: 'switch' }[type] }])), 'Run', async values => { job('plugin', { name: one.name, data: values }, `Running ${one.name}`).then(done => dialog(one.name, h('pre', { class: 'output' }, JSON.stringify(done.answer, null, 2))), error => notice(error.message, 'bad')); })), 'acts']], plugins, 'No plugins yet.'),
    part('Make one', h('p', { class: 'soft', style: 'margin-bottom:.75rem' }, `Make a folder in ${folder} that only you can write to, with a program and this plugin.json. The program reads JSON and answers with JSON.`), h('pre', { class: 'output' }, '{\n  "name": "greet",\n  "summary": "Say hello",\n  "run": ["./greet.py"],\n  "fields": {"who": "str"}\n}'))), 5));
});

page('nodes', { group: 'Automate', title: 'Other computers', about: 'Pair AETHER computers, so they share work and send machines to each other.', words: 'federation cluster node peer teleport remote pair tls' }, async view => {
  if (can('admin')) view.actions.append(press('Pair a computer', () => askFor('Pair a computer', { name: { title: 'Its name', need: true }, address: { title: 'Address', need: true, holder: '192.168.1.20:8790' }, certificate: { title: 'Its certificate', kind: 'long', need: true, help: 'Run “aether node certificate” there and copy all of it.' } }, 'Pair', async values => { await api('nodes/add', values); list.again(); }, 'Do the same on the other computer with this one’s certificate. They talk over TLS, and each knows the other by its certificate.'), 'main'));
  const list = view.live(async () => ({ all: await api('nodes'), saved: (await api('timelines')).checkpoints }), ({ all, saved }) => h('div', { class: 'stack wide' }, table([['Name', one => one.name], ['State', one => state(one.online ? 'ready' : 'not answering', one.online ? 'run' : 'bad')], ['Address', one => one.address], ['Processors', one => one.state?.cpus, 'num'], ['Load', one => one.state?.load, 'num'], ['Answers in', one => one.round_trip_ms && `${Math.round(one.round_trip_ms)} ms`, 'num'], ['', one => [can('operator') && one.online && saved.length > 0 && press('Send a machine', () => askFor(`Send to ${one.name}`, { checkpoint: { title: 'Saved moment', choices: Object.fromEntries(saved.map(point => [point.name, `${point.name} of ${point.source}`])) } }, 'Send', values => { job('vm_teleport', { ...values, machine: one.name }, 'Sending').catch(error => notice(error.message, 'bad')); })), can('admin') && press('Unpair', async () => { if (await sure(`Unpair ${one.name}?`, 'It can no longer send work here.', 'Unpair')) { await api('nodes/remove', { name: one.name }); list.again(); } })], 'acts']], all.machines, 'No other computers yet.'),
    part('This computer', facts({ Name: all.this.name, Listening: all.listening ? 'Yes' : 'No. Set “Listen for paired computers” under Settings to receive work.', 'Work it accepts': all.this.accepts.map(plain).join(', ') }))), 5);
  view.add(list);
});

page('bus', { group: 'Automate', title: 'Message bus', about: 'Work for AI agents and processor workers over NATS JetStream.', words: 'nats jetstream agent worker queue message' }, async view => {
  view.add(view.live(() => api('bus/status', undefined, { partial: true }), one => (one.available === false || one.error ? empty(`Not connected: ${one.error || one.reason}. Compose and Kubernetes start NATS for you; elsewhere, give its address under Settings.`, can('admin') && go('Settings', 'settings')) : h('div', { class: 'stack wide' }, facts(Object.fromEntries(Object.entries(one).filter(([, value]) => typeof value !== 'object').map(([name, value]) => [plain(name), String(value)]))), can('operator') && form({ tool: { title: 'Agent’s tool', need: true, holder: 'host_snapshot' }, args: { title: 'With', kind: 'long', value: '{}' } }, 'Send it', async values => { await api('bus/agent', { tool: values.tool, args: JSON.parse(values.args) }); notice('Sent.', 'good'); }), h('details', {}, h('summary', {}, 'Everything it says'), h('pre', { class: 'output' }, JSON.stringify(one, null, 2))))), 8));
});
