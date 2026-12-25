import { page, api, h, go, part, facts, state, table, empty, press, sure, askFor, form, notice, job, follow, can, when, size } from '../core.js';
import { EditorView, EditorState, Compartment, basicSetup, keymap, indentWithTab, language, colours } from '../vendor/vendor.js';

/** Write and run code in one machine. Used by the Studio and by guests who may only do this. */
export async function studio(view, machines, languages, chosen) {
  const drafts = {}, mode = new Compartment();
  const recall = name => { try { return localStorage.getItem('code-' + name); } catch { return null; } };
  const vm = h('select', { 'aria-label': 'Machine' }, machines.map(id => h('option', { value: id }, id)));
  const groups = Object.groupBy ? Object.groupBy(Object.entries(languages), ([, one]) => one.group) : { Languages: Object.entries(languages) };
  const pick = h('select', { 'aria-label': 'Language' }, Object.entries(groups).map(([group, inside]) => h('optgroup', { label: group }, inside.map(([key, one]) => h('option', { value: key }, one.title)))));
  pick.value = languages[chosen] ? chosen : 'python';
  const said = h('pre', { class: 'output', 'aria-live': 'polite', tabindex: '0' }, 'What your program says appears here.');
  const words = h('input', { placeholder: 'Arguments', 'aria-label': 'Arguments' }), given = h('textarea', { placeholder: 'What the program can read', 'aria-label': 'Input', rows: 3, style: 'min-height:4rem' });
  const editor = new EditorView({ state: EditorState.create({ doc: '', extensions: [basicSetup, keymap.of([{ key: 'Ctrl-Enter', run: () => { run.click(); return true; } }, indentWithTab]), mode.of([]), colours, EditorView.contentAttributes.of({ 'aria-label': 'Your program' }), EditorView.updateListener.of(update => { if (update.docChanged) { drafts[pick.value] = update.state.doc.toString(); try { localStorage.setItem('code-' + pick.value, drafts[pick.value]); } catch { /* full or private */ } } })] }) });
  const show = text => editor.dispatch({ changes: { from: 0, to: editor.state.doc.length, insert: text } });
  const choose = () => { editor.dispatch({ effects: mode.reconfigure(language(pick.value)) }); show(drafts[pick.value] ?? recall(pick.value) ?? languages[pick.value].sample); missing(); };
  const hint = h('div', { class: 'small soft' });
  let have = null;
  const missing = () => {
    const lacks = have && !have.includes(pick.value);
    hint.replaceChildren(...(lacks ? [`${languages[pick.value].title} is not on ${vm.value}. `, can('operator') && press('Install it there', async () => { said.textContent = 'Installing…'; const done = await api('code/run', { vm: vm.value, language: 'bash', source: `export DEBIAN_FRONTEND=noninteractive; (apt-get update -q && apt-get install -qy --no-install-recommends ${languages[pick.value].packages}) 2>&1 | tail -5`, timeout_s: 120 }); said.textContent = done.output; look(); }, 'plain')].filter(Boolean) : []));
  };
  const look = async () => { have = null; if (!can('operator')) return; try { have = (await api(`vms/${vm.value}/languages`)).installed; } catch { /* older machine or no agent */ } missing(); };
  const run = press('Run', async () => {
    said.textContent = 'Running…';
    try {
      const done = await api('code/run', { vm: vm.value, language: pick.value, source: editor.state.doc.toString(), words: words.value.split(/\s+/).filter(Boolean), input: given.value, timeout_s: 60 });
      said.textContent = (done.output || '(It said nothing.)') + `\n\n${done.timed_out ? 'It took too long, so AETHER stopped waiting.' : done.exit_code === 0 ? 'Finished' : `Ended with ${done.exit_code}`} in ${done.seconds} s.`;
    } catch (error) { said.textContent = error.message; }
  }, 'main');
  pick.addEventListener('change', choose);
  vm.addEventListener('change', look);
  view.signal.addEventListener('abort', () => editor.destroy());
  view.add(h('div', { class: 'stack' }, h('div', { class: 'row' }, h('div', { style: 'width:11rem' }, vm), h('div', { style: 'width:14rem' }, pick), run, h('span', { class: 'soft small' }, 'or Ctrl Enter'), press('Start from the example', async () => show(languages[pick.value].sample), 'plain')), hint,
    h('div', { class: 'studio' }, h('div', {}, editor.dom), h('div', { class: 'stack' }, said, h('details', {}, h('summary', {}, 'Arguments and input'), h('div', { class: 'stack', style: 'margin-top:.75rem' }, words, given))))));
  choose();
  look();
}

page('studio', { group: 'Develop', title: 'Studio', about: 'Write code in 43 languages and run it in one of your machines, never on this computer itself.', words: 'code editor development ide compile run c c++ rust python lisp' }, async (view, chosen) => {
  const [{ instances }, { languages }] = await Promise.all([api('vms'), api('languages')]);
  const running = instances.filter(one => one.status === 'running').map(one => one.id);
  if (!running.length || !can('operator')) { view.add(empty('Code runs inside a machine, so it cannot harm this computer. Make a developer machine with the languages you want; it stays ready.', can('operator') && press('Make a developer machine', () => developer(), 'main'), instances.length > 1 && go('Start one you have', 'machines'))); return; }
  view.actions.append(press('New developer machine', () => developer()));
  await studio(view, running, languages, chosen);
});

export async function developer(chosen = ['c', 'cpp', 'rust', 'go', 'commonlisp', 'python', 'javascript', 'bash']) {
  const { languages } = await api('languages');
  askFor('A developer machine', { name: { title: 'Name', need: true, value: 'dev' }, languages: { title: 'Languages', kind: 'several', value: chosen, choices: Object.fromEntries(Object.entries(languages).map(([key, one]) => [key, one.title])), help: 'All 43 need about 9 GiB and a while. You can add more later.' }, memory_mib: { title: 'Memory, MiB', kind: 'number', value: 2048, low: 1024, high: 65536 }, cpus: { title: 'Processors', kind: 'number', value: 2, low: 1, high: 64 } }, 'Make it', async values => { const sent = await api('code/machine', values); follow(sent.id, `Making ${values.name}`).then(() => notice(`${values.name} is starting. It installs its languages first.`, 'good', h('a', { href: `#/machines/${values.name}` }, 'Watch it')), error => notice(error.message, 'bad')); }, 'Debian with compilers, interpreters, git and an editor.');
}

page('languages', { group: 'Develop', title: 'Languages', about: 'From assembly to Common Lisp and Python. Each example was compiled and run before this version was released.', words: 'c c++ rust go zig lisp scheme haskell java fortran cobol ada pascal prolog erlang compiler library' }, async view => {
  const { languages } = await api('languages'), entries = Object.entries(languages);
  if (can('operator')) view.actions.append(press('Developer machine with some', () => developer(), 'main'));
  view.add(h('div', { class: 'stack wide' }, [...new Set(entries.map(([, one]) => one.group))].map(group => part(group, table([['Language', ([key, one]) => h('a', { href: '#/studio/' + key }, one.title)], ['Example', ([, one]) => h('details', {}, h('summary', {}, one.file), h('pre', {}, one.sample))], ['Debian packages', ([, one]) => h('code', {}, one.packages)]], entries.filter(([, one]) => one.group === group))))));
});

page('libraries', { group: 'Develop', title: 'Client libraries', about: 'Drive AETHER from your own programs.', words: 'sdk api terraform kubernetes ansible python typescript go rust c c++ common lisp' }, async view => {
  const here = location.origin, sample = (title, text, note) => h('section', { class: 'stack' }, h('div', { class: 'row apart' }, h('h2', {}, title), press('Copy', async () => { await navigator.clipboard.writeText(text); notice('Copied.'); }, 'plain')), h('pre', { class: 'output' }, text), note && h('p', { class: 'soft small' }, note));
  view.actions.append(go('Make an access key', 'keys', 'main'), go('Every request', 'api'));
  view.add(h('div', { class: 'halves' },
    sample('Python', `from aether.client import Client\naether = Client("${here}", "aek_…")\naether.run_job("machine_up", {"machine": {"name": "web", "os": "debian"}})\naether.guest("web", "checkpoint", name="fresh")`, 'Comes with AETHER.'),
    sample('C', `#define AETHER_IMPLEMENTATION\n#include "aether.h"   /* cc main.c -lcurl */\n\nint main(void) {\n    aether client = {"${here}", "aek_…"};\n    aether_answer answer = aether_guest(&client, "web", "start", NULL);\n    puts(answer.body);\n    aether_free(&answer);\n}`, 'sdk/c/aether.h, one header.'),
    sample('C++', `#define AETHER_IMPLEMENTATION\n#include "aether.hpp"\n\nint main() {\n    aether_cpp::Client client("${here}", "aek_…");\n    client.job("machine_up", R"({"machine": {"name": "web", "os": "debian"}})");\n}`, 'sdk/cpp/aether.hpp, C++17.'),
    sample('Common Lisp', `(load "aether.lisp")\n(let ((client (aether:connect :host "${location.hostname}" :port ${location.port || 80} :token "aek_…")))\n  (aether:guest client "web" "checkpoint" :name "fresh")\n  (aether:run-job client "host_snapshot"))`, 'sdk/commonlisp/aether.lisp, SBCL.'),
    sample('Rust, Go, TypeScript', '# sdk/rust, sdk/go and sdk/typescript in the repository.\n# Each has the same three calls: any request, act on a machine, run a job.'),
    sample('Terraform or OpenTofu', 'provider "aether" {}   # AETHER_URL and AETHER_TOKEN\n\nresource "aether_machine" "web" {\n  name     = "web"\n  os       = "debian"\n  packages = ["nginx"]\n}', 'Machines, networks, secrets, checkpoints and guest links. Build it from terraform/.'),
    sample('Kubernetes', 'apiVersion: aether.myers-byte.github.io/v1alpha1\nkind: Machine\nmetadata: { name: web }\nspec: { os: debian, packages: [nginx] }', 'kubectl apply -k k8s/operator installs the types and the operator.'),
    sample('Ansible', `- aether_machine:\n    machine: { name: web, os: debian }\n    url: ${here}\n    token: "{{ aether_key }}"`, 'ansible-playbook -M sdk/ansible/library')));
});

page('ai', { group: 'Develop', title: 'Local AI', about: 'Language models that run on this computer. Nothing you write leaves it.', words: 'llm llama model chat gpu vulkan cuda rocm benchmark ollama inference' }, async view => {
  const status = view.live(() => api('ai/engine'), one => {
    const devices = Object.values(one.backends).flatMap(kind => kind.devices.map(device => `${kind.label}: ${device.name || device}`));
    return h('div', { class: 'halves' }, part('Model', one.running ? [facts({ Running: one.running.model, On: one.running.device || one.running.backend }), can('operator') && h('div', { class: 'row', style: 'margin-top:.75rem' }, press('Stop it', async () => { await api('ai/stop', {}); status.again(); }))]
      : !one.installed ? empty('llama.cpp is not installed here. Install its llama-server program, or say where it is under Settings.', can('admin') && go('Settings', 'settings'))
        : !one.models.length ? empty(`Put a model file (.gguf) into ${one.model_folder}. Small ones of 1 to 4 GB answer quickly even without a graphics card.`)
          : form({ model: { title: 'Model', choices: Object.fromEntries(one.models.map(name => [name, name])) }, backend: { title: 'Run it on', choices: { auto: 'The fastest here', ...Object.fromEntries(Object.entries(one.backends).filter(([, kind]) => kind.devices.length).map(([key, kind]) => [key, kind.label])) } }, context: { title: 'Room for text, tokens', kind: 'number', value: 4096, low: 512, high: 131072 } }, 'Start', async values => { await api('ai/start', values); status.again(); }, { extra: press('Which is fastest?', async () => { const found = await api('ai/benchmark', { model: status.querySelector('select').value }); notice(Object.entries(found).map(([name, speed]) => `${name}: ${speed.error || speed.tokens_per_second + ' tokens/s'}`).join('; ')); }) })),
      part('What it can run on', devices.length ? h('ul', {}, devices.map(name => h('li', {}, name))) : h('p', { class: 'soft' }, 'Nothing was found yet.')));
  }, 5);
  view.add(h('div', { class: 'stack wide' }, status, part('Talk', talk())));
});
export function talk() {
  const said = [], shown = h('div', { class: 'talk' });
  const whole = form({ text: { title: 'Write something', kind: 'long', rows: 3, need: true } }, 'Send', async (values, me) => {
    said.push({ role: 'user', content: values.text });
    shown.append(h('p', { class: 'me' }, values.text));
    try {
      const answer = await api('ai/chat', { messages: said.slice(-20), max_tokens: 800 });
      said.push({ role: 'assistant', content: answer.text });
      shown.append(h('p', {}, answer.text, h('span', { class: 'soft small', style: 'display:block;margin-top:.4rem' }, `${answer.tokens_per_second} tokens a second on ${answer.device || answer.backend}`)));
      me.reset();
    } catch (error) { said.pop(); shown.lastChild.remove(); throw error; }
    shown.scrollTop = shown.scrollHeight;
  });
  return h('div', { class: 'stack' }, shown, whole);
}

page('workspace', { group: 'Develop', title: 'Workspace', about: 'Files that jobs, plugins and agents share. Earlier versions are kept.', role: 'operator', words: 'files folder storage' }, async view => {
  const open = async one => {
    const file = one ? await job('workspace_read', { path: one.path }, 'Opening ' + one.path) : null;
    askFor(one ? one.path : 'New file', { ...(!one && { path: { title: 'Path', need: true, holder: 'notes/today.md' } }), content: { title: 'Text', kind: 'long', rows: 16, value: file?.content } }, 'Save', async values => { await job('workspace_write', { path: one?.path || values.path, content: values.content, ...(file && { expected_sha256: file.sha256 }) }, 'Saving'); load(); });
  };
  view.actions.append(press('New file', () => open(), 'main'));
  const place = view.add(h('div', {}, h('p', { class: 'soft' }, 'Reading the list…')));
  const load = async () => {
    const { files } = await job('workspace_list', {}, 'Reading the workspace');
    if (!view.signal.aborted) place.replaceChildren(table([['File', one => one.path], ['Size', one => size(one.bytes), 'num'], ['Changed', one => when(one.modified)], ['', one => [press('Open', () => open(one)), press('Delete', async () => { if (await sure(`Delete ${one.path}?`, 'Its earlier versions are kept.', 'Delete')) { const file = await job('workspace_read', { path: one.path }, 'Checking it'); await job('workspace_delete', { path: one.path, expected_sha256: file.sha256 }, 'Deleting'); load(); } })], 'acts']], files, 'It is empty.'));
  };
  load().catch(error => place.replaceChildren(h('p', { class: 'wrong' }, error.message)));
});
