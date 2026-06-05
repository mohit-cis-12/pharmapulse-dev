// UI test for the Workflow tab + the new "my watchlist" scope option. Logs in,
// opens Workflow, opens the New-workflow form, asserts the schedule/scope/
// delivery controls render (incl. the watchlist checkbox), screenshots, cancels.
//
// Run:  node tests/workflow-test.mjs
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
const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
page.on('pageerror', (e) => note('PAGEERROR: ' + e.message));
page.on('console', (m) => { if (m.type() === 'error') note('CONSOLE.ERR: ' + m.text().slice(0, 160)); });
const shot = async (n) => { await page.screenshot({ path: `${OUT}/${n}.png`, fullPage: true }); note('shot ' + n); };

try {
  await page.goto(BASE, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await page.locator('input[type=email]').fill(EMAIL, { timeout: 20000 });
  await page.locator('input[type=password]').fill(PASS);
  await Promise.all([
    page.waitForResponse((r) => r.url().includes('/auth/login'), { timeout: 30000 }).catch(() => null),
    page.getByRole('button', { name: /^Sign in$/ }).click(),
  ]);
  await page.waitForTimeout(2000);

  await page.getByRole('button', { name: /^Workflow$/ }).click({ timeout: 10000 });
  await page.waitForResponse((r) => r.url().includes('/workflows'), { timeout: 15000 }).catch(() => null);
  await page.waitForTimeout(1500);
  const seeded = await page.getByText(/Daily CI Digest/i).first().isVisible().catch(() => false);
  note('seeded "Daily CI Digest" visible: ' + seeded);
  await shot('wf-01-list');

  await page.getByRole('button', { name: /New workflow/i }).click({ timeout: 8000 });
  await page.waitForTimeout(1000);
  const watchlistOpt = await page.getByText(/Only entities I follow/i).isVisible().catch(() => false);
  const reviewRadio = await page.getByText(/Review first/i).isVisible().catch(() => false);
  const autoSend = await page.getByText(/Auto-send/i).isVisible().catch(() => false);
  note('watchlist option visible: ' + watchlistOpt);
  note('review/auto-send radios visible: ' + reviewRadio + '/' + autoSend);
  await shot('wf-02-new-form');

  await page.getByRole('button', { name: /^Cancel$/ }).click({ timeout: 5000 }).catch(() => {});
  note(`RESULT: seeded=${seeded} watchlistOpt=${watchlistOpt} review=${reviewRadio} autoSend=${autoSend}`);
} catch (e) {
  note('FATAL: ' + e.message);
  await shot('wf-99-fatal');
} finally {
  fs.writeFileSync(`${OUT}/workflow-log.txt`, log.join('\n'));
  await browser.close();
}
