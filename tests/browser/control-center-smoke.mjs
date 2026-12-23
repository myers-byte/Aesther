import { chromium } from 'playwright';

const baseURL = process.env.AETHER_BASE_URL || 'http://127.0.0.1:8787';
const operatorToken = process.env.AETHER_OPERATOR_TOKEN;
if (!operatorToken) throw new Error('AETHER_OPERATOR_TOKEN is required for the authenticated dashboard acceptance test');

let browser;
const failures = [];
try {
  browser = await chromium.launch({ headless: true });
  const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
  page.on('pageerror', error => failures.push(`${error.message} [${error.stack?.split('\n').slice(1, 3).join(' <- ') || 'stack unavailable'}]`));

  // Health may be public (standalone profile) or bearer-protected (container profile).
  // The API contract test separately verifies that protected deployments reject anonymous access.
  const healthResponse = page.waitForResponse(response =>
    response.url().endsWith('/api/health') && [200, 401].includes(response.status())
  );
  await page.goto(baseURL, { waitUntil: 'domcontentloaded' });
  await page.getByRole('heading', { name: 'AetherOS Command' }).waitFor();
  const cpuTopology = page.locator('#cpu-topology');
  await cpuTopology.waitFor();
  await cpuTopology.getByRole('heading', { name: 'Hardware-aware CPU topology & placement' }).waitFor();
  await page.locator('#cpu-placement-workload').waitFor();
  await page.locator('#cpu-placement-vcpus').waitFor();
  await page.locator('#cpu-placement-memory').waitFor();
  await page.locator('#cpu-placement-smt').waitFor();
  await cpuTopology.getByRole('button', { name: 'Simulate placement' }).waitFor();
  const observedHealth = await healthResponse;
  if (![200, 401].includes(observedHealth.status())) throw new Error('health endpoint returned an unexpected status');

  // Every navigation item must resolve to a real section.
  const navLinks = page.locator('nav.nav a[href^="#"]');
  const navCount = await navLinks.count();
  if (navCount < 12) throw new Error(`expected at least 12 dashboard navigation links, found ${navCount}`);
  for (let index = 0; index < navCount; index += 1) {
    const href = await navLinks.nth(index).getAttribute('href');
    if (!href || !(await page.locator(href).count())) throw new Error(`navigation target is missing: ${href}`);
    await navLinks.nth(index).click();
    if (new URL(page.url()).hash !== href) throw new Error(`navigation did not reach ${href}`);
  }

  await page.getByRole('button', { name: 'Submit job' }).click();
  await page.locator('#notice').filter({ hasText: 'Job action blocked' }).waitFor();
  await page.getByRole('button', { name: 'Save checkpoint' }).click();
  await page.locator('#notice').filter({ hasText: 'Timeline action blocked' }).waitFor();

  // Operator actions must be blocked client-side when no token is present.
  let actionPosts = 0;
  page.on('request', request => {
    if (request.method() === 'POST' && request.url().endsWith('/api/actions')) actionPosts += 1;
  });
  await page.getByRole('button', { name: 'Queue OS build' }).click();
  await page.locator('#notice').filter({ hasText: 'Operator action blocked' }).waitFor();
  if (actionPosts !== 0) throw new Error('an operator action POST was sent without an operator token');

  // Authenticate only the read-only dashboard refresh; no host-changing actions are invoked.
  await page.locator('#operator-token').fill(operatorToken);
  await page.getByRole('button', { name: 'Refresh all' }).click();
  await page.locator('#health').filter({ hasText: 'ONLINE' }).waitFor({ timeout: 20000 });
  await page.locator('#cpu').filter({ hasText: /[0-9]+/ }).waitFor();
  await page.locator('#resource-data').filter({ hasText: /cpu|memory|cgroup/i }).waitFor();
  await page.locator('#timeline-status').filter({ hasText: /checkpoints · [0-9]+ branches/ }).waitFor({ timeout: 20000 });

  const topologyResponse = await page.request.get(`${baseURL}/api/topology`, { headers: { Authorization: `Bearer ${operatorToken}` } });
  if (!topologyResponse.ok()) throw new Error(`CPU topology API returned ${topologyResponse.status()}`);
  const topology = await topologyResponse.json();
  if (!Array.isArray(topology.online_cpu_ids) || topology.scheduling_guidance?.applied !== false) throw new Error('CPU topology evidence is incomplete or unexpectedly active');

  const isaResponse = await page.request.get(`${baseURL}/api/cpu/features`, { headers: { Authorization: `Bearer ${operatorToken}` } });
  if (!isaResponse.ok()) throw new Error(`CPU ISA API returned ${isaResponse.status()}`);
  const isa = await isaResponse.json();
  if (isa.execution_dispatch_applied !== false || !Array.isArray(isa.common_features)) throw new Error('CPU ISA discovery is not observational');

  const placementResponse = await page.request.post(`${baseURL}/api/placement/plan`, { headers: { Authorization: `Bearer ${operatorToken}` }, data: { workload: 'latency', vcpu_count: 1, memory_mib: 512, use_smt: false } });
  if (!placementResponse.ok()) throw new Error(`CPU placement API returned ${placementResponse.status()}`);
  const placement = await placementResponse.json();
  if (placement.applied !== false || placement.mode !== 'simulation_only') throw new Error('CPU placement planner attempted or claimed host actuation');
  await page.locator('#coverage-rows tr').first().waitFor();
  const coverageRows = await page.locator('#coverage-rows tr').count();
  if (coverageRows < 5) throw new Error(`expected populated integration matrix, found ${coverageRows} rows`);

  // Confirm the mobile layout remains within the viewport and navigation remains usable.
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(baseURL, { waitUntil: 'domcontentloaded' });
  const dimensions = await page.evaluate(() => ({
    viewport: document.documentElement.clientWidth,
    content: document.documentElement.scrollWidth
  }));
  if (dimensions.content > dimensions.viewport + 2) {
    throw new Error(`mobile dashboard overflows horizontally: ${JSON.stringify(dimensions)}`);
  }
  await page.locator('nav.nav a[href="#overview"]').click();
  if (new URL(page.url()).hash !== '#overview') throw new Error('mobile navigation failed');

  if (failures.length) throw new Error(`browser runtime errors: ${failures.join('; ')}`);
  console.log(`Control Center browser acceptance passed: ${navCount} navigation targets, token gate, authenticated API data, ${coverageRows} coverage rows, mobile layout`);
} finally {
  if (browser) await browser.close();
}
