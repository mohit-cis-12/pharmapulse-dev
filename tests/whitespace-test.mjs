// API + UI test for whitespace / pipeline-gap vs My Assets (Plan.txt F86).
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

let apiStatus = null, rowCount = 0, myPresent = false, panel = false, fail = false;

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

  // Ensure My Assets includes an in-landscape asset so "you_compete" can match.
  await api.put(`${BASE}/me/assets`, { headers: auth, data: { assets: ['semaglutide', 'survodutide'] } });

  const r = await api.get(`${BASE}/landscape/whitespace?indication=MASH`, { headers: auth });
  apiStatus = r.status();
  const body = apiStatus === 200 ? await r.json() : { rows: [] };
  rowCount = (body.rows || []).length;
  myPresent = (body.rows || []).some((x) => x.my_present);
  note(`whitespace status=${apiStatus} rows=${rowCount} my_present_any=${myPresent} whitespace_count=${body.whitespace_count}`);

  // UI: Intelligence -> Landscape -> whitespace panel renders.
  await page.getByRole('button', { name: /^Intelligence$/ }).click({ timeout: 10000 });
  await page.waitForResponse((x) => x.url().includes('/landscape/whitespace'), { timeout: 20000 }).catch(() => null);
  await page.waitForTimeout(1500);
  panel = await page.getByRole('heading', { name: /Whitespace vs my assets/i }).isVisible().catch(() => false);
  note('whitespace panel visible: ' + panel);
  await page.getByRole('heading', { name: /Whitespace vs my assets/i }).scrollIntoViewIfNeeded().catch(() => {});
  await shot('whitespace-01');

  fail = !(apiStatus === 200 && rowCount > 0 && myPresent && panel);
  note(`RESULT: api=${apiStatus} rows=${rowCount} mine=${myPresent} panel=${panel} => ${fail ? 'FAIL' : 'PASS'}`);
} catch (e) {
  fail = true;
  note('FATAL: ' + e.message);
  await shot('whitespace-99-fatal');
} finally {
  fs.writeFileSync(`${OUT}/whitespace-log.txt`, log.join('\n'));
  await browser.close();
  process.exit(fail ? 1 : 0);
}
