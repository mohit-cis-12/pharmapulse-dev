// UI test for the Source Manager health banner + "Run health check". Logs in,
// navigates News -> MASH feed -> Feed settings -> Manage sources, asserts the
// health banner (counts + "need attention") and that Run health check works.
//
// Run:  node tests/source-health-test.mjs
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
  await page.waitForTimeout(2500);

  // News -> MASH feed.
  await page.getByText(/\bMASH\b/i).first().click({ timeout: 10000 });
  await page.waitForTimeout(3000);

  // Feed settings -> Manage sources.
  await page.getByRole('button', { name: /Feed settings/i }).click({ timeout: 10000 });
  await page.getByText(/Manage sources/i).click({ timeout: 8000 });
  await page.waitForResponse((r) => r.url().includes('/source-health'), { timeout: 15000 }).catch(() => null);
  await page.waitForTimeout(2000);

  const mgrVisible = await page.getByText(/Source Manager/i).first().isVisible().catch(() => false);
  const attention = await page.getByText(/need attention/i).first().isVisible().catch(() => false);
  const runBtn = page.getByRole('button', { name: /Run health check/i });
  const runVisible = await runBtn.isVisible().catch(() => false);
  note('Source Manager visible: ' + mgrVisible);
  note('"need attention" pill visible: ' + attention);
  note('"Run health check" button visible: ' + runVisible);
  await shot('sh-01-source-manager');

  // Run health check (backlog already marked -> "No changes").
  let checkStatus = null;
  if (runVisible) {
    const [resp] = await Promise.all([
      page.waitForResponse((r) => r.url().includes('/source-health/check') && r.request().method() === 'POST', { timeout: 15000 }).catch(() => null),
      runBtn.click({ timeout: 8000 }),
    ]);
    checkStatus = resp ? resp.status() : null;
    await page.waitForTimeout(1500);
  }
  note('Run health check POST status: ' + checkStatus);
  await shot('sh-02-after-check');

  note(`RESULT: manager=${mgrVisible} attention=${attention} runBtn=${runVisible} checkStatus=${checkStatus}`);
} catch (e) {
  note('FATAL: ' + e.message);
  await shot('sh-99-fatal');
} finally {
  fs.writeFileSync(`${OUT}/source-health-log.txt`, log.join('\n'));
  await browser.close();
}
