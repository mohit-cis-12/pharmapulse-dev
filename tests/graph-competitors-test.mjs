// Graph CI-director enhancement: the center panel now lists NAMED competitors
// (competes_with edges) as clickable chips, not just an edge count. Centers on
// an asset known to have competitors (lanifibranor) and asserts the list renders.
import { chromium } from '@playwright/test';
import fs from 'fs';

const OUT = 'tests/shots-staging';
fs.mkdirSync(OUT, { recursive: true });
const log = [];
const note = (m) => { log.push(m); console.log(m); };
const BASE = process.env.BASE || 'http://localhost:8001';
const EMAIL = process.env.EMAIL || 'staging-admin@ciscientists.com';
const PASS = process.env.PASS || 'Staging#Admin1';

const browser = await chromium.launch({ headless: process.env.HEADED ? false : true });
const page = await browser.newPage({ viewport: { width: 1440, height: 950 } });
page.on('pageerror', (e) => note('PAGEERROR: ' + e.message));
const shot = async (n) => { await page.screenshot({ path: `${OUT}/${n}.png`, fullPage: true }); note('shot ' + n); };

let stats = null, competitorsSeen = false, chipCount = 0, fail = false;

try {
  await page.goto(BASE, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await page.locator('input[type=email]').fill(EMAIL, { timeout: 20000 });
  await page.locator('input[type=password]').fill(PASS);
  await Promise.all([
    page.waitForResponse((r) => r.url().includes('/auth/login'), { timeout: 30000 }).catch(() => null),
    page.getByRole('button', { name: /^Sign in$/ }).click(),
  ]);
  await page.waitForTimeout(1500);
  const token = await page.evaluate(() => localStorage.getItem('pharma_ci_token'));
  const auth = { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' };
  const api = page.context().request;

  stats = await (await api.get(`${BASE}/graph/stats`, { headers: auth })).json();
  const compEdges = (stats.edges_by_type || {}).competes_with || 0;
  note(`graph nodes=${stats.node_count} edges=${stats.edge_count} competes_with=${compEdges}`);

  await page.getByRole('button', { name: /^Intelligence$/ }).click({ timeout: 10000 });
  await page.waitForTimeout(600);
  await page.getByRole('button', { name: /^Graph$/ }).click({ timeout: 10000 });
  await page.waitForSelector('[data-testid=graph-explorer]', { timeout: 15000 });
  await page.waitForTimeout(1000);

  // Center on an asset with known competitors via the search box.
  await page.locator('[data-testid=graph-search]').fill('lanifibranor');
  await page.waitForResponse((x) => x.url().includes('/graph/search'), { timeout: 15000 }).catch(() => null);
  await page.waitForTimeout(500);
  // Pick the ASSET search row (each row shows the label + a type label like
  // "Asset"); the trial row's title also contains "Lanifibranor", so filter on
  // the type to avoid centering on the trial (which has no competes_with edges).
  await page.getByRole('button').filter({ hasText: /Lanifibranor/i }).filter({ hasText: /asset/i }).first().click({ timeout: 10000 });
  await page.waitForResponse((x) => x.url().includes('/graph/entity'), { timeout: 20000 }).catch(() => null);
  await page.waitForTimeout(1500);

  competitorsSeen = await page.locator('[data-testid=graph-competitors]').isVisible().catch(() => false);
  chipCount = await page.locator('[data-testid=graph-competitors] button').count().catch(() => 0);
  note(`UI competitorsPanel=${competitorsSeen} chips=${chipCount}`);
  await shot('graph-competitors-01');

  const apiOk = stats.node_count > 0 && compEdges > 0;
  const uiOk = competitorsSeen && chipCount >= 1;
  fail = !(apiOk && uiOk);
  note(`RESULT: api=${apiOk} ui=${uiOk}(panel=${competitorsSeen},chips=${chipCount}) => ${fail ? 'FAIL' : 'PASS'}`);
} catch (e) {
  fail = true;
  note('FATAL: ' + e.message);
  await shot('graph-competitors-99-fatal');
} finally {
  fs.writeFileSync(`${OUT}/graph-competitors-log.txt`, log.join('\n'));
  await browser.close();
  process.exit(fail ? 1 : 0);
}
