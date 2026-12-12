import { chromium } from 'playwright';
import { stat } from 'node:fs/promises';

const base = process.env.STOCHASTICA_BASE_URL || 'http://127.0.0.1:8787';
const browser = await chromium.launch({
  headless: true,
  args: ['--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream']
});
const context = await browser.newContext({ acceptDownloads: true });
await context.grantPermissions(['microphone'], { origin: base });
const page = await context.newPage();
await page.emulateMedia({ colorScheme: 'dark' });
const errors = [];
page.on('pageerror', error => errors.push(String(error)));
try {
  const response = await page.goto(`${base}/stochastica/engineering.html`, { waitUntil: 'domcontentloaded' });
  if (!response?.ok()) throw new Error(`integrated engineering UI returned HTTP ${response?.status()}`);

  await page.locator('nav button[data-t="mesh"]').click();
  const acousticTheme = await page.evaluate(() => ({ scheme: getComputedStyle(document.documentElement).colorScheme, background: getComputedStyle(document.body).backgroundColor }));
  if (acousticTheme.scheme !== 'light' || acousticTheme.background !== 'rgb(233, 238, 242)') throw new Error(`Acoustic Mesh did not retain light theme under dark OS preference: ${JSON.stringify(acousticTheme)}`);
  const meshControls = await page.locator('#t-mesh button').first().evaluate(el => ({ background: getComputedStyle(el).backgroundColor, color: getComputedStyle(el).color }));
  if (meshControls.background !== 'rgb(223, 243, 239)' || meshControls.color !== 'rgb(11, 93, 80)') throw new Error(`Acoustic Mesh controls lost light-theme contrast: ${JSON.stringify(meshControls)}`);
  const meshCanvas = await page.locator('#t-mesh canvas').first().evaluate(el => getComputedStyle(el).backgroundColor);
  if (meshCanvas !== 'rgb(243, 246, 248)') throw new Error(`Acoustic Mesh canvas remained dark: ${meshCanvas}`);
  const meshWarning = await page.locator('#t-mesh .warn').first().evaluate(el => getComputedStyle(el).backgroundColor);
  if (meshWarning !== 'rgb(255, 244, 214)') throw new Error(`Acoustic Mesh warning panel remained dark: ${meshWarning}`);
  const harvesterPage = await context.newPage();
  await harvesterPage.emulateMedia({ colorScheme: 'dark' });
  const harvesterResponse = await harvesterPage.goto(`${base}/stochastica/harvester.html`, { waitUntil: 'domcontentloaded' });
  if (!harvesterResponse?.ok()) throw new Error(`standalone Harvester returned HTTP ${harvesterResponse?.status()}`);
  const harvesterTheme = await harvesterPage.evaluate(() => ({ scheme: getComputedStyle(document.documentElement).colorScheme, background: getComputedStyle(document.body).backgroundColor }));
  if (harvesterTheme.scheme !== 'light' || harvesterTheme.background !== 'rgb(233, 238, 242)') throw new Error(`Harvester did not retain light theme under dark OS preference: ${JSON.stringify(harvesterTheme)}`);
  const standaloneControls = await harvesterPage.locator('button').first().evaluate(el => getComputedStyle(el).backgroundColor);
  if (standaloneControls !== 'rgb(223, 243, 239)') throw new Error(`Standalone Harvester controls remained dark: ${standaloneControls}`);
  const standaloneWarning = await harvesterPage.locator('.warn').first().evaluate(el => getComputedStyle(el).backgroundColor);
  if (standaloneWarning !== 'rgb(255, 244, 214)') throw new Error(`Standalone Harvester warning panel remained dark: ${standaloneWarning}`);
  await harvesterPage.close();

  const tabs = page.locator('nav button');
  if (await tabs.count() !== 12) throw new Error(`expected 12 tabs, found ${await tabs.count()}`);
  for (let i = 0; i < await tabs.count(); i++) {
    const tab = tabs.nth(i);
    const key = await tab.getAttribute('data-t');
    await tab.click();
    const active = await page.locator('main section.on').getAttribute('id');
    if (active !== `t-${key}`) throw new Error(`tab ${key} activated ${active}`);
  }

  await page.locator('nav button[data-t="harvest"]').click();
  if ((await page.locator('#fCred').innerText()).trim() !== '0 bits') throw new Error('sensor entropy credit is not zero');
  if (!(await page.locator('#fReseedNow').isDisabled())) throw new Error('unsafe Fortuna reseed control is enabled');
  if (!(await page.locator('#fOut32').isDisabled())) throw new Error('unsafe Fortuna output control is enabled');
  if (!(await page.locator('#keyMode option[value="pure"]').isDisabled())) throw new Error('pure sensor-seeded Fortuna mode is not disabled');
  await page.locator('#fSelfTest').click();
  await page.waitForFunction(() => {
    const t = document.querySelector('#fStatus')?.textContent || '';
    return t.includes('PASS SHA3-256 empty-message known-answer') && t.includes('PASS AES-256-CTR encrypt/decrypt round-trip');
  }, null, { timeout: 10000 });

  await page.locator('nav button[data-t="cock"]').click();
  const downloadPromise = page.waitForEvent('download');
  await page.locator('#bKey').click();
  const download = await downloadPromise;
  const downloadedPath = await download.path();
  if (!downloadedPath) throw new Error('OS-CSPRNG key download did not produce a file');
  const downloaded = await stat(downloadedPath);
  if (downloaded.size !== 32) throw new Error(`expected a 32-byte OS-CSPRNG key, downloaded ${downloaded.size} bytes`);
  await page.locator('#vaultOut').waitFor({ state: 'visible', timeout: 10000 });
  const vaultText = await page.locator('#vaultOut').innerText();
  if (!vaultText.includes('HYBRID key generated and downloaded') ||
      !vaultText.includes('SHA3 fingerprint') ||
      !vaultText.includes('secret not displayed.')) {
    throw new Error(`key release did not report safe completion: ${vaultText}`);
  }
  if (!vaultText.includes('OS CSPRNG only; Fortuna not seeded')) {
    throw new Error(`key release did not prove the OS-CSPRNG-only fallback: ${vaultText}`);
  }
  await page.locator('#bOtp').click();
  await page.locator('#vaultOut').filter({ hasText: 'OS-CSPRNG OTP' }).waitFor({ timeout: 10000 });

  await page.locator('nav button[data-t="harvest"]').click();
  await page.locator('#start').click();
  await page.locator('#mic').click();
  await page.locator('#status').filter({ hasText: 'Microphone active' }).waitFor({ timeout: 15000 });
  await page.waitForFunction(async () => {
    const s = await (await fetch('/stochastica/runtime-status', { cache: 'no-store' })).json();
    return (s.reservoir?.browser_feature_counts?.microphone || 0) > 0;
  }, null, { timeout: 20000 });
  const hostText = await page.locator('#hostOut').innerText();
  if (!hostText.includes('Linux sysfs')) throw new Error('live host sysfs telemetry panel did not populate');
  const energyText = await page.locator('#energyOut').innerText();
  if (!energyText.includes('NOT_CONNECTED')) throw new Error('external harvester must remain explicitly NOT_CONNECTED without hardware');

  await page.locator('nav button[data-t="temporal"]').click();
  await page.locator('#feature-status').filter({ hasText: 'Entropy credit: 0 bits' }).waitFor({ timeout: 10000 });
  await page.locator('#server-state').filter({ hasText: 'LIVE' }).waitFor({ timeout: 10000 });
  await page.locator('nav button[data-t="harvest"]').click();
  await page.locator('#stop').click();

  if (errors.length) throw new Error(`browser page errors: ${errors.join(' | ')}`);
  console.log('Integrated original UI browser acceptance passed: 12-tab navigation, zero-credit safety interlock, SHA3/AES self-tests, OS-CSPRNG key and OTP, fake microphone capture, browser-to-server reservoir feed, Linux sysfs status, explicit NOT_CONNECTED hardware ledger, and Temporal RLS stream.');
} finally {
  await context.close();
  await browser.close();
}
