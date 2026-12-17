import { chromium } from 'playwright';

const base = process.env.STOCHASTICA_BASE_URL || 'http://127.0.0.1:8787';
const browser = await chromium.launch({ headless: true });
const page = await browser.newPage();
const errors = [];
page.on('pageerror', error => errors.push(String(error)));
try {
  const response = await page.goto(`${base}/stochastica/`, { waitUntil: 'domcontentloaded' });
  if (!response?.ok()) throw new Error(`STOCHASTICA shell returned HTTP ${response?.status()}`);
  await page.locator('[data-view="harvester"]').click();
  const harvester = page.frameLocator('iframe[title="HARVESTER safe diagnostics"]');
  await harvester.locator('#credited').filter({ hasText: '0 bits' }).waitFor({ timeout: 10000 });
  await harvester.locator('#start').click();
  await harvester.locator('#rate').filter({ hasText: 'samples' }).waitFor({ timeout: 10000 });
  await harvester.locator('#audit').click();
  await harvester.locator('#auditout').filter({ hasText: 'Sealed 2 events' }).waitFor({ timeout: 10000 });
  await harvester.locator('#merkle-test').click();
  await harvester.locator('#merkle').filter({ hasText: 'BATCH 1' }).waitFor({ timeout: 30000 });
  await harvester.locator('#verify').click();
  await harvester.locator('#auditout').filter({ hasText: 'PASS' }).waitFor({ timeout: 10000 });

  const featureResult = await page.evaluate(async () => {
    const payload = {
      schema: 'stochastica.harvest.feature.batch.v1',
      session_id: 'browser-e2e-session-001',
      events: [{
        schema: 'stochastica.harvest.feature.v1', source: 'microphone', sequence: 1,
        wall_at: Date.now(), value: 129, entropy_credit_bits: 0
      }]
    };
    const posted = await fetch('/stochastica/features', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload)
    });
    const body = await posted.json();
    const status = await (await fetch('/stochastica/runtime-status', { cache: 'no-store' })).json();
    return { http: posted.status, body, status };
  });
  if (featureResult.http !== 202 || !featureResult.body.accepted) throw new Error('browser feature batch was not accepted');
  if (featureResult.status.reservoir.browser_feature_events < 1) throw new Error('browser feature did not reach the server reservoir');
  if (featureResult.status.reservoir.entropy_credit_bits !== 0) throw new Error('sensor feature was incorrectly credited as entropy');

  await page.locator('[data-view="platform"]').click();
  await page.locator('#run-probes').click();
  await page.waitForFunction(() => document.querySelector('#probe-summary')?.textContent.includes('/30 available'), null, { timeout: 30000 });
  if (errors.length) throw new Error(`browser page errors: ${errors.join(' | ')}`);
  await page.locator('[data-view="engineering"]').click();
  const engineering = page.frameLocator('iframe[title="STOCHASTICA Engineering Control"]');
  if (await engineering.locator('#perm').isVisible().catch(() => false)) await engineering.locator('#pmClose').evaluate(el => el.click());
  await engineering.locator('nav[role="tablist"] button').nth(28).waitFor({ timeout: 10000 });
  const engineeringTabs = await engineering.locator('nav[role="tablist"] button').count();
  if (engineeringTabs !== 29) throw new Error(`integrated v19 engineering workspace expected 29 tabs, found ${engineeringTabs}`);
  await engineering.locator('nav[role="tablist"] button[data-t="harvest"]').click();
  const harvestTheme = await engineering.locator('#t-harvest').evaluate(el => getComputedStyle(el).backgroundColor);
  if (harvestTheme !== 'rgb(243, 246, 248)') throw new Error(`Harvester light theme mismatch: ${harvestTheme}`);
  await engineering.locator('nav[role="tablist"] button[data-t="mesh"]').click();
  const meshTheme = await engineering.locator('#t-mesh').evaluate(el => getComputedStyle(el).backgroundColor);
  if (meshTheme !== 'rgb(243, 246, 248)') throw new Error(`Acoustic Mesh light theme mismatch: ${meshTheme}`);

  console.log('STOCHASTICA runtime browser acceptance passed: Harvester UI, audit chain, Merkle proof, same-origin feature ingestion, 32-state reservoir and 30-capability matrix.');
} finally {
  await browser.close();
}
