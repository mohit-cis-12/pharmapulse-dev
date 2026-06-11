// Pass-2 graph backend fix: broadened + de-noised competes_with (market-competition
// edges among the industry, Phase 2+ leaders per indication) and a "last built"
// freshness tag. Verifies resmetirom now has a clean, real competitor set and the
// freshness tag renders.
import { chromium } from '@playwright/test';
import fs from 'fs';

const OUT = 'tests/shots-staging';
fs.mkdirSync(OUT, { recursive: true });
const log = [];
const note = (m) => { log.push(m); console.log(m); };
const BASE = process.env.BASE || 'http://localhost:8001';
const EMAIL = process.env.EMAIL || 'staging-admin@ciscientists.com';
const PASS = process.env.PASS || 'Staging#Admin1';
const JUNK = [' per ', '/day', ' day', 'patients', 'placebo', 'receiving', 'extraction', ' + '];

const browser = await chromium.launch({ headless: process.env.HEADED ? false : true });
const page = await browser.newPage({ viewport: { width: 1440, height: 950 } });
page.on('pageerror', (e) => note('PAGEERROR: ' + e.message));
const shot = async (n) => { await page.screenshot({ path: `${OUT}/${n}.png`, fullPage: true }); note('shot ' + n); };

let compEdges = 0, lastBuilt = null, resmComp = 0, clean = true, freshSeen = false, panelSeen = false, fail = false;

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

  const stats = await (await api.get(`${BASE}/graph/stats`, { headers: auth })).json();
  compEdges = (stats.edges_by_type || {}).competes_with || 0;
  lastBuilt = stats.last_built;
  note(`competes_with=${compEdges} last_built=${lastBuilt}`);

  // resmetirom's competitor set, resolved to names
  const search = await (await api.get(`${BASE}/graph/search?q=resmetirom&limit=50`, { headers: auth })).json();
  const node = (search.results || []).find((r) => r.node_type === 'asset' && r.key === 'resmetirom')
    || (search.results || []).find((r) => r.node_type === 'asset');
  if (!node) throw new Error('no resmetirom asset node in graph search results');
  const nb = await (await api.get(`${BASE}/graph/entity?key=${encodeURIComponent(node.key)}&type=asset&hops=1`, { headers: auth })).json();
  const cid = nb.center.id;
  const labels = [];
  for (const e of nb.edges) {
    if (e.rel_type !== 'competes_with') continue;
    const oid = e.src_id === cid ? e.dst_id : (e.dst_id === cid ? e.src_id : null);
    const on = oid && nb.nodes.find((n) => n.id === oid);
    if (on) labels.push(on.label);
  }
  resmComp = labels.length;
  clean = labels.every((l) => !JUNK.some((j) => l.toLowerCase().includes(j)) && l.length <= 48);
  note(`resmetirom competitors=${resmComp} clean=${clean} -> ${labels.sort().join(', ')}`);

  // UI: freshness tag + competitor panel on centering resmetirom
  await page.getByRole('button', { name: /^Intelligence$/ }).click({ timeout: 10000 });
  await page.waitForTimeout(600);
  await page.getByRole('button', { name: /^Graph$/ }).click({ timeout: 10000 });
  await page.waitForSelector('[data-testid=graph-explorer]', { timeout: 15000 });
  await page.waitForTimeout(800);
  freshSeen = await page.locator('[data-testid=graph-freshness]').isVisible().catch(() => false);
  await page.locator('[data-testid=graph-search]').fill('resmetirom');
  await page.waitForResponse((x) => x.url().includes('/graph/search'), { timeout: 15000 }).catch(() => null);
  await page.waitForTimeout(500);
  await page.locator('button', { hasText: /Resmetirom/i }).first().click({ timeout: 10000 });
  await page.waitForResponse((x) => x.url().includes('/graph/entity'), { timeout: 20000 }).catch(() => null);
  await page.waitForTimeout(1200);
  panelSeen = await page.locator('[data-testid=graph-competitors]').isVisible().catch(() => false);
  note(`UI freshness=${freshSeen} competitorsPanel=${panelSeen}`);
  await shot('graph-quality-01');

  const apiOk = compEdges > 0 && lastBuilt && resmComp >= 5 && clean;
  const uiOk = freshSeen && panelSeen;
  fail = !(apiOk && uiOk);
  note(`RESULT: api=${apiOk}(comp=${resmComp},clean=${clean}) ui=${uiOk} => ${fail ? 'FAIL' : 'PASS'}`);
} catch (e) {
  fail = true;
  note('FATAL: ' + e.message);
  await shot('graph-quality-99-fatal');
} finally {
  fs.writeFileSync(`${OUT}/graph-quality-log.txt`, log.join('\n'));
  await browser.close();
  process.exit(fail ? 1 : 0);
}
