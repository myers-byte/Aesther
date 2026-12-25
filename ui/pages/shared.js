// What a guest sees: only the things that were shared with them.
import { api, h, session, View, state, part, press, notice, table, empty } from '../core.js';
import { terminal, screen, lab } from '../live.js';
import { talk, studio } from './develop.js';

export function shared(body) {
  const main = h('main', { class: 'page', style: 'margin:auto' }), view = new View(main);
  let inner = null;
  const place = h('div'), ends = h('span', { class: 'soft small' });
  const open = async item => {
    inner?.end();
    place.replaceChildren();
    inner = new View(place);
    view.signal.addEventListener('abort', () => inner.end());
    const may = right => item.rights.includes(right), id = item.id;
    const act = (label, action, body = {}) => press(label, async () => { await api(`vms/${id}/${action}`, body); notice('Done.', 'good'); setTimeout(() => open({ ...item, status: action === 'stop' ? 'stopped' : 'running' }), 900); });
    if (item.kind === 'lab') inner.add(lab(inner, id, { title: item.title, power: may('power'), types: may('use'), list: 'shared' }));
    if (item.kind === 'ai') inner.add(talk());
    if (item.kind === 'studio') { const { languages } = await api('languages'); await studio(inner, [id], languages); }
    if (item.kind === 'vm') {
      const picture = h('div');
      const see = what => picture.replaceChildren(what === 'screen' ? screen(inner, id, { types: may('use') }) : terminal(inner, `vms/${id}/console`, { title: id, types: may('use') }));
      inner.add(h('div', { class: 'row', style: 'margin-bottom:.75rem' }, press('Console', async () => see('console')), press('Screen', async () => see('screen')), may('power') && [act('Start', 'start'), act('Pause', 'pause'), act('Go on', 'resume'), act('Stop', 'stop')], may('copy') && act('Save this moment', 'checkpoint', { name: 'guest-' + Date.now().toString(36) })), picture);
      see('console');
    }
  };
  main.append(h('div', { class: 'head' }, h('div', {}, h('h1', {}, `Welcome, ${session.me.name}`), h('p', {}, 'This was shared with you. Whoever shared it sees your name while you are here.')), h('div', { class: 'row' }, ends, press('Leave', async () => { await api('sign-out', {}); location.href = '/'; }))));
  api('shared').then(({ items, ends: at }) => {
    if (at) ends.textContent = `Open until ${new Date(at * 1000).toLocaleString()}`;
    if (items.length > 1) main.append(h('nav', { class: 'row', style: 'margin-bottom:1rem', 'aria-label': 'Shared with you' }, items.map(item => press(({ studio: 'Studio in ' }[item.kind] || '') + item.title, () => open(item)))));
    main.append(place);
    if (items.length) open(items[0]); else main.append(empty('Nothing is shared any more.'));
  }, error => main.append(h('p', { class: 'wrong' }, error.message)));
  body.replaceChildren(main);
  return view;
}
