// UI + API test for "My Assets" (Plan.txt A5): set the user's own programs in the
// So What? view, confirm they persist, and that synthesis runs with them.
import { chromium } from '@playwright/test';
import fs from 'fs';

const OUT = 'tests/shots';
fs.mkdirSync(OUT, { recursive: true });
const log = [];
const note = (m) => { log.push(m); console.log(m); };
const BASE = process.env.BASE || 'http://localhost:8001';
const EMAIL = process.env.EMAIL || 'staging-admin@ciscientists.com';
const PASS = process.env.PASS || 'Staging#Admin1';
const ASSETS = ['survodutide', 'tirzepatide'];

const browser = await chromium.launch({ headless: process.env.HEADED ? false : true });
const page = await browser.newPage({ viewport: { width: 1440, height: 950 } });
page.on('pageerror', (e) => note('PAGEERROR: ' + e.message));
page.on('console', (m) => { if (m.type() === 'error') note('CONSOLE.ERR: ' + m.text().slice(0, 160)); });
const shot = async (n) => { await page.screenshot({ path: `${OUT}/${n}.png`, fullPage: true }); note('shot ' + n); };

let putStatus = null, persisted = false, synStatus = null, fail = false;

try {
  await page.goto(BASE, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await page.locator('input[type=email]').fill(EMAIL, { timeout: 20000 });
  await page.locator('input[type=password]').fill(PASS);
  await Promise.all([
    page.waitForResponse((r) => r.url().includes('/auth/login'), { timeout: 30000 }).catch(() => null),
    page.getByRole('button', { name: /^Sign in$/ }).click(),
  ]);
  await page.waitForTimeout(2000);

  await page.getByRole('button', { name: /^Intelligence$/ }).click({ timeout: 10000 });
  await page.waitForTimeout(800);
  await page.getByRole('button', { name: /So What\?/i }).first().click({ timeout: 8000 });
  await page.waitForTimeout(800);

  // Set My Assets and Save.
  const input = page.getByPlaceholder(/comma-separated/i);
  await input.fill(ASSETS.join(', '), { timeout: 8000 });
  const [putResp] = await Promise.all([
    page.waitForResponse((r) => r.url().includes('/me/assets') && r.request().method() === 'PUT', { timeout: 15000 }).catch(() => null),
    page.getByRole('button', { name: /^Save$/ }).click({ timeout: 8000 }),
  ]);
  putStatus = putResp ? putResp.status() : null;
  note('PUT /me/assets status: ' + putStatus);
  await page.waitForTimeout(800);
  await shot('assets-01-saved');

  // Persistence check at the API.
  const token = await page.evaluate(() => localStorage.getItem('pharma_ci_token'));
  const auth = { Authorization: `Bearer ${token}` };
  const r = await page.context().request.get(`${BASE}/me/assets`, { headers: auth });
  const body = r.status() === 200 ? await r.json() : { assets: [] };
  const got = (body.assets || []).map((s) => String(s).toLowerCase());
  persisted = ASSETS.every((a) => got.includes(a));
  note(`GET /me/assets => [${got.join(',')}] persisted=${persisted}`);

  // Generate a brief (MASH default) — should run with the saved assets.
  const [synResp] = await Promise.all([
    page.waitForResponse((r2) => r2.url().includes('/synthesis') && r2.request().method() === 'POST', { timeout: 90000 }).catch(() => null),
    page.getByRole('button', { name: /Generate brief/i }).click({ timeout: 8000 }),
  ]);
  synStatus = synResp ? synResp.status() : null;
  note('POST /synthesis status: ' + synStatus);
  await page.waitForTimeout(1200);
  await shot('assets-02-brief');

  fail = !(putStatus === 200 && persisted && synStatus === 200);
  note(`RESULT: put=${putStatus} persisted=${persisted} syn=${synStatus} => ${fail ? 'FAIL' : 'PASS'}`);
} catch (e) {
  fail = true;
  note('FATAL: ' + e.message);
  await shot('assets-99-fatal');
} finally {
  fs.writeFileSync(`${OUT}/my-assets-log.txt`, log.join('\n'));
  await browser.close();
  process.exit(fail ? 1 : 0);
}
