// API + UI test for P0 — Graph memory (the temporal knowledge graph behind the
// foresight engine). Verifies: rebuild populates kg_nodes/kg_edges from real
// landscape data; the neighborhood endpoint returns a grounded subgraph; and the
// Intelligence → Graph explorer renders real nodes (not an empty state).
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

let stats = null, hood = null, svgCircles = 0, statsVisible = false, fail = false;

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

  // 1. Rebuild the graph from current platform data and confirm it's populated.
  const rb = await api.post(`${BASE}/graph/rebuild`, { headers: auth });
  const rbBody = rb.status() === 200 ? await rb.json() : {};
  note(`rebuild status=${rb.status()} nodes=${rbBody.nodes} edges=${rbBody.edges}`);

  const sres = await api.get(`${BASE}/graph/stats`, { headers: auth });
  stats = sres.status() === 200 ? await sres.json() : { node_count: 0, edge_count: 0, edges_by_type: {} };
  note(`stats nodes=${stats.node_count} edges=${stats.edge_count} edge_types=${Object.keys(stats.edges_by_type).join(',')}`);

  // 2. A neighborhood query returns a grounded subgraph (center + nodes + edges).
  const hres = await api.get(`${BASE}/graph/entity?type=indication&key=MASH&hops=2`, { headers: auth });
  hood = hres.status() === 200 ? await hres.json() : { center: null, nodes: [], edges: [] };
  note(`MASH neighborhood center=${hood.center && hood.center.label} nodes=${hood.nodes.length} edges=${hood.edges.length}`);

  // 3. UI: Intelligence → Graph explorer renders real nodes.
  await page.getByRole('button', { name: /^Intelligence$/ }).click({ timeout: 10000 });
  await page.waitForTimeout(800);
  await page.getByRole('button', { name: /^Graph$/ }).click({ timeout: 10000 });
  await page.waitForResponse((x) => x.url().includes('/graph/entity'), { timeout: 20000 }).catch(() => null);
  await page.waitForTimeout(2000);

  statsVisible = await page.locator('[data-testid=graph-stats]').isVisible().catch(() => false);
  svgCircles = await page.locator('[data-testid=graph-svg] circle').count().catch(() => 0);
  note(`UI graph-stats visible=${statsVisible} svg circles=${svgCircles}`);
  await shot('graph-memory-01');

  // exercise search → recenter on an asset
  await page.locator('[data-testid=graph-search]').fill('resmetirom').catch(() => {});
  await page.waitForTimeout(800);
  const firstResult = page.locator('button:has-text("Resmetirom")').first();
  if (await firstResult.isVisible().catch(() => false)) {
    await firstResult.click().catch(() => {});
    await page.waitForTimeout(1500);
    await shot('graph-memory-02-resmetirom');
  }

  const edgeTypesOk = ['develops', 'studies', 'has_moa', 'sponsored_by'].every((t) => t in (stats.edges_by_type || {}));
  fail = !(rb.status() === 200 && stats.node_count > 0 && stats.edge_count > 0 && edgeTypesOk
    && hood.center && hood.nodes.length > 0 && hood.edges.length > 0
    && statsVisible && svgCircles > 0);
  note(`RESULT: nodes=${stats.node_count} edges=${stats.edge_count} edgeTypesOk=${edgeTypesOk} `
    + `hoodNodes=${hood.nodes.length} circles=${svgCircles} => ${fail ? 'FAIL' : 'PASS'}`);
} catch (e) {
  fail = true;
  note('FATAL: ' + e.message);
  await shot('graph-memory-99-fatal');
} finally {
  fs.writeFileSync(`${OUT}/graph-memory-log.txt`, log.join('\n'));
  await browser.close();
  process.exit(fail ? 1 : 0);
}
