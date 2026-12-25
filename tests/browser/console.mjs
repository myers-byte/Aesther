// Use the console as people do, in a real browser: the first account, every page on two sizes, the live microkernel,
// a guest with a link, settings, and with AETHER_MACHINE a real Linux machine from making it to erasing it.
import assert from 'node:assert/strict';
import fs from 'node:fs';
const { chromium } = await import('playwright').catch(() => import('playwright-core'));

const base = process.env.AETHER_BASE_URL, shots = process.env.AETHER_SHOTS, machine = process.env.AETHER_MACHINE;
const kernel = process.env.AETHER_REQUIRE_MICROKERNEL === '1', password = 'correct horse battery';
const browser = await chromium.launch({ executablePath: process.env.CHROME || undefined, args: ['--no-sandbox'] });
const desk = { viewport: { width: 1280, height: 800 } }, phone = { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, colorScheme: 'dark' };
const problems = [];
const open = async (options, name) => {
  const page = await (await browser.newContext(options)).newPage();
  page.setDefaultTimeout(30_000);
  page.on('pageerror', error => problems.push(`${name} ${page.url()}: ${error.message}`));
  page.on('console', message => { if (message.type() === 'error' && !/status of (4\d\d|503)/.test(message.text())) problems.push(`${name} ${page.url()}: ${message.text()}`); });
  return page;
};
const go = async (page, path, ready = '#page h1') => {
  // The page left behind stays until the next is ready, so its heading is marked first.
  const moves = await page.evaluate(path => { if (location.hash === `#/${path}`) return false; document.querySelector('#page h1')?.setAttribute('data-before', ''); return true; }, path);
  await page.goto(`${base}/#/${path}`);
  if (moves) await page.waitForSelector('#page h1:not([data-before])');
  await page.waitForSelector(ready);
};
const press = (page, name, inside = 'body') => page.locator(inside).getByRole('button', { name, exact: true }).first().click();
const terminal = page => page.evaluate(() => document.querySelector('.xterm-rows')?.innerText.replaceAll('\u00a0', ' ') || '');
const until = async (what, look, seconds = 60) => {
  const end = Date.now() + seconds * 1000;
  for (;;) { const found = await look().catch(() => null); if (found) return found; assert(Date.now() < end, `never happened: ${what}`); await new Promise(done => setTimeout(done, 300)); }
};
const type = async (page, text) => { await page.locator('.xterm-helper-textarea').focus(); await page.keyboard.type(text); await page.keyboard.press('Enter'); };
const said = async page => (await page.locator('.output').first().innerText());

// --- the first account ---
const admin = await open(desk, 'desktop');
if (process.env.AETHER_SETUP_CODE_FILE && fs.existsSync(process.env.AETHER_SETUP_CODE_FILE)) {
  await admin.goto(`${base}/#setup=${fs.readFileSync(process.env.AETHER_SETUP_CODE_FILE, 'utf8').trim()}`);
  await admin.fill('[name=name]', 'ada');
  await admin.fill('[name=password]', 'short');
  await press(admin, 'Make the account');
  await admin.waitForSelector('.wrong:not(:empty)');
} else {
  await admin.goto(base);
  await admin.fill('[name=name]', 'ada');
}
await admin.fill('[name=password]', password);
await admin.click('button.main');
await admin.waitForSelector('.frame');
console.log('ok: signed in');

// --- every page, on two sizes ---
const small = await open({ ...phone, storageState: await admin.context().storageState() }, 'phone');
await small.goto(base);
await small.waitForSelector('.frame');
const pages = await admin.locator('.rail [data-page]').evaluateAll(links => links.map(link => link.dataset.page));
assert(pages.length >= 44, `only ${pages.length} pages`);
for (const [name, page] of [['desktop', admin], ['phone', small]]) {
  for (const id of [...pages, 'me', 'machines/new']) {
    await go(page, id);
    await page.waitForTimeout(350);
    // Without the microkernel, its page rightly says so.
    const wrong = (await page.locator('#page .wrong:not(:empty)').allInnerTexts()).filter(text => kernel || !/its kernel is not here/.test(text));
    const bar = await page.evaluate(() => { const bar = document.querySelector('.bar'), at = bar.getBoundingClientRect(); return { wide: document.documentElement.scrollWidth - innerWidth, low: getComputedStyle(bar).display === 'none' ? 0 : Math.round(at.bottom - innerHeight) }; });
    assert.deepEqual([wrong, bar.wide <= 1, bar.low <= 1], [[], true, true], `${name} ${id}: ${JSON.stringify(bar)}`);
    if (shots) await page.screenshot({ path: `${shots}/${name}-${id.replace('/', '-')}.png` });
  }
}
await small.locator('.bar button').click();
await small.locator('.rail').getByRole('link', { name: 'Hardware' }).click();
await small.waitForFunction(() => document.querySelector('h1').innerText === 'Hardware' && !document.querySelector('.rail.open'));
console.log(`ok: ${pages.length} pages on two sizes`);

// --- finding things ---
await admin.keyboard.press('Control+k');
await admin.locator('dialog input').fill('firewall');
await admin.locator('dialog .item').first().click();
await admin.waitForFunction(() => location.hash === '#/networks');
await go(admin, 'ask');
await admin.fill('[name=question]', 'how do I rewind a guest');
await press(admin, 'Ask', '#page');
await admin.waitForSelector('#page ol h3');

// --- settings, a network, a secret, a key ---
await go(admin, 'settings');
await admin.waitForSelector('[name=AETHER_CARBON_G_PER_KWH], [name=AETHER_ALERT_WEBHOOK]');
await admin.fill('[name=AETHER_ALERT_WEBHOOK]', `https://example.com/hook/${Date.now()}`);
await admin.locator('form', { has: admin.locator('[name=AETHER_ALERT_WEBHOOK]') }).getByRole('button', { name: 'Save' }).click();
await admin.getByText('Saved.').waitFor();
await go(admin, 'networks');
await press(admin, 'New network');
await admin.fill('dialog [name=name]', 'shop');
await admin.fill('dialog [name=rules]', 'web may reach db on nonsense-port');
await press(admin, 'Save the rules');
await admin.waitForSelector('dialog .wrong:not(:empty)');
await admin.fill('dialog [name=rules]', 'web may reach db on postgres');
await press(admin, 'Save the rules');
await admin.getByText('web may reach db on tcp/5432').waitFor();
await press(admin, 'Remove', '#page');
await go(admin, 'keys');
await press(admin, 'New key');
await admin.fill('dialog [name=label]', 'terraform');
await press(admin, 'Make it');
assert.match(await admin.locator('dialog [aria-label=Key]').inputValue(), /^aek_/);
await press(admin, 'Copy', 'dialog').catch(() => {});
await go(admin, 'jobs');
await press(admin, 'New job');
await admin.locator('dialog select').first().selectOption('host_snapshot');
await press(admin, 'Start', 'dialog');
await until('the job to end', () => admin.locator('#page .state', { hasText: 'completed' }).count(), 30);
console.log('ok: settings, networks, keys, jobs');

// --- the microkernel, and a guest who may only use that ---
if (kernel) {
  await go(admin, 'microkernel');
  await press(admin, 'Start it');
  await until('the microkernel’s shell', async () => (await terminal(admin)).includes('aether>'));
  await type(admin, 'write note.txt hello from the browser');
  await type(admin, 'cat note.txt');
  await until('its answer', async () => (await terminal(admin)).match(/\n\s*hello from the browser/));
  await press(admin, 'crash disk');
  await until('the driver to come back', async () => { await type(admin, 'ls'); return (await terminal(admin)).match(/note\.txt\s+\d+ bytes/); }, 30);
  await admin.setInputFiles('#page input[type=file]', { name: 'from-here.txt', mimeType: 'text/plain', buffer: Buffer.from('sent with the browser') });
  await admin.locator('#page td', { hasText: 'from-here.txt' }).waitFor();

  await go(admin, 'guests');
  await press(admin, 'New guest link');
  await admin.locator('dialog select').first().selectOption('lab:microkernel');
  await admin.fill('dialog [name=label]', 'For Bo');
  await press(admin, 'Make the link');
  const link = await admin.locator('dialog [aria-label=Link]').inputValue();
  const guest = await open(phone, 'guest');
  await guest.goto(link);
  await guest.fill('[name=name]', 'Bo');
  await press(guest, 'Come in');
  await until('the guest’s shell', async () => (await terminal(guest)).includes('aether>'));
  await type(guest, 'cat note.txt');
  await until('the guest’s answer', async () => (await terminal(guest)).includes('hello from the browser'));
  assert.equal(await guest.evaluate(async () => (await fetch('/api/vms')).status), 403);
  // A keyboard on the screen hands over text: letter by letter, or a word that it changes as you go.
  const keyboard = await guest.context().newCDPSession(guest);
  await guest.locator('.xterm-screen').tap();
  for (const letter of 'write touch.txt one letter at a time') await keyboard.send('Input.insertText', { text: letter });
  await guest.keyboard.press('Enter');
  for (const word of ['w', 'we', 'wri', 'write']) await keyboard.send('Input.imeSetComposition', { text: word, selectionStart: word.length, selectionEnd: word.length });
  await keyboard.send('Input.insertText', { text: 'write' });
  await keyboard.send('Input.insertText', { text: ' word.txt a word that changed' });
  await guest.keyboard.press('Enter');
  await type(guest, 'write keys.txt Real Keys, too: a B');
  await type(guest, 'cat touch.txt');
  await type(guest, 'cat word.txt');
  await type(guest, 'cat keys.txt');
  await until('text from a keyboard on the screen', async () => { const all = await terminal(guest); return /\n\s*one letter at a time/.test(all) && /\n\s*a word that changed/.test(all) && /\n\s*Real Keys, too: a B\s/.test(all) && all.includes('> cat keys.txt'); }, 20)
    .catch(async error => { console.log(await terminal(guest)); throw error; });
  if (shots) await guest.screenshot({ path: `${shots}/phone-guest.png` });
  await admin.keyboard.press('Escape');
  await press(admin, 'Close it', '#page');
  await until('the guest to be out', async () => /ended|access|off/i.test(await guest.locator('body').innerText()), 15);
  assert.equal(await guest.evaluate(async () => (await fetch('/api/shared')).status), 401);
  await go(admin, 'microkernel');
  await press(admin, 'Turn it off');
  console.log('ok: microkernel and guest link');
}

// --- a whole Linux machine ---
if (machine) {
  await go(admin, 'machines/new', '#page form');
  await admin.selectOption('[name=os]', machine);
  await admin.fill('[name=name]', 'web');
  await admin.fill('[name=memory_mib]', process.env.AETHER_MACHINE_MIB || '768');
  await admin.fill('[name=cpus]', '1');
  await admin.fill('[name=disk_gib]', '12');
  await admin.fill('[name=packages]', 'python3');
  await press(admin, 'Make the machine');
  await until('the machine', async () => admin.url().endsWith('#/machines/web'), 600);
  await until('a root shell on its console', async () => { await type(admin, 'id -un'); return (await terminal(admin)).match(/\nroot/); }, 900);
  console.log('ok: made a machine and typed in its console');
  await until('its agent and Python', async () => admin.evaluate(async () => (await (await fetch('/api/vms/web/languages')).json()).installed?.includes('python')), 600);
  await go(admin, 'studio/python', '.cm-content');
  await press(admin, 'Run', '#page');
  await until('the program', async () => (await said(admin)).includes('Hello from Python'), 90);
  console.log('ok: ran code in the Studio');
  await go(admin, 'machines/web');
  await press(admin, 'Save this moment');
  await admin.fill('dialog [name=name]', 'fresh');
  await press(admin, 'Save', 'dialog');
  await until('the moment', async () => !(await admin.locator('dialog').count()), 180);
  await go(admin, 'machines/web/moments');
  await press(admin, 'Copy from here');
  await admin.fill('dialog [name=id]', 'web-2');
  await press(admin, 'Make the copy');
  await until('the copy', async () => !(await admin.locator('dialog').count()), 180);
  await go(admin, 'machines/web-2');
  await until('the copy’s console', async () => { await type(admin, 'echo copy-$((40+2))'); return (await terminal(admin)).includes('copy-42'); }, 120);
  if (shots) { await go(admin, 'timelines'); await admin.waitForTimeout(1500); await admin.screenshot({ path: `${shots}/desktop-timelines-real.png` }); }
  await go(admin, 'machines/web-2/moments');
  await press(admin, 'Throw the copy away');
  await press(admin, 'Throw away', 'dialog');
  await admin.waitForFunction(() => location.hash === '#/machines');
  await go(admin, 'machines/web', '#page h1:text-is("web")');
  await press(admin, 'Stop', '#page .head');
  await press(admin, 'Erase');
  await press(admin, 'Erase it', 'dialog');
  await admin.waitForFunction(() => location.hash === '#/machines');
  await until('it to be gone', async () => !(await admin.locator('#page td', { hasText: /^web$/ }).count()), 20);
  console.log('ok: saved, copied, threw away and erased');
}
assert.deepEqual(problems, []);
console.log('PASS: console');
await browser.close();
