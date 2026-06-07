// API + UI test for trial-status history / snapshot diffing (Plan.txt A10).
// Assumes the landscape has been synced (so status-history snapshots exist).
import { chromium } from '@playwright/test';
import fs from 'fs';

const OUT = 'tests/shots';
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

let asset = '', nct = '', profileHist = 0, endpointHist = 0, historyCol = false, fail = false;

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
  const auth = { Authorization: `Bearer ${token}` };
  const api = page.context().request;

  // Find a molecule whose asset-profile trial carries status history.
  const molR = await api.get(`${BASE}/entities?type=molecule&limit=30`, { headers: auth });
  const mols = molR.status() === 200 ? await molR.json() : [];
  for (const m of mols.slice(0, 20)) {
    const pr = await api.get(`${BASE}/entities/molecule/${encodeURIComponent(m.name)}/asset-profile`, { headers: auth });
    if (pr.status() !== 200) continue;
    const p = await pr.json();
    const t = (p.trials || []).find((x) => (x.status_history || []).length > 0);
    if (t) { asset = m.name; nct = t.nct_id; profileHist = t.status_history.length; break; }
  }
  note(`asset=${asset} nct=${nct} profile_history=${profileHist}`);
  if (!nct) throw new Error('no trial with status history (run /landscape/sync first)');

  // The dedicated trial-history endpoint must return the same timeline.
  const h = await api.get(`${BASE}/landscape/trial-history/${nct}`, { headers: auth });
  const hb = h.status() === 200 ? await h.json() : {};
  endpointHist = (hb.history || []).length;
  note(`trial-history endpoint rows=${endpointHist} latest=${hb.history?.[endpointHist - 1]?.status}`);

  // UI: open the molecule's asset profile, confirm the History column renders.
  await page.getByRole('button', { name: /^Competitors$/ }).click({ timeout: 10000 });
  await page.waitForTimeout(800);
  await page.getByRole('button', { name: /^Molecules$/ }).click({ timeout: 8000 }).catch(() => {});
  await page.waitForTimeout(700);
  await page.locator('input[placeholder="Search…"]').fill(asset, { timeout: 8000 }).catch(() => {});
  await page.waitForTimeout(900);
  await page.getByText(asset, { exact: false }).first().click({ timeout: 8000 }).catch(() => {});
  await page.waitForTimeout(1500);
  historyCol = await page.getByRole('columnheader', { name: /^History$/ }).isVisible().catch(() => false);
  if (!historyCol) historyCol = await page.getByText(/^History$/).first().isVisible().catch(() => false);
  note('History column visible: ' + historyCol);
  await shot('trial-history-01');

  fail = !(profileHist >= 1 && endpointHist >= 1 && historyCol);
  note(`RESULT: profileHist=${profileHist} endpointHist=${endpointHist} col=${historyCol} => ${fail ? 'FAIL' : 'PASS'}`);
} catch (e) {
  fail = true;
  note('FATAL: ' + e.message);
  await shot('trial-history-99-fatal');
} finally {
  fs.writeFileSync(`${OUT}/trial-history-log.txt`, log.join('\n'));
  await browser.close();
  process.exit(fail ? 1 : 0);
}
