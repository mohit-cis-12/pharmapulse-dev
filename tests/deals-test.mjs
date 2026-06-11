// API + UI test for the Deal & licensing tracker (Plan.txt A9).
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

let apiStatus = null, apiCount = 0, subNav = false, listStatus = null, cards = 0, fail = false;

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
  const r = await page.context().request.get(`${BASE}/deals?indication=ALL&days=540`, { headers: { Authorization: `Bearer ${token}` } });
  apiStatus = r.status();
  const body = apiStatus === 200 ? await r.json() : [];
  apiCount = body.length;
  note(`GET /deals status=${apiStatus} count=${apiCount}`);
  if (apiCount > 0) note('  e.g. ' + (body[0].headline || '').slice(0, 80));

  await page.getByRole('button', { name: /^Intelligence$/ }).click({ timeout: 10000 });
  await page.waitForTimeout(800);
  subNav = await page.getByRole('button', { name: /^Deals$/ }).first().isVisible().catch(() => false);
  // ALL indication to maximise hits.
  await page.getByRole('button', { name: /^ALL$/ }).click({ timeout: 8000 }).catch(() => {});
  const [resp] = await Promise.all([
    page.waitForResponse((x) => x.url().includes('/deals?') && x.request().method() === 'GET', { timeout: 20000 }).catch(() => null),
    page.getByRole('button', { name: /^Deals$/ }).first().click({ timeout: 8000 }),
  ]);
  listStatus = resp ? resp.status() : null;
  await page.waitForTimeout(1200);
  // Each deal card shows its kind badge (the raw deal_kind value); only the
  // unclassified fallback is literally "deal". Match any of the four kinds so
  // partnership/acquisition cards count (anchored to exclude the "Deals" nav).
  cards = await page.getByText(/^(deal|acquisition|licensing|partnership)$/i).count().catch(() => 0);
  note(`Deals sub-nav=${subNav} listStatus=${listStatus} cards=${cards}`);
  await shot('deals-01-list');

  // Pass: endpoint works and the sub-view renders. With staging data there is >=1 deal.
  fail = !(apiStatus === 200 && subNav && listStatus === 200 && apiCount >= 1 && cards >= 1);
  note(`RESULT: api=${apiStatus} n=${apiCount} subNav=${subNav} list=${listStatus} cards=${cards} => ${fail ? 'FAIL' : 'PASS'}`);
} catch (e) {
  fail = true;
  note('FATAL: ' + e.message);
  await shot('deals-99-fatal');
} finally {
  fs.writeFileSync(`${OUT}/deals-log.txt`, log.join('\n'));
  await browser.close();
  process.exit(fail ? 1 : 0);
}
