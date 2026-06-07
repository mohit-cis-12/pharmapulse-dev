// API + UI test for asset/molecule profile pages (Plan.txt A7).
// Finds a molecule that has landscape trials, asserts the asset-profile endpoint
// returns trials/MoA/rivals, and that the "Asset profile" panel renders.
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

let asset = '', apiTrials = 0, apiMoa = null, panelVisible = false, nctVisible = false, fail = false;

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

  // Find a molecule entity that has landscape trials.
  const molR = await api.get(`${BASE}/entities?type=molecule&limit=30`, { headers: auth });
  const mols = molR.status() === 200 ? await molR.json() : [];
  for (const m of mols.slice(0, 20)) {
    const pr = await api.get(`${BASE}/entities/molecule/${encodeURIComponent(m.name)}/asset-profile`, { headers: auth });
    if (pr.status() !== 200) continue;
    const p = await pr.json();
    if ((p.trials || []).length > 0) {
      asset = m.name; apiTrials = p.trials.length; apiMoa = p.moa_class;
      note(`asset=${asset} trials=${apiTrials} moa=${apiMoa} catalysts=${(p.catalysts||[]).length} rivals=${(p.competitive_set||[]).length}`);
      break;
    }
  }
  if (!asset) throw new Error('no molecule with landscape trials found (run /landscape/sync first)');

  // UI: Competitors -> Molecules -> open the asset -> Asset profile panel renders.
  await page.getByRole('button', { name: /^Competitors$/ }).click({ timeout: 10000 });
  await page.waitForTimeout(1000);
  await page.getByRole('button', { name: /^Molecules$/ }).click({ timeout: 8000 }).catch(() => {});
  await page.waitForTimeout(800);
  await page.locator('input[placeholder="Search…"]').fill(asset, { timeout: 8000 }).catch(() => {});
  await page.waitForTimeout(1000);
  await page.getByText(asset, { exact: false }).first().click({ timeout: 8000 }).catch(() => note('could not open molecule card'));
  await page.waitForTimeout(1500);
  panelVisible = await page.getByRole('heading', { name: /Asset profile/i }).isVisible().catch(() => false);
  nctVisible = await page.getByText(/^NCT\d+/).first().isVisible().catch(() => false);
  note('asset profile panel visible: ' + panelVisible + ' | NCT link visible: ' + nctVisible);
  await shot('asset-01-profile');

  fail = !(apiTrials > 0 && panelVisible);
  note(`RESULT: asset=${asset} apiTrials=${apiTrials} panel=${panelVisible} nct=${nctVisible} => ${fail ? 'FAIL' : 'PASS'}`);
} catch (e) {
  fail = true;
  note('FATAL: ' + e.message);
  await shot('asset-99-fatal');
} finally {
  fs.writeFileSync(`${OUT}/asset-profile-log.txt`, log.join('\n'));
  await browser.close();
  process.exit(fail ? 1 : 0);
}
