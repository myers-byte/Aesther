// The frame around every page: signing in, finding pages, and moving between them.
import { api, session, h, s, pages, GROUPS, View, can, form, notice, press, dialog, empty } from './core.js';
import './pages/start.js';
import './pages/machines.js';
import './pages/develop.js';
import './pages/kernels.js';
import './pages/hypervisors.js';
import './pages/automate.js';
import './pages/trust.js';
import './pages/watch.js';
import './pages/admin.js';
import { shared } from './pages/shared.js';

const keep = { get: name => { try { return localStorage.getItem(name); } catch { return null; } }, set: (name, value) => { try { localStorage.setItem(name, value); } catch { /* private browsing */ } } };
const look = keep.get('look');
if (look) document.documentElement.dataset.look = look;
export function setLook(value) { keep.set('look', value); if (value) document.documentElement.dataset.look = value; else delete document.documentElement.dataset.look; }
addEventListener('aether-look', event => setLook(event.detail));

const visible = () => [...pages.values()].filter(page => session.me.open || can(page.role));
let view, frame;

// --- before signing in ---------------------------------------------------------

function horizon() {
  // Five machines through time: they split, and one line goes on.
  const line = (d, on, wide = 3) => s('path', { d, fill: 'none', stroke: on ? '#5fd0a5' : '#5b7a9d', 'stroke-width': wide, 'stroke-linecap': 'round' });
  const stop = (x, y, on) => s('circle', { cx: x, cy: y, r: 9, fill: '#17253a', stroke: on ? '#5fd0a5' : '#8db0ff', 'stroke-width': 4 });
  return s('svg', { viewBox: '0 0 900 700', preserveAspectRatio: 'xMidYMid slice', 'aria-hidden': 'true' },
    line('M-20 430H920', true, 5), line('M180 430c60 0 40-130 110-130H920'), line('M400 300c60 0 40-110 110-110H700'), line('M400 300c60 0 40-190 110-190h150'),
    line('M320 430c60 0 40 120 110 120h300'), stop(180, 430, true), stop(320, 430, true), stop(400, 300), stop(620, 430, true), stop(700, 190), stop(660, 110), stop(730, 550));
}
function gate(title, about, content) {
  view?.end();
  document.body.replaceChildren(h('div', { class: 'gate' }, h('div', { class: 'view' }, horizon()), h('main', {}, h('a', { class: 'mark', href: '/', style: 'padding:0' }, h('img', { src: '/ui/icon.svg', alt: '' }), 'AETHER'), h('div', {}, h('h1', {}, title), about && h('p', { class: 'soft', style: 'margin-top:.5rem' }, about)), content)));
  document.querySelector('input')?.focus();
}
const enter = async (path, values) => { await api(path, values, { quiet: true }); history.replaceState(null, '', location.pathname + '#/'); await begin(); };

function setUp(code) {
  gate('Make the first account', 'It controls everything here: machines, people and settings.', form({
    code: { title: 'Set-up code', need: true, value: code, help: 'Run “aether setup” on this computer to see it.' },
    name: { title: 'Your name', need: true, holder: 'ada', help: 'Lower-case letters. It is written beside everything you do.', auto: 'username' },
    password: { title: 'Password', kind: 'secret', need: true, help: 'At least 10 characters.', auto: 'new-password' },
  }, 'Make the account', values => enter('setup', values), { extra: session.me.open && h('button', { type: 'button', class: 'plain', onclick: () => { build(); route(); } }, 'Look around first') }));
}
function signIn() {
  gate('Sign in', '', form({
    name: { title: 'Name', need: true, auto: 'username' },
    password: { title: 'Password', kind: 'secret', need: true, auto: 'current-password' },
  }, 'Sign in', values => enter('sign-in', values)));
}
function join(token) {
  gate('You have been invited', 'Someone shared a machine or a tool with you. They see your name while you are here.', form({
    name: { title: 'Your name', need: true, auto: 'given-name' },
  }, 'Come in', values => enter('join', { token, name: values.name })));
}

// --- the frame --------------------------------------------------------------------

const ICONS = {
  home: 'M3 14h18M8 14c4 0 3-8 7-8h6M8 14a2 2 0 1 0 0 .1',
  machines: 'M4 5h16v11H4zM9 20h6M12 16v4',
  studio: 'M8 7l-5 5 5 5M16 7l5 5-5 5M14 4l-4 16',
  microkernel: 'M8 8h8v8H8zM5 5h14v14H5zM9 2v3M15 2v3M9 19v3M15 19v3M2 9h3M2 15h3M19 9h3M19 15h3',
  all: 'M4 6h16M4 12h16M4 18h16',
};
const icon = name => s('svg', { viewBox: '0 0 24 24', fill: 'none', stroke: 'currentColor', 'stroke-width': 2, 'stroke-linecap': 'round', 'stroke-linejoin': 'round', 'aria-hidden': 'true' }, s('path', { d: ICONS[name] }));

function find() {
  const input = h('input', { type: 'search', placeholder: 'A page, a technology, or a question', 'aria-label': 'Find' });
  const found = h('div', { class: 'stack', style: 'margin-top:1rem;gap:.25rem' });
  const box = dialog('Find', h('div', {}, input, found));
  const show = () => {
    const words = input.value.toLowerCase().split(/\s+/).filter(Boolean);
    const hits = visible().filter(page => words.every(word => `${page.title} ${page.about} ${page.words} ${page.group}`.toLowerCase().includes(word))).slice(0, 9);
    found.replaceChildren(...hits.map(page => h('a', { class: 'item', style: 'display:block;padding:.5rem;color:inherit;text-decoration:none', href: '#/' + page.id, onclick: () => box.close() }, h('b', {}, page.title), h('div', { class: 'soft small' }, page.about))),
      ...(words.length > 1 && can('viewer') ? [h('a', { class: 'button', href: '#/ask/' + encodeURIComponent(input.value), onclick: () => box.close() }, `Ask the guides: “${input.value}”`)] : []));
  };
  input.addEventListener('input', show);
  input.addEventListener('keydown', event => { if (event.key === 'Enter') { found.querySelector('a')?.click(); } });
  show();
}
addEventListener('keydown', event => { if ((event.ctrlKey || event.metaKey) && event.key === 'k' && frame) { event.preventDefault(); find(); } });

function build() {
  const rail = h('aside', { class: 'rail', id: 'all-pages' },
    h('a', { class: 'mark', href: '#/' }, h('img', { src: '/ui/icon.svg', alt: '' }), 'AETHER'),
    h('button', { class: 'find', onclick: find }, 'Find', h('span', { class: 'soft small' }, 'Ctrl K')),
    h('nav', { 'aria-label': 'All pages' }, GROUPS.map(group => {
      const inside = visible().filter(page => page.group === group);
      return inside.length > 0 && h('div', {}, h('h2', {}, group), inside.map(page => h('a', { class: 'item', href: '#/' + page.id, 'data-page': page.id }, page.title)));
    })),
    h('h2', {}, session.me.name || 'Not signed in'),
    session.me.signed_in ? h('a', { class: 'item', href: '#/me' }, 'Your account') : h('a', { class: 'item', href: '#/', onclick: event => { event.preventDefault(); setUp(''); } }, 'Make the first account'));
  const more = h('button', { 'aria-expanded': 'false', 'aria-controls': 'all-pages', onclick: () => open(!rail.classList.contains('open')) }, icon('all'), 'All');
  const open = on => { rail.classList.toggle('open', on); more.setAttribute('aria-expanded', on); };
  rail.addEventListener('click', event => { if (event.target.closest('a')) open(false); });
  const bar = h('nav', { class: 'bar', 'aria-label': 'Main pages' }, [['home', 'Home'], ['machines', 'Machines'], ['studio', 'Studio'], ['microkernel', 'Kernel']].map(([id, name]) => h('a', { href: '#/' + id, 'data-page': id, onclick: () => open(false) }, icon(id), name)), more);
  const main = h('main', { class: 'page', id: 'page', tabindex: '-1' });
  document.body.replaceChildren(h('a', { class: 'skip button', href: '#page', onclick: event => { event.preventDefault(); main.focus(); } }, 'Go to the page'), h('div', { class: 'frame' }, rail, main), bar);
  frame = { main, rail };
}

function route() {
  if (!frame) return;
  const [id = 'home', ...rest] = decodeURI(location.hash.replace(/^#\/?/, '')).split('/').filter(Boolean).map(decodeURIComponent);
  view?.end();
  for (const box of document.querySelectorAll('dialog')) box.close();
  frame.main.replaceChildren();
  view = new View(frame.main);
  for (const link of document.querySelectorAll('[data-page]')) link.toggleAttribute('aria-current', link.dataset.page === id);
  const page = pages.get(id);
  if (!page || !(session.me.open || can(page.role))) {
    view.add(h('div', { class: 'head' }, h('h1', {}, page ? 'You need another role for this' : 'There is no such page')), empty(page ? `This page is for the ${page.role} role. Ask an admin.` : 'It may have moved.', h('a', { class: 'button', href: '#/' }, 'Go home')));
    return;
  }
  document.title = `${page.title} – AETHER`;
  if (!page.bare) view.add(h('div', { class: 'head' }, h('div', {}, h('h1', {}, page.title), h('p', {}, page.about)), view.actions = h('div', { class: 'row' })));
  scrollTo(0, 0);
  const now = view;
  Promise.resolve().then(() => page.draw(now, ...rest)).catch(error => { if (error.name !== 'AbortError') now.add(h('p', { class: 'wrong', role: 'alert' }, error.message)); });
}
addEventListener('hashchange', () => { const invited = location.hash.match(/^#join=([\w-]+)/); if (invited) begin(); else route(); });

pages.set('me', { id: 'me', group: '', title: 'Your account', about: 'Your password, how the console looks, and signing out.', words: '', role: 'viewer', draw(view) {
  view.add(h('div', { class: 'halves' },
    h('section', {}, h('h2', {}, 'Look'), h('div', { class: 'picks' }, [['', 'Like this device'], ['light', 'Light'], ['dark', 'Dark']].map(([value, name]) => h('label', {}, h('input', { type: 'radio', name: 'look', checked: (keep.get('look') || '') === value, onchange: () => setLook(value) }), name)))),
    session.me.signed_in && h('section', {}, h('h2', {}, 'Change your password'), form({ old: { title: 'Password now', kind: 'secret', need: true, auto: 'current-password' }, new: { title: 'New password', kind: 'secret', need: true, help: 'At least 10 characters. Other devices are signed out.', auto: 'new-password' } }, 'Change it', async (values, whole) => { await api('me/password', values); whole.reset(); notice('Your password was changed.', 'good'); })),
    session.me.signed_in && h('section', {}, h('h2', {}, 'Leave'), press('Sign out', async () => { await api('sign-out', {}); location.reload(); }))));
} });

async function begin() {
  try { session.me = await api('me', undefined, { quiet: true }); } catch (error) {
    gate('AETHER does not answer', error.message, press('Try again', begin));
    return;
  }
  const invited = location.hash.match(/^#join=([\w-]+)/), code = location.hash.match(/^#setup=([\w-]+)/);
  if (invited && session.me.role !== 'admin') join(invited[1]);
  else if (!session.me.ready && !session.me.signed_in) setUp(code?.[1]);
  else if (session.me.role === 'guest') { view?.end(); view = shared(document.body); }
  else if (session.me.signed_in) { build(); route(); } else signIn();
}
session.onSignedOut = () => { if (session.me?.role === 'guest') { view?.end(); session.me = null; gate('Your access has ended', 'Ask whoever sent you the link for a new one.'); } else if (session.me?.signed_in) { session.me = null; frame = null; signIn(); notice('You were signed out.'); } else if (session.me?.open) notice('Make the first account to change things here.', 'bad', h('a', { href: '#/', onclick: event => { event.preventDefault(); setUp(''); } }, 'Make it now')); };
begin();
