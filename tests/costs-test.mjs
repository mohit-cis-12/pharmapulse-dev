// UI test: Pipeline -> LLM Costs -> totals + by-model table render; window switch refetches.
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

let costsStatus = null, totals = false, modelRows = 0, switched = null;

try {
  await page.goto(BASE, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await page.locator('input[type=email]').fill(EMAIL, { timeout: 20000 });
  await page.locator('input[type=password]').fill(PASS);
  await Promise.all([
    page.waitForResponse((r) => r.url().includes('/auth/login'), { timeout: 30000 }).catch(() => null),
    page.getByRole('button', { name: /^Sign in$/ }).click(),
  ]);
  await page.waitForTimeout(2000);

  // Pipeline console -> LLM Costs
  await page.locator('header button.rounded-full').first().click({ timeout: 8000 });
  await page.getByText('Pipeline Console', { exact: true }).click({ timeout: 8000 });
  await page.waitForTimeout(1000);

  const [resp] = await Promise.all([
    page.waitForResponse((r) => r.url().includes('/analytics/costs') && r.request().method() === 'GET', { timeout: 20000 }).catch(() => null),
    page.getByRole('button', { name: /^LLM Costs$/ }).click({ timeout: 10000 }),
  ]);
  costsStatus = resp ? resp.status() : null;
  note('costs GET status: ' + costsStatus);
  await page.waitForTimeout(1500);

  totals = await page.getByText(/Est\. spend/i).isVisible().catch(() => false);
  modelRows = await page.locator('table tbody tr').count().catch(() => 0);
  note(`totals card: ${totals} | by-model rows: ${modelRows}`);
  await shot('costs-01-dashboard');

  // switch window to 7d -> refetch
  const [r2] = await Promise.all([
    page.waitForResponse((r) => r.url().includes('/analytics/costs?days=7'), { timeout: 15000 }).catch(() => null),
    page.getByRole('button', { name: /^7d$/ }).click({ timeout: 8000 }),
  ]);
  switched = r2 ? r2.status() : null;
  note('window switch (7d) status: ' + switched);
  await page.waitForTimeout(800);

  note(`RESULT: costs=${costsStatus} totals=${totals} modelRows=${modelRows} switch=${switched}`);
} catch (e) {
  note('FATAL: ' + e.message);
  await shot('costs-99-fatal');
} finally {
  fs.writeFileSync(`${OUT}/costs-log.txt`, log.join('\n'));
  await browser.close();
}
