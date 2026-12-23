// Use Studio as a person would: make a game, save it, play it, break it, reopen it and delete it.
import assert from 'node:assert/strict';
import { chromium } from 'playwright';

const base = process.env.AETHER_BASE_URL ?? 'http://127.0.0.1:8787';
const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1280, height: 860 } });
const errors = [];
page.on('pageerror', error => errors.push(error.message));
page.on('dialog', dialog => dialog.accept());
const says = text => page.locator('#status').filter({ hasText: text }).waitFor({ timeout: 20000 });

await page.goto(base + '/studio');
await page.fill('#token', 'wrong');
await page.press('#token', 'Tab');
await says('missing or wrong');
await page.fill('#token', process.env.AETHER_OPERATOR_TOKEN);
await page.press('#token', 'Tab');
await says('Ready');

await page.selectOption('#starter', 'game');
await page.click('#save');
await says('game.html saved');
const canvas = page.frameLocator('#preview').locator('#c');
await canvas.waitFor();
const frame = () => canvas.evaluate(node => node.toDataURL());
const first = await frame();
await page.waitForTimeout(300);
assert.notEqual(await frame(), first, 'the game must be moving');
const reach = await canvas.evaluate(() => fetch('/api/health').then(() => 'reached', () => 'blocked'));
assert.equal(reach, 'blocked', 'a preview must not reach the control plane');

await page.fill('#editor', '<script>nope()</' + 'script>');
await page.locator('#output').filter({ hasText: 'nope is not defined' }).waitFor();
await page.locator('#files button', { hasText: 'game.html' }).click();
await says('game.html opened');
assert.match(await page.inputValue('#editor'), /requestAnimationFrame/);

await page.selectOption('#starter', 'python');
await page.click('#run');
await says('Save a checkpoint');
await page.locator('#files button', { hasText: 'game.html' }).click();
await says('game.html opened');
await page.click('#delete');
await says('game.html deleted');

for (const view of ['machine', 'ai', 'code']) {
  await page.click(`[data-tab=${view}]`);
  await says('Ready');
}
await page.setViewportSize({ width: 390, height: 844 });
for (const view of ['machine', 'ai', 'code']) {
  await page.click(`[data-tab=${view}]`);
  const over = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
  assert.ok(over <= 0, `${view} is ${over}px too wide for a phone`);
}
assert.deepEqual(errors.filter(text => !text.includes('nope')), []);
await browser.close();
console.log('PASS: Studio');
