// Pass-3 Landscape enhancement: sortable columns + a "Halted only" filter, so a
// director can rank by trials/news/phase and isolate stalled competitors. FE-only.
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

let haltedCount = 0, sortOk = false, haltedRows = 0, allHalted = false, fail = false;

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

  const data = await (await api.get(`${BASE}/landscape/assets?indication=MASH&focus=competitive`, { headers: auth })).json();
  haltedCount = (data.assets || []).filter((a) => a.has_terminated).length;
  note(`assets=${data.assets.length} haltedCount=${haltedCount}`);

  await page.getByRole('button', { name: /^Intelligence$/ }).click({ timeout: 10000 });
  await page.waitForTimeout(600);
  await page.getByRole('button', { name: /^Landscape$/ }).click({ timeout: 10000 }).catch(() => null);
  await page.waitForResponse((x) => x.url().includes('/landscape/assets'), { timeout: 20000 }).catch(() => null);
  await page.waitForTimeout(1200);

  const tbl = page.locator('[data-testid=landscape-asset-table]');
  // Sort by Trials (desc) → first row's trial count >= second row's.
  await tbl.getByRole('columnheader', { name: /Trials/ }).click();
  await page.waitForTimeout(400);
  const trial = async (rowIdx) => {
    const t = await tbl.locator(`tbody tr:nth-child(${rowIdx}) td:nth-child(6)`).first().textContent().catch(() => '0');
    return parseInt((t || '0').trim(), 10) || 0;
  };
  const r1 = await trial(1), r2 = await trial(2);
  sortOk = r1 >= r2;
  note(`sort by Trials desc: row1=${r1} row2=${r2} ok=${sortOk}`);

  // Halted-only filter.
  if (haltedCount > 0) {
    await page.locator('[data-testid=landscape-halted-toggle]').click();
    await page.waitForTimeout(400);
    haltedRows = await tbl.locator('tbody tr').count();
    const statuses = await tbl.locator('tbody tr td:nth-child(4)').allTextContents();
    allHalted = statuses.length > 0 && statuses.every((s) => /Halted/.test(s));
    note(`halted filter: rows=${haltedRows} (expect ${haltedCount}) allHalted=${allHalted}`);
  }
  await shot('landscape-sort-01');

  const okSort = sortOk;
  const okHalted = haltedCount === 0 ? true : (haltedRows === haltedCount && allHalted);
  fail = !(okSort && okHalted);
  note(`RESULT: sort=${okSort} halted=${okHalted} => ${fail ? 'FAIL' : 'PASS'}`);
} catch (e) {
  fail = true;
  note('FATAL: ' + e.message);
  await shot('landscape-sort-99-fatal');
} finally {
  fs.writeFileSync(`${OUT}/landscape-sort-log.txt`, log.join('\n'));
  await browser.close();
  process.exit(fail ? 1 : 0);
}
