// What every page is built from: requests, elements, forms, tables, live updates and notices.

export class Problem extends Error {
  constructor(message, status) { super(message); this.status = status; }
}
export const session = { me: null, onSignedOut: () => {} };

export async function api(path, body, options = {}) {
  let answer;
  try {
    answer = await fetch('/api/' + path, {
      method: body === undefined ? 'GET' : 'POST',
      headers: body === undefined ? {} : { 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: options.signal,
    });
  } catch (error) {
    if (error.name === 'AbortError') throw error;
    throw new Problem('AETHER does not answer. Is it running?', 0);
  }
  const data = await answer.json().catch(() => ({}));
  if (answer.status === 401 && !options.quiet) session.onSignedOut();
  if (!answer.ok && !options.partial) throw new Problem(data.error || `AETHER answered ${answer.status}`, answer.status);
  return data;
}

// --- elements ---------------------------------------------------------------

const SVG = 'http://www.w3.org/2000/svg';
function fill(node, props, kids) {
  for (const [name, value] of Object.entries(props || {})) {
    if (value === undefined || value === null || value === false) continue;
    if (name.startsWith('on')) node.addEventListener(name.slice(2), value);
    else if (name === 'class') node.setAttribute('class', value);
    else if (name === 'style') node.style.cssText = value;
    else if (name in node && !(node instanceof SVGElement) && typeof value !== 'string') node[name] = value;
    else node.setAttribute(name, value === true ? '' : value);
  }
  node.append(...kids.flat(9).filter(kid => kid !== null && kid !== undefined && kid !== false && kid !== ''));
  return node;
}
export const h = (tag, props, ...kids) => fill(document.createElement(tag), props, kids);
export const s = (tag, props, ...kids) => fill(document.createElementNS(SVG, tag), props, kids);

// --- words ---------------------------------------------------------------------

export const size = bytes => {
  if (bytes === null || bytes === undefined) return '';
  const units = ['bytes', 'KiB', 'MiB', 'GiB', 'TiB'];
  let at = 0;
  while (bytes >= 1024 && at < 4) { bytes /= 1024; at++; }
  return `${at && bytes < 10 ? bytes.toFixed(1) : Math.round(bytes)} ${units[at]}`;
};
export const mib = value => size(value * 1048576);
const time = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' });
export const when = seconds => (seconds ? h('time', { datetime: new Date(seconds * 1000).toISOString(), title: time.format(seconds * 1000) }, ago(seconds)) : '');
export function ago(seconds) {
  const gone = Date.now() / 1000 - seconds, words = new Intl.RelativeTimeFormat(undefined, { numeric: 'auto' });
  for (const [unit, length] of [['day', 86400], ['hour', 3600], ['minute', 60]]) if (Math.abs(gone) >= length) return words.format(-Math.round(gone / length), unit);
  return Math.abs(gone) < 10 ? 'just now' : words.format(-Math.round(gone), 'second');
}
export const plain = word => String(word).replaceAll('_', ' ').replaceAll('-', ' ');
export const short = digest => h('code', { title: digest }, String(digest || '').replace('sha256:', '').slice(0, 12));
const TONE = { running: 'run', completed: 'run', healthy: 'run', ready: 'run', live: 'run', on: 'run', open: 'run', present: 'run', paused: 'wait', queued: 'wait', blocked: 'wait', working: 'wait', awaiting_operator: 'wait', degraded: 'wait', partial: 'wait', failed: 'bad', critical: 'bad', crashed: 'bad', gone: 'bad' };
export const state = (word, tone) => h('span', { class: 'state ' + (tone || TONE[String(word).toLowerCase()] || '') }, plain(word));

// --- pieces -----------------------------------------------------------------------

export const facts = pairs => h('dl', { class: 'facts' }, Object.entries(pairs).filter(([, value]) => value !== undefined && value !== null && value !== '').map(([name, value]) => [h('dt', {}, name), h('dd', {}, value === true ? 'Yes' : value === false ? 'No' : value)]));
export const empty = (text, ...more) => h('div', { class: 'empty' }, h('p', {}, text), ...more);
export const part = (title, ...kids) => h('section', {}, title && h('h2', {}, title), ...kids);

/** columns: [name, item => content, 'num' or 'acts'] */
export function table(columns, rows, nothing = 'Nothing here yet.') {
  if (!rows.length) return typeof nothing === 'string' ? empty(nothing) : nothing;
  return h('div', { class: 'scroll' }, h('table', { class: 'table cards' },
    h('thead', {}, h('tr', {}, columns.map(([name, , kind]) => h('th', { class: kind, scope: 'col' }, name)))),
    h('tbody', {}, rows.map(row => h('tr', {}, columns.map(([name, show, kind]) => h('td', { class: kind, 'data-name': name || undefined }, show(row))))))));
}

/** A button that shows it is working, and says what went wrong. */
export function press(label, act, look = '') {
  const button = h('button', { type: 'button', class: look }, label);
  button.addEventListener('click', () => busy(button, act));
  return button;
}
export async function busy(button, act) {
  if (button.disabled) return undefined;
  button.disabled = true;
  button.classList.add('busy');
  try { return await act(); } catch (error) { if (error.name !== 'AbortError') notice(error.message, 'bad'); return undefined; } finally { button.disabled = false; button.classList.remove('busy'); }
}
export const go = (label, path, look = '') => h('a', { class: 'button ' + look, href: '#/' + path }, label);

let notices;
export function notice(text, tone = '', action) {
  notices ||= document.body.appendChild(h('div', { class: 'notices', role: 'status', 'aria-live': 'polite' }));
  if (!notices.isConnected) document.body.append(notices);
  const close = () => note.remove();
  const note = h('div', { class: 'notice ' + tone }, h('div', {}, text, action && [' ', action]), h('button', { class: 'plain', 'aria-label': 'Close this notice', onclick: close }, '✕'));
  notices.append(note);
  while (notices.children.length > 4) notices.firstChild.remove();
  setTimeout(close, tone === 'bad' ? 15000 : 6000);
}

export function dialog(title, content, { broad } = {}) {
  const box = h('dialog', { class: broad && 'broad', 'aria-label': title }, h('h2', {}, title), content);
  document.body.append(box);
  box.addEventListener('close', () => box.remove());
  box.addEventListener('click', event => { if (event.target === box) box.close(); });
  box.showModal();
  return box;
}
/** Ask before something that cannot be taken back. */
export const sure = (title, text, label) => new Promise(done => {
  const box = dialog(title, h('div', {}, h('p', {}, text), h('div', { class: 'row end' }, h('button', { onclick: () => box.close() }, 'Cancel'), h('button', { class: 'main danger', onclick: () => { done(true); box.close(); } }, label))));
  box.addEventListener('close', () => done(false));
});

// --- forms ---------------------------------------------------------------------------

/** fields: {name: {title, help, kind, value, choices, need, rows, low, high, holder}} */
export function form(fields, label, act, { look = 'main', extra } = {}) {
  const inputs = {}, wrong = h('p', { class: 'wrong', role: 'alert' });
  const rows = Object.entries(fields).map(([name, f]) => {
    const common = { name, required: f.need, placeholder: f.holder, autocomplete: f.auto || 'off', disabled: f.locked };
    if (f.kind === 'switch') {
      inputs[name] = h('input', { type: 'checkbox', ...common, required: false, checked: Boolean(f.value) });
      return h('label', { class: 'switch' }, inputs[name], h('span', {}, h('b', {}, f.title), f.help && h('div', { class: 'hint' }, f.help)));
    }
    if (f.kind === 'several') {
      inputs[name] = h('div', { class: 'picks', role: 'group', 'aria-label': f.title }, Object.entries(f.choices).map(([value, text]) => h('label', {}, h('input', { type: 'checkbox', value, checked: (f.value || []).includes(value) }), text)));
      return h('div', { class: 'field' }, h('span', {}, f.title), f.help && h('small', {}, f.help), inputs[name]);
    }
    if (f.choices) inputs[name] = h('select', { ...common, placeholder: undefined }, Object.entries(f.choices).map(([value, text]) => h('option', { value, selected: String(f.value ?? '') === value }, text)));
    else if (f.kind === 'long') inputs[name] = h('textarea', { ...common, rows: f.rows || 5, spellcheck: 'false' }, f.value || '');
    else inputs[name] = h('input', { ...common, type: { number: 'number', secret: 'password', url: 'url' }[f.kind] || 'text', value: String(f.value ?? ''), min: f.low, max: f.high, step: f.step, spellcheck: 'false', autocapitalize: 'none' });
    return h('label', { class: 'field' }, h('span', {}, f.title), inputs[name], f.help && h('small', {}, f.help));
  });
  const button = h('button', { class: look }, label);
  const read = () => Object.fromEntries(Object.entries(fields).map(([name, f]) => {
    const input = inputs[name];
    if (f.kind === 'switch') return [name, input.checked];
    if (f.kind === 'several') return [name, [...input.querySelectorAll(':checked')].map(box => box.value)];
    if (f.kind === 'number') return [name, input.value === '' ? undefined : Number(input.value)];
    return [name, input.value];
  }));
  const whole = h('form', { onsubmit: async event => {
    event.preventDefault();
    if (button.disabled) return;
    wrong.textContent = '';
    button.disabled = true;
    button.classList.add('busy');
    try { await act(read(), whole); } catch (error) { wrong.textContent = error.message; } finally { button.disabled = false; button.classList.remove('busy'); }
  } }, rows, wrong, h('div', { class: 'row' }, button, extra));
  whole.read = read;
  whole.inputs = inputs;
  return whole;
}
/** The same form in a dialog that closes when it worked. */
export function askFor(title, fields, label, act, intro) {
  const box = dialog(title, h('div', { class: 'stack' }, intro && h('p', { class: 'soft' }, intro), form(fields, label, async values => { const result = await act(values); box.close(); return result; }, { extra: h('button', { type: 'button', onclick: () => box.close() }, 'Cancel') })));
  return box;
}

// --- the device this runs on ---------------------------------------------------------

/** Inside the phone app, the app does what a page may not. */
export const phone = window.AetherApp;
export async function copy(text) {
  if (phone) phone.copy(text); else await navigator.clipboard.writeText(text);
  notice('Copied.', 'good');
}
export function save(name, base64) {
  if (phone) { notice(phone.save(name, base64) ? `${name} is in Downloads.` : 'It could not be saved.', ''); return; }
  const data = Uint8Array.from(atob(base64), letter => letter.charCodeAt(0));
  const link = h('a', { href: URL.createObjectURL(new Blob([data])), download: name });
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 5000);
}

// --- jobs -----------------------------------------------------------------------------

/** Submit a job, say how it goes, and return its result. */
export async function job(kind, payload, label) {
  const sent = await api('jobs', { kind, payload });
  return follow(sent.id, label || plain(kind));
}
export async function follow(id, label) {
  const link = () => h('a', { href: '#/jobs' }, 'See it in Jobs');
  notice(`${label}: started.`, '', link());
  for (;;) {
    await new Promise(done => setTimeout(done, document.hidden ? 5000 : 900));
    const now = await api('jobs/' + id);
    if (now.status === 'completed') { notice(`${label}: done.`, 'good'); return now.result; }
    if (now.status === 'failed' || now.status === 'cancelled') throw Object.assign(new Problem(`${label}: ${now.error || now.status}`), { result: now.result });
  }
}

// --- pages ------------------------------------------------------------------------------

export const pages = new Map();
export const GROUPS = ['Start', 'Machines', 'Develop', 'Kernels', 'Hypervisors', 'Automate', 'Trust', 'Watch', 'Admin'];
/** page('jobs', {group, title, about, role, words}, (view, ...rest of the address) => …) */
export const page = (id, details, draw) => pages.set(id, { id, role: 'viewer', words: '', ...details, draw });
export const can = role => Boolean(session.me?.can?.includes(role));

/** What a page gets: a place to draw, and updates that end when it is left. */
export class View {
  constructor(root) { this.root = root; this.ended = new AbortController(); this.signal = this.ended.signal; }
  add(...nodes) { this.root.append(...nodes.filter(Boolean)); return nodes[0]; }
  end() { this.ended.abort(); }
  /** Load, show, and show again when the answer changes. Nothing is redrawn under someone's hands. */
  live(load, show, seconds = 3) {
    const place = h('div', { class: 'live' }), signal = this.signal;
    let before, timer;
    const again = async (force = false) => {
      clearTimeout(timer);
      if (signal.aborted) return;
      try {
        const data = await load();
        const now = JSON.stringify(data);
        const active = document.activeElement, held = place.contains(active) && active.matches('input, textarea, select');
        if (!signal.aborted && (now !== before || force) && (!held || force)) {
          before = now;
          const at = place.contains(active) ? [...place.querySelectorAll('button, a')].indexOf(active) : -1;
          place.replaceChildren(...[show(data)].flat(9).filter(Boolean));
          if (at >= 0) [...place.querySelectorAll('button, a')][at]?.focus({ preventScroll: true });
        }
      } catch (error) {
        if (error.name !== 'AbortError' && before === undefined) place.replaceChildren(h('p', { class: 'wrong', role: 'alert' }, error.message));
      }
      if (seconds && !signal.aborted) timer = setTimeout(again, seconds * (document.hidden ? 5000 : 1000));
    };
    signal.addEventListener('abort', () => clearTimeout(timer));
    place.again = () => again(true);
    again();
    return place;
  }
}

/** A line chart of one or two measures of the same kind. rows: [{at, …}], lines: [[key, name]] */
export function chart(rows, lines, { top, unit = '', format = value => Math.round(value) + unit } = {}) {
  if (rows.length < 2) return empty('Readings appear here in a few seconds.');
  const width = 600, height = 144, left = 4, low = height - 20;
  const most = top || Math.max(1e-9, ...rows.flatMap(row => lines.map(([key]) => row[key] ?? 0))) * 1.15;
  const start = rows[0].at, span = rows.at(-1).at - start || 1;
  const x = row => left + ((row.at - start) / span) * (width - left * 2), y = value => low - (value / most) * (low - 14);
  const tip = h('div', { class: 'tip', hidden: true }), cross = s('line', { class: 'grid', y1: 8, y2: low, visibility: 'hidden' });
  const picture = s('svg', { viewBox: `0 0 ${width} ${height}`, preserveAspectRatio: 'none', role: 'img', 'aria-label': lines.map(([key, name]) => `${name}: now ${format(rows.at(-1)[key] ?? 0)}`).join('; ') },
    [0, .5, 1].map(part => s('line', { class: 'grid', x1: 0, x2: width, y1: y(most * part), y2: y(most * part) })),
    lines.map(([key], at) => s('polyline', { fill: 'none', stroke: `var(--series-${at + 1})`, 'stroke-width': 2, 'vector-effect': 'non-scaling-stroke', 'stroke-linejoin': 'round', points: rows.map(row => `${x(row).toFixed(1)},${y(row[key] ?? 0).toFixed(1)}`).join(' ') })), cross);
  const move = event => {
    const box = picture.getBoundingClientRect(), at = start + ((event.clientX - box.left) / box.width) * span;
    const row = rows.reduce((best, one) => (Math.abs(one.at - at) < Math.abs(best.at - at) ? one : best));
    cross.setAttribute('x1', x(row)); cross.setAttribute('x2', x(row)); cross.setAttribute('visibility', 'visible');
    tip.hidden = false;
    tip.style.left = `clamp(5rem, ${(x(row) / width) * 100}%, calc(100% - 5rem))`;
    tip.textContent = `${ago(row.at)}: ` + lines.map(([key, name]) => `${lines.length > 1 ? name + ' ' : ''}${format(row[key] ?? 0)}`).join(', ');
  };
  picture.addEventListener('pointermove', move);
  picture.addEventListener('pointerleave', () => { tip.hidden = true; cross.setAttribute('visibility', 'hidden'); });
  const legend = h('div', { class: 'row small' }, lines.map(([key, name], at) => h('span', { class: 'row' }, h('i', { style: `width:.9rem;height:3px;background:var(--series-${at + 1})` }), `${name} `, h('b', {}, format(rows.at(-1)[key] ?? 0)))));
  return h('figure', { class: 'chart' }, h('div', { style: 'position:relative' }, picture, tip), h('div', { class: 'row apart small soft' }, legend, `up to ${format(most)}, last ${Math.round(span)} s`));
}
