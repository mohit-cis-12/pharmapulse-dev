// UI test for A13 — the Intelligence indication filter is driven by the TA
// registry: a TA added via the API appears as a filter button.
import { chromium } from '@playwright/test';
import fs from 'fs';

const OUT = 'tests/shots';
fs.mkdirSync(OUT, { recursive: true });
const log = [];
const note = (m) => { log.push(m); console.log(m); };
const BASE = process.env.BASE || 'http://localhost:8001';
const EMAIL = process.env.EMAIL || 'staging-admin@ciscientists.com';
const PASS = process.env.PASS || 'Staging#Admin1';
const KEY = 'ZTESTIND';

const browser = await chromium.launch({ headless: process.env.HEADED ? false : true });
const page = await browser.newPage({ viewport: { width: 1440, height: 950 } });
page.on('pageerror', (e) => note('PAGEERROR: ' + e.message));
const shot = async (n) => { await page.screenshot({ path: `${OUT}/${n}.png`, fullPage: true }); note('shot ' + n); };

let mashBtn = false, newBtn = false, fail = false;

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

  // Add a TA via the API.
  await api.post(`${BASE}/therapy-areas`, { headers: auth, data: { key: KEY, label: 'Z test indication' } });

  // Intelligence filter should now include it (registry-driven).
  await page.getByRole('button', { name: /^Intelligence$/ }).click({ timeout: 10000 });
  await page.waitForResponse((r) => r.url().includes('/therapy-areas'), { timeout: 15000 }).catch(() => null);
  await page.waitForTimeout(1200);
  mashBtn = await page.getByRole('button', { name: /^MASH$/ }).first().isVisible().catch(() => false);
  newBtn = await page.getByRole('button', { name: new RegExp('^' + KEY + '$') }).first().isVisible().catch(() => false);
  note(`MASH filter btn=${mashBtn} new TA btn(${KEY})=${newBtn}`);
  await shot('ta-filter-01');

  // Cleanup.
  await api.delete(`${BASE}/therapy-areas/${KEY}`, { headers: auth }).catch(() => {});

  fail = !(mashBtn && newBtn);
  note(`RESULT: mash=${mashBtn} new=${newBtn} => ${fail ? 'FAIL' : 'PASS'}`);
} catch (e) {
  fail = true;
  note('FATAL: ' + e.message);
  await shot('ta-filter-99-fatal');
} finally {
  fs.writeFileSync(`${OUT}/ta-filter-log.txt`, log.join('\n'));
  await browser.close();
  process.exit(fail ? 1 : 0);
}
