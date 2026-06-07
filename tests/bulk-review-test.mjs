// UI test for bulk actions in the review queue (Plan.txt E72).
import { chromium } from '@playwright/test';
import fs from 'fs';
const OUT = 'tests/shots'; fs.mkdirSync(OUT, { recursive: true });
const log = []; const note = (m) => { log.push(m); console.log(m); };
const BASE = process.env.BASE || 'http://localhost:8001';
const EMAIL = process.env.EMAIL || 'staging-admin@ciscientists.com';
const PASS = process.env.PASS || 'Staging#Admin1';
const browser = await chromium.launch({ headless: process.env.HEADED ? false : true });
const page = await browser.newPage({ viewport: { width: 1440, height: 950 } });
page.on('pageerror', (e) => note('PAGEERROR: ' + e.message));
const shot = async (n) => { await page.screenshot({ path: `${OUT}/${n}.png`, fullPage: true }); note('shot ' + n); };
let boxes = 0, bulkBar = false, approveBtn = false, fail = false;
try {
  await page.goto(BASE, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await page.locator('input[type=email]').fill(EMAIL, { timeout: 20000 });
  await page.locator('input[type=password]').fill(PASS);
  await Promise.all([
    page.waitForResponse((r) => r.url().includes('/auth/login'), { timeout: 30000 }).catch(() => null),
    page.getByRole('button', { name: /^Sign in$/ }).click(),
  ]);
  await page.waitForTimeout(1500);
  await page.locator('button.rounded-full.bg-brand-100').first().click({ timeout: 8000 }).catch(() => {});
  await page.waitForTimeout(400);
  await page.getByRole('button', { name: /Pipeline Console/i }).click({ timeout: 8000 }).catch(() => {});
  await page.waitForTimeout(1500);
  await page.getByRole('button', { name: /Review Queue/i }).click({ timeout: 8000 }).catch(() => {});
  await page.waitForResponse((x) => x.url().includes('/review'), { timeout: 15000 }).catch(() => null);
  await page.waitForTimeout(1200);
  boxes = await page.locator('input[type=checkbox][aria-label="select alert"]').count().catch(() => 0);
  note('alert checkboxes: ' + boxes);
  if (boxes > 0) {
    await page.locator('input[type=checkbox][aria-label="select alert"]').first().check().catch(() => {});
    await page.waitForTimeout(500);
    bulkBar = await page.getByText(/\d+ selected/).isVisible().catch(() => false);
    approveBtn = await page.getByRole('button', { name: /Approve selected/i }).isVisible().catch(() => false);
  }
  note(`bulk bar=${bulkBar} approveBtn=${approveBtn}`);
  await shot('bulk-review-01');
  fail = !(boxes > 0 && bulkBar && approveBtn);
  note(`RESULT: boxes=${boxes} bar=${bulkBar} approve=${approveBtn} => ${fail ? 'FAIL' : 'PASS'}`);
} catch (e) { fail = true; note('FATAL: ' + e.message); await shot('bulk-review-99-fatal'); }
finally { fs.writeFileSync(`${OUT}/bulk-review-log.txt`, log.join('\n')); await browser.close(); process.exit(fail ? 1 : 0); }
