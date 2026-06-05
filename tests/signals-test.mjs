// UI test: Intelligence -> Signals sub-view -> feed renders, type filter works,
// admin "Run detection" re-detects.
import { chromium } from '@playwright/test';
import fs from 'fs';

const OUT = 'tests/shots';
fs.mkdirSync(OUT, { recursive: true });
const log = [];
const note = (m) => { log.push(m); console.log(m); };
const BASE = process.env.BASE || 'http://localhost:8000';
const EMAIL = process.env.EMAIL || 'dikshant.b@ciscientists.com';
const PASS = process.env.PASS || 'PharmaPulse#Admin1';

const browser = await chromium.launch({ headless: process.env.HEADED ? false : true });
const page = await browser.newPage({ viewport: { width: 1440, height: 950 } });
page.on('pageerror', (e) => note('PAGEERROR: ' + e.message));
page.on('console', (m) => { if (m.type() === 'error') note('CONSOLE.ERR: ' + m.text().slice(0, 160)); });
const shot = async (n) => { await page.screenshot({ path: `${OUT}/${n}.png`, fullPage: true }); note('shot ' + n); };

let subNav = false, listStatus = null, rows = 0, filtered = 0, detectStatus = null;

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
  await page.waitForTimeout(1200);
  subNav = await page.getByRole('button', { name: /Signals/i }).first().isVisible().catch(() => false);
  note('Signals sub-nav visible: ' + subNav);

  const [resp] = await Promise.all([
    page.waitForResponse((r) => r.url().includes('/signals?') && r.request().method() === 'GET', { timeout: 20000 }).catch(() => null),
    page.getByRole('button', { name: /Signals/i }).first().click({ timeout: 8000 }),
  ]);
  listStatus = resp ? resp.status() : null;
  note('signals GET status: ' + listStatus);
  await page.waitForTimeout(1500);
  rows = await page.getByText(/score \d/i).count().catch(() => 0);
  note('signal cards rendered: ' + rows);
  await shot('sig-01-feed');

  // filter -> trial status changes
  await page.locator('select').first().selectOption('trial_status_change').catch(() => {});
  await page.waitForResponse((r) => r.url().includes('signal_type=trial_status_change'), { timeout: 15000 }).catch(() => null);
  await page.waitForTimeout(1200);
  filtered = await page.getByText(/score \d/i).count().catch(() => 0);
  note('cards after trial_status filter: ' + filtered);

  // admin run detection
  const [dResp] = await Promise.all([
    page.waitForResponse((r) => r.url().includes('/signals/detect') && r.request().method() === 'POST', { timeout: 60000 }).catch(() => null),
    page.getByRole('button', { name: /Run detection/i }).click({ timeout: 8000 }),
  ]);
  detectStatus = dResp ? dResp.status() : null;
  note('detect POST status: ' + detectStatus);
  await page.waitForTimeout(1500);
  await shot('sig-02-after-detect');

  note(`RESULT: subNav=${subNav} list=${listStatus} rows=${rows} filtered=${filtered} detect=${detectStatus}`);
} catch (e) {
  note('FATAL: ' + e.message);
  await shot('sig-99-fatal');
} finally {
  fs.writeFileSync(`${OUT}/signals-log.txt`, log.join('\n'));
  await browser.close();
}
