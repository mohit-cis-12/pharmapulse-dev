// Landscape CI-director enhancements: trial-status visibility (Halted/Recruiting/
// Active/…) + data-freshness ("as of …"). Verifies the API now carries
// status_summary/has_terminated/last_synced, and the UI renders a Status column,
// a status chip, and the freshness tag.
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

let data = null, statusHdr = false, freshVisible = false, chipText = '', fail = false;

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

  // ── API contract ──
  data = await (await api.get(`${BASE}/landscape/assets?indication=MASH&focus=competitive`, { headers: auth })).json();
  const assets = data.assets || [];
  const withStatus = assets.filter((a) => typeof a.status_summary === 'string' && a.status_summary.length > 0).length;
  const withTermFlag = assets.filter((a) => typeof a.has_terminated === 'boolean').length;
  const halted = assets.filter((a) => a.has_terminated).map((a) => a.asset);
  note(`assets=${assets.length} withStatus=${withStatus} withTermFlag=${withTermFlag} last_synced=${data.last_synced} halted=[${halted.slice(0, 5).join(', ')}]`);

  // ── UI ──
  await page.getByRole('button', { name: /^Intelligence$/ }).click({ timeout: 10000 });
  await page.waitForTimeout(600);
  await page.getByRole('button', { name: /^Landscape$/ }).click({ timeout: 10000 }).catch(() => null);
  await page.waitForResponse((x) => x.url().includes('/landscape/assets'), { timeout: 20000 }).catch(() => null);
  await page.waitForTimeout(1500);

  statusHdr = await page.getByRole('columnheader', { name: /^Status$/ }).first().isVisible().catch(() => false);
  freshVisible = await page.locator('[data-testid=landscape-freshness]').first().isVisible().catch(() => false);
  // grab any rendered status chip text from the table body
  const chips = await page.locator('table tbody tr td span').filter({ hasText: /Recruiting|Active|Completed|Halted|Planned/ }).first();
  chipText = await chips.textContent().catch(() => '') || '';
  note(`UI statusHeader=${statusHdr} freshnessTag=${freshVisible} sampleChip="${chipText.trim()}"`);
  await shot('landscape-01');

  const apiOk = assets.length > 0 && withStatus === assets.length && withTermFlag === assets.length && 'last_synced' in data;
  const uiOk = statusHdr && freshVisible && /Recruiting|Active|Completed|Halted|Planned/.test(chipText);
  fail = !(apiOk && uiOk);
  note(`RESULT: api=${apiOk} ui=${uiOk} => ${fail ? 'FAIL' : 'PASS'}`);
} catch (e) {
  fail = true;
  note('FATAL: ' + e.message);
  await shot('landscape-99-fatal');
} finally {
  fs.writeFileSync(`${OUT}/landscape-log.txt`, log.join('\n'));
  await browser.close();
  process.exit(fail ? 1 : 0);
}
