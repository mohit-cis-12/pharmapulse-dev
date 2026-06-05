// UI test: Intelligence -> Catalysts sub-view -> timeline renders, type filter
// works, and the .ics download fires.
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
const ctx = await browser.newContext({ viewport: { width: 1440, height: 950 }, acceptDownloads: true });
const page = await ctx.newPage();
page.on('pageerror', (e) => note('PAGEERROR: ' + e.message));
page.on('console', (m) => { if (m.type() === 'error') note('CONSOLE.ERR: ' + m.text().slice(0, 160)); });
const shot = async (n) => { await page.screenshot({ path: `${OUT}/${n}.png`, fullPage: true }); note('shot ' + n); };

let listStatus = null, rows = 0, filtered = 0, icsOk = false, subNav = false;

try {
  await page.goto(BASE, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await page.locator('input[type=email]').fill(EMAIL, { timeout: 20000 });
  await page.locator('input[type=password]').fill(PASS);
  await Promise.all([
    page.waitForResponse((r) => r.url().includes('/auth/login'), { timeout: 30000 }).catch(() => null),
    page.getByRole('button', { name: /^Sign in$/ }).click(),
  ]);
  await page.waitForTimeout(2000);

  // Intelligence tab
  await page.getByRole('button', { name: /^Intelligence$/ }).click({ timeout: 10000 });
  await page.waitForTimeout(1200);
  // sub-nav has Landscape + Catalysts
  subNav = await page.getByRole('button', { name: /Catalysts/i }).first().isVisible().catch(() => false);
  note('Catalysts sub-nav visible: ' + subNav);

  const [cResp] = await Promise.all([
    page.waitForResponse((r) => r.url().includes('/catalysts?') && r.request().method() === 'GET', { timeout: 20000 }).catch(() => null),
    page.getByRole('button', { name: /Catalysts/i }).first().click({ timeout: 8000 }),
  ]);
  listStatus = cResp ? cResp.status() : null;
  note('catalysts GET status: ' + listStatus);
  await page.waitForTimeout(1500);

  // count timeline rows (each catalyst row has the type badge area); use external-link or date columns
  rows = await page.locator('div.divide-y > div').count().catch(() => 0);
  note('catalyst rows rendered: ' + rows);
  await shot('cat-01-timeline');

  // type filter -> trial readouts
  await page.locator('select').first().selectOption('trial_readout').catch(() => {});
  await page.waitForResponse((r) => r.url().includes('catalyst_type=trial_readout'), { timeout: 15000 }).catch(() => null);
  await page.waitForTimeout(1200);
  filtered = await page.locator('div.divide-y > div').count().catch(() => 0);
  note('rows after trial_readout filter: ' + filtered);

  // .ics download
  try {
    const [dl] = await Promise.all([
      page.waitForEvent('download', { timeout: 15000 }),
      page.getByRole('button', { name: /Add to calendar/i }).click({ timeout: 8000 }),
    ]);
    const fn = dl.suggestedFilename();
    icsOk = /\.ics$/.test(fn);
    note('ics download filename: ' + fn + ' | ok: ' + icsOk);
  } catch (e) {
    note('ics download FAILED: ' + e.message);
  }
  await shot('cat-02-after-filter');

  note(`RESULT: subNav=${subNav} list=${listStatus} rows=${rows} filtered=${filtered} ics=${icsOk}`);
} catch (e) {
  note('FATAL: ' + e.message);
  await shot('cat-99-fatal');
} finally {
  fs.writeFileSync(`${OUT}/catalysts-log.txt`, log.join('\n'));
  await browser.close();
}
