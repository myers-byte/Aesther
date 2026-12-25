import { page, api, h, s, go, part, state, table, empty, press, notice, plain, when, size, mib, chart, session, can, facts } from '../core.js';
import { lab, terminal } from '../live.js';

/** Machines as lines through time. A stop is a saved moment; a line that leaves one is a copy. */
export function track(machines, timelines) {
  const saved = timelines.checkpoints.filter(one => one.created_at), copies = Object.fromEntries(timelines.branches.map(one => [one.id, one.checkpoint]));
  const originals = machines.filter(one => !(one.id in copies));
  if (!saved.length && machines.length < 2) return null;
  const now = Date.now() / 1000, first = Math.min(now - 600, ...saved.map(one => one.created_at)), width = 960, left = 130, right = 40;
  const x = at => left + 40 + ((at - first) / (now - first || 1)) * (width - left - right - 60);
  const rows = new Map();
  for (const one of originals) {
    rows.set(one.id, rows.size);
    for (const copy of machines) if (copy.id in copies && saved.find(p => p.name === copies[copy.id])?.source === one.id) rows.set(copy.id, rows.size);
  }
  for (const one of machines) if (!rows.has(one.id)) rows.set(one.id, rows.size);
  const y = id => 30 + rows.get(id) * 52, marks = [];
  for (const one of machines) {
    const from = saved.find(p => p.name === copies[one.id]), on = ['running', 'paused'].includes(one.status), begin = from && rows.has(from.source) ? x(from.created_at) : left;
    if (from && rows.has(from.source)) marks.push(s('path', { class: 'fork', d: `M${begin} ${y(from.source)}C${begin + 26} ${y(from.source)} ${begin} ${y(one.id)} ${begin + 30} ${y(one.id)}` }));
    marks.push(s('path', { class: 'line' + (on ? ' on' : ''), d: `M${begin + (from ? 30 : 0)} ${y(one.id)}H${width - right}` }),
      s('a', { href: `#/machines/${one.id}` }, s('text', { x: from ? begin + 34 : 0, y: y(one.id) + (from ? 20 : 5) }, one.id), !from && s('text', { class: 'soft', x: 0, y: y(one.id) + 21 }, one.status)));
  }
  const spots = {};
  for (const point of saved) {
    if (!rows.has(point.source)) continue;
    const at = x(point.created_at), near = (spots[point.source] ||= []).some(other => Math.abs(other - at) < 90);
    spots[point.source].push(at);
    marks.push(s('a', { href: '#/timelines' }, s('title', {}, `${point.name}, saved ${new Date(point.created_at * 1000).toLocaleString()}`), s('circle', { class: 'stop', cx: at, cy: y(point.source), r: 7 }), !near && s('text', { class: 'soft', x: at, y: y(point.source) - 13, 'text-anchor': 'middle' }, point.name)));
  }
  return h('div', { class: 'track' }, s('svg', { viewBox: `0 0 ${width} ${40 + rows.size * 52}`, role: 'img', 'aria-label': 'Machines, their saved moments and their copies, through time' }, marks));
}

page('home', { group: 'Start', title: 'Home', about: 'What is running now, and how it got there.', words: 'overview dashboard', bare: true }, async view => {
  const [fleet, labs] = await Promise.all([api('vms'), api('labs')]);
  const running = fleet.instances.filter(one => one.status === 'running'), kernel = labs.labs.find(one => one.id === 'microkernel');
  const first = running.length ? running[0].id : null;
  view.add(h('div', { class: 'head' }, h('div', {}, h('h1', {}, running.length ? `${running.length === 1 ? 'One machine is' : running.length + ' machines are'} running` : 'Start a computer'), h('p', {}, running.length ? `This is ${first}. Click in it and type.` : 'The microkernel is a whole small computer, written for AETHER. It starts in a second or two, right here.')),
    h('div', { class: 'row' }, can('operator') && go('New machine', 'machines/new', 'main'), go('All machines', 'machines'))));
  view.add(first ? terminal(view, `vms/${first}/console`, { title: first, types: can('operator') }) : kernel.missing.length ? h('div', { class: 'stage' }, h('div'), h('div', { class: 'off' }, h('p', {}, `The microkernel cannot start here: ${kernel.missing.join('; ')}.`), go('Choose an operating system', 'systems'))) : lab(view, 'microkernel', { title: 'The microkernel', power: can('operator'), types: can('operator') }));

  view.add(h('div', { class: 'stack wide', style: 'margin-top:2rem' },
    view.live(async () => ({ fleet: await api('vms'), timelines: await api('timelines') }), ({ fleet, timelines }) => {
      const picture = track(fleet.instances.filter(one => one.id !== 'default' || one.status !== 'stopped'), timelines);
      return picture && part('Through time', h('p', { class: 'soft small' }, 'Each line is a machine. A stop is a moment you saved, and a line that leaves one is a copy that went its own way.'), picture);
    }, 5),
    h('div', { class: 'halves' },
      view.live(() => api('pulse'), ({ host }) => {
        const last = host.at(-1);
        return part('This computer', last ? h('div', { class: 'stack' }, chart(host.slice(-120), [['cpu', last.cpu_is_own ? 'Processor, AETHER’s part' : 'Processor']], { top: 100, unit: '%' }), h('div', {}, h('div', { class: 'row apart small' }, h('span', {}, 'Memory'), h('span', { class: 'soft' }, `${mib(last.memory_mib)} of ${mib(last.memory_total_mib)}`)), h('div', { class: 'gauge' }, h('i', { style: `width:${(100 * last.memory_mib) / last.memory_total_mib}%` })))) : empty('Readings appear in a few seconds.'));
      }, 2),
      h('div', { class: 'stack wide' },
        view.live(() => api('alerts'), ({ active }) => part('Needs you', active.length ? h('ul', { class: 'stack' }, active.map(one => h('li', {}, state(one.name, 'bad'), ` ${one.text}`, h('p', { class: 'soft small' }, one.do)))) : h('p', { class: 'soft' }, 'Nothing. Alerts appear here with what to do about them.')), 6),
        can('viewer') && view.live(() => api('audit'), ({ events }) => part('Lately', events.length ? h('ul', { class: 'stack', style: 'gap:.4rem' }, events.slice(0, 6).map(one => h('li', { class: 'small' }, h('b', {}, one.actor.replace(/^(person|guest):/, '').replace('authenticated_operator', 'operator')), ` ${plain(one.event)} `, h('span', { class: 'soft' }, one.subject.replace('/api/', ''), ' ', when(one.created))))) : h('p', { class: 'soft' }, 'Nothing has been done yet.')), 6)))));
});

page('ask', { group: 'Start', title: 'Ask', about: 'Search the guides and a machine’s history. With a local model running, you also get an answer.', words: 'help documentation manual question knowledge' }, async (view, question = '') => {
  const { instances } = await api('vms'), answer = h('div', { class: 'stack' });
  const { form } = await import('../core.js');
  const whole = form({
    question: { title: 'Question', need: true, value: question, holder: 'How do I go back to an earlier moment?' },
    guest: { title: 'About a machine', choices: { '': 'None in particular', ...Object.fromEntries(instances.map(one => [one.id, one.id])) } },
  }, 'Ask', async values => {
    const found = await api('ask', { question: values.question, guest: values.guest || undefined });
    answer.replaceChildren(found.answer ? h('p', { class: 'sheet', style: 'white-space:pre-wrap' }, found.answer) : h('p', { class: 'soft' }, 'No model is running, so these are the passages that fit. ', h('a', { href: '#/ai' }, 'Start a model')),
      h('ol', { class: 'stack' }, found.passages.map((one, at) => h('li', {}, h('h3', {}, `${at + 1}. ${one.title}`), h('p', { style: 'white-space:pre-wrap' }, one.text), h('p', { class: 'soft small' }, one.source)))));
  });
  view.add(h('div', { class: 'stack wide' }, whole, answer));
  if (question) whole.requestSubmit();
});
