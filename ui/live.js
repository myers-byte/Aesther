// Consoles and screens of real machines, shared with whoever else is looking.
import { h, api, notice, copy, phone } from './core.js';
import { Terminal, FitAddon } from './vendor/vendor.js';

const address = path => `${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/live/${path}`;

function frame(title) {
  const about = h('span', {}, title), people = h('span', { class: 'soft', style: 'color:inherit;opacity:.8' }), tools = h('span', { class: 'row' });
  const body = h('div', { style: 'min-width:0;min-height:0' }), keys = h('div', { class: 'keys' });
  const box = h('div', { class: 'stage' }, h('header', {}, about, people, tools), body, keys);
  tools.append(h('button', { type: 'button', onclick: () => (document.fullscreenElement ? document.exitFullscreen() : box.requestFullscreen?.()) }, 'Full screen'));
  return { box, about, people, tools, body, keys };
}

/**
 * A keyboard on the screen hands over text instead of pressing keys, and may change its mind about a word. xterm.js
 * compares the field before and after, and doubles or loses letters when they come quickly. So take the text itself.
 */
function touchTyping(term) {
  const field = term.textarea;
  let word = '';
  term.attachCustomKeyEventHandler(event => event.keyCode !== 229); // "some key": the text follows
  field.addEventListener('keypress', event => event.preventDefault()); // xterm.js has sent it, so it must not come as text too
  const take = (type, act) => field.addEventListener(type, event => { event.stopImmediatePropagation(); act(event); }, true);
  take('beforeinput', event => {
    const { inputType: kind, data } = event;
    if (kind === 'insertCompositionText') { // the word so far: take back what changed, then add the rest
      const next = data || '';
      let same = 0;
      while (same < Math.min(word.length, next.length) && word[same] === next[same]) same++;
      if (word !== next) term.input('\x7f'.repeat([...word.slice(same)].length) + next.slice(same));
      word = next;
      return;
    }
    event.preventDefault();
    if (kind === 'insertLineBreak' || kind === 'insertParagraph') term.input('\r');
    else if (kind.startsWith('delete')) term.input('\x7f');
    else {
      const text = data ?? event.dataTransfer?.getData('text/plain');
      if (text) term.input(text.replaceAll('\n', '\r'));
    }
  });
  take('compositionstart', () => { word = ''; });
  take('compositionupdate', () => {});
  take('compositionend', () => { word = ''; field.value = ''; });
  take('input', () => {});
}

/** A console. types: whether this person may write in it. */
export function terminal(view, path, { title, types = true, off, on } = {}) {
  const { box, people, tools, body, keys } = frame(title || 'Console');
  const place = h('div', { class: 'term' });
  const style = getComputedStyle(document.documentElement);
  const term = new Terminal({ fontFamily: style.getPropertyValue('--mono'), fontSize: innerWidth < 600 ? 12 : 14, cursorBlink: types, disableStdin: !types, scrollback: 5000, convertEol: false, theme: { background: style.getPropertyValue('--stage').trim(), foreground: '#e6edf3', cursor: '#8db0ff', selectionBackground: '#3d5f9f' } });
  const fit = new FitAddon();
  term.loadAddon(fit);
  let link, wanted = true, held = false, watching;
  const say = data => { if (link?.readyState === 1 && types) link.send(new TextEncoder().encode(data)); };
  term.onData(data => {
    if (held && data.length === 1) { data = String.fromCharCode(data.toUpperCase().charCodeAt(0) & 31); hold(false); }
    say(data);
  });
  const tell = () => { if (link?.readyState === 1 && types) link.send(JSON.stringify({ rows: term.rows, columns: term.cols })); };
  term.onResize(tell);
  const resize = new ResizeObserver(() => { if (place.isConnected && place.clientWidth > 60) fit.fit(); });
  const control = h('button', { type: 'button', 'aria-pressed': 'false', onclick: () => { hold(!held); term.focus(); } }, 'Ctrl');
  const hold = on => { held = on; control.setAttribute('aria-pressed', on); };
  if (types) keys.append(control, ...[['Esc', '\x1b'], ['Tab', '\t'], ['↑', '\x1b[A'], ['↓', '\x1b[B'], ['←', '\x1b[D'], ['→', '\x1b[C'], ['|', '|'], ['/', '/'], ['-', '-'], ['~', '~']].map(([name, code]) => h('button', { type: 'button', onclick: () => { say(code); term.focus(); } }, name)));
  tools.prepend(h('button', { type: 'button', onclick: () => { copy(term.getSelection() || [...Array(term.buffer.active.length).keys()].map(n => term.buffer.active.getLine(n)?.translateToString(true)).join('\n').trim()); } }, 'Copy'));

  const closed = why => {
    if (view.signal.aborted) return;
    people.textContent = '';
    const again = h('button', { type: 'button', onclick: () => open() }, 'Connect again');
    body.replaceChildren(off ? off(open) : h('div', { class: 'off' }, h('p', {}, why || 'The connection ended.'), again));
    // Someone else may turn it on.
    if (on) watching = setTimeout(async function look() { try { if (await on()) { open(); return; } } catch { return; } watching = setTimeout(look, 2000); }, 2000);
  };
  const open = () => {
    if (view.signal.aborted) return;
    clearTimeout(watching);
    wanted = true;
    link = new WebSocket(address(path));
    link.binaryType = 'arraybuffer';
    let opened = false;
    link.onopen = () => {
      opened = true;
      body.replaceChildren(place);
      if (!term.element) {
        term.open(place);
        if (types && (phone || matchMedia('(pointer: coarse)').matches)) touchTyping(term);
        if (phone) for (const on of [true, false]) term.textarea.addEventListener(on ? 'focus' : 'blur', () => phone.plain(on));
      }
      term.reset();
      fit.fit();
      tell();
      if (matchMedia('(pointer: fine)').matches) term.focus();
    };
    link.onmessage = event => {
      if (typeof event.data === 'string') {
        const here = JSON.parse(event.data).people;
        people.textContent = new Set(here.map(p => p.name)).size > 1 ? `Here now: ${[...new Set(here.map(p => p.name + (p.types ? '' : ' (watching)')))].join(', ')}` : types ? '' : 'You can watch, not type.';
      } else term.write(new Uint8Array(event.data));
    };
    link.onclose = event => { if (wanted) closed(opened ? event.reason && `The connection ended: ${event.reason}.` : 'There is no console now. Start the machine first.'); };
  };
  resize.observe(body);
  // Asked first, so that a machine that is off is not reported as a failed connection.
  const begin = async () => { let ready = true; try { ready = !on || await on(); } catch { /* connecting says why */ } if (ready) open(); else closed(); };
  view.signal.addEventListener('abort', () => { wanted = false; clearTimeout(watching); link?.close(); resize.disconnect(); term.dispose(); });
  begin();
  box.reconnect = open;
  box.type = say;
  return box;
}

const KEYS = { Enter: 'ret', Escape: 'esc', Backspace: 'backspace', Tab: 'tab', Space: 'spc', Minus: 'minus', Equal: 'equal', BracketLeft: 'bracket_left', BracketRight: 'bracket_right', Backslash: 'backslash', IntlBackslash: 'less', Semicolon: 'semicolon', Quote: 'apostrophe', Backquote: 'grave_accent', Comma: 'comma', Period: 'dot', Slash: 'slash', CapsLock: 'caps_lock', ArrowUp: 'up', ArrowDown: 'down', ArrowLeft: 'left', ArrowRight: 'right', Home: 'home', End: 'end', PageUp: 'pgup', PageDown: 'pgdn', Insert: 'insert', Delete: 'delete', ShiftLeft: 'shift', ShiftRight: 'shift_r', ControlLeft: 'ctrl', ControlRight: 'ctrl_r', AltLeft: 'alt', AltRight: 'alt_r', MetaLeft: 'meta_l' };
const qcode = code => KEYS[code] || (/^Key[A-Z]$/.test(code) ? code[3].toLowerCase() : /^Digit\d$/.test(code) ? code[5] : /^F\d+$/.test(code) ? code.toLowerCase() : null);

/** The screen of a machine with a graphics card. */
export function screen(view, vm, { types = true } = {}) {
  const { box, people, tools, body, keys } = frame('Screen');
  const canvas = h('canvas', { class: 'screen', tabindex: '0', width: 720, height: 400, 'aria-label': `The screen of ${vm}. Keys go to the machine; press Ctrl, Alt and Esc together to leave.` });
  const link = new WebSocket(address(`vms/${vm}/screen`));
  link.binaryType = 'arraybuffer';
  let shown = false, waiting = null;
  const send = (...events) => { if (types && link.readyState === 1) link.send(JSON.stringify({ events })); };
  link.onmessage = async event => {
    const picture = await createImageBitmap(new Blob([event.data], { type: 'image/png' }));
    if (canvas.width !== picture.width) canvas.width = picture.width;
    if (canvas.height !== picture.height) canvas.height = picture.height;
    canvas.getContext('2d').drawImage(picture, 0, 0);
    picture.close();
    if (!shown) { shown = true; body.replaceChildren(canvas); }
  };
  link.onclose = event => { if (!view.signal.aborted) body.replaceChildren(h('div', { class: 'off' }, h('p', {}, event.reason ? `The connection ended: ${event.reason}.` : 'There is no screen now. Give the machine a graphics card under Hardware, and start it.'))); };
  const held = new Set();
  const release = () => { send(...[...held].map(key => ({ type: 'key', key, down: false }))); held.clear(); };
  for (const type of ['keydown', 'keyup']) canvas.addEventListener(type, event => {
    const key = qcode(event.code);
    if (!key) return;
    event.preventDefault();
    if (event.ctrlKey && event.altKey && key === 'esc') { release(); canvas.blur(); return; }
    if (type === 'keydown') held.add(key); else held.delete(key);
    send({ type: 'key', key, down: type === 'keydown' });
  });
  canvas.addEventListener('blur', () => held.size && release());
  const place = event => {
    const at = canvas.getBoundingClientRect(), part = (value, whole) => Math.round(Math.max(0, Math.min(1, value / whole)) * 32767);
    return { type: 'move', x: part(event.clientX - at.left, at.width), y: part(event.clientY - at.top, at.height) };
  };
  canvas.addEventListener('pointermove', event => {
    if (!waiting) setTimeout(() => { send(waiting); waiting = null; }, 30);
    waiting = place(event);
  });
  for (const type of ['pointerdown', 'pointerup']) canvas.addEventListener(type, event => {
    event.preventDefault();
    if (type === 'pointerdown') { canvas.focus({ preventScroll: true }); canvas.setPointerCapture(event.pointerId); }
    send(place(event), { type: 'button', button: ['left', 'middle', 'right'][event.button] || 'left', down: type === 'pointerdown' });
  });
  canvas.addEventListener('contextmenu', event => event.preventDefault());
  canvas.addEventListener('wheel', event => { event.preventDefault(); const button = event.deltaY < 0 ? 'wheel-up' : 'wheel-down'; send({ type: 'button', button, down: true }, { type: 'button', button, down: false }); }, { passive: false });
  const tap = (...names) => { send(...names.map(key => ({ type: 'key', key, down: true })), ...names.reverse().map(key => ({ type: 'key', key, down: false }))); };
  if (types) {
    tools.prepend(h('button', { type: 'button', onclick: () => tap('ctrl', 'alt', 'delete') }, 'Ctrl Alt Del'));
    // Phones have no keys of their own, so what is typed here is sent letter by letter.
    const typed = h('input', { placeholder: 'Type here', autocapitalize: 'none', autocomplete: 'off', 'aria-label': 'Type into the machine', style: 'min-height:2.1rem;width:9rem' });
    typed.addEventListener('beforeinput', event => {
      event.preventDefault();
      if (event.inputType.startsWith('delete')) tap('backspace');
      for (const letter of event.data || '') {
        const plain = { ' ': 'spc', '.': 'dot', ',': 'comma', '/': 'slash', '-': 'minus', '=': 'equal', ';': 'semicolon', "'": 'apostrophe', '\\': 'backslash', '`': 'grave_accent', '[': 'bracket_left', ']': 'bracket_right' };
        const above = { '!': '1', '@': '2', '#': '3', $: '4', '%': '5', '^': '6', '&': '7', '*': '8', '(': '9', ')': '0', _: 'minus', '+': 'equal', ':': 'semicolon', '"': 'apostrophe', '|': 'backslash', '~': 'grave_accent', '?': 'slash', '<': 'comma', '>': 'dot', '{': 'bracket_left', '}': 'bracket_right' };
        if (/[a-z0-9]/.test(letter)) tap(letter); else if (/[A-Z]/.test(letter)) tap('shift', letter.toLowerCase()); else if (plain[letter]) tap(plain[letter]); else if (above[letter]) tap('shift', above[letter]);
      }
    });
    typed.addEventListener('keydown', event => { if (event.key === 'Enter') { event.preventDefault(); tap('ret'); } });
    keys.append(typed, ...[['Enter', 'ret'], ['Esc', 'esc'], ['Tab', 'tab'], ['↑', 'up'], ['↓', 'down'], ['←', 'left'], ['→', 'right']].map(([name, key]) => h('button', { type: 'button', onclick: () => tap(key) }, name)));
  } else people.textContent = 'You can watch, not type.';
  body.append(h('div', { class: 'off' }, h('p', {}, 'Waiting for the first picture…')));
  view.signal.addEventListener('abort', () => link.close());
  return box;
}

/** Labs: the microkernel and Lattice. */
export function lab(view, id, { title, power = true, types = true, list = 'labs' } = {}) {
  const read = async () => Object.values(await api(list)).flat().find(one => one?.id === id);
  const start = open => {
    const why = h('p', { class: 'wrong', style: 'max-width:34rem' });
    read().then(one => { why.textContent = one.why || ''; }, () => {});
    const button = h('button', { type: 'button', class: 'main' }, 'Start it');
    button.addEventListener('click', async () => {
      button.disabled = true;
      button.textContent = 'Starting…';
      try { await api('labs/start', { id }); open(); } catch (error) { notice(error.message, 'bad'); button.disabled = false; button.textContent = 'Start it'; }
    });
    return h('div', { class: 'off' }, h('p', {}, power ? `${title} is off.` : `${title} is off. Whoever shared it can start it.`), why, power && button);
  };
  return terminal(view, `labs/${id}/console`, { title, types, off: start, on: async () => (await read()).status === 'running' });
}
