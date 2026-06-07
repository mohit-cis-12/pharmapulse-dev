// API + UI test for cross-asset comparison (Plan.txt F89).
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

let apiStatus = null, foundCount = 0, tableVisible = false, fail = false;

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

  const r = await api.get(`${BASE}/landscape/compare?assets=semaglutide,resmetirom&indication=MASH`, { headers: auth });
  apiStatus = r.status();
  const body = apiStatus === 200 ? await r.json() : { assets: [] };
  foundCount = (body.assets || []).filter((a) => a.found).length;
  note(`compare status=${apiStatus} found=${foundCount} moas=${(body.assets || []).map((a) => a.moa_class).join(' | ')}`);

  // UI: Intelligence -> Landscape -> Compare assets -> Use top 3.
  await page.getByRole('button', { name: /^Intelligence$/ }).click({ timeout: 10000 });
  await page.waitForTimeout(2000);
  await page.getByRole('heading', { name: /Compare assets/i }).scrollIntoViewIfNeeded().catch(() => {});
  const top3 = page.getByRole('button', { name: /Use top 3/i });
  if (await top3.isVisible().catch(() => false)) {
    await Promise.all([
      page.waitForResponse((x) => x.url().includes('/landscape/compare'), { timeout: 20000 }).catch(() => null),
      top3.click(),
    ]);
  } else {
    await page.getByPlaceholder(/resmetirom|e\.g\./i).first().fill('semaglutide, resmetirom').catch(() => {});
    await page.getByRole('button', { name: /^Compare$/ }).click({ timeout: 8000 }).catch(() => {});
  }
  await page.waitForTimeout(1500);
  tableVisible = await page.getByText(/^Mechanism$/).first().isVisible().catch(() => false);
  note('comparison table visible: ' + tableVisible);
  await shot('compare-01');

  fail = !(apiStatus === 200 && foundCount >= 2 && tableVisible);
  note(`RESULT: api=${apiStatus} found=${foundCount} table=${tableVisible} => ${fail ? 'FAIL' : 'PASS'}`);
} catch (e) {
  fail = true;
  note('FATAL: ' + e.message);
  await shot('compare-99-fatal');
} finally {
  fs.writeFileSync(`${OUT}/compare-log.txt`, log.join('\n'));
  await browser.close();
  process.exit(fail ? 1 : 0);
}
