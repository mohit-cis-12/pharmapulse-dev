// UI test for global keyboard shortcuts (Plan.txt E73).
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
let helpShown = false, helpClosed = false, navigated = false, fail = false;
try {
  await page.goto(BASE, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await page.locator('input[type=email]').fill(EMAIL, { timeout: 20000 });
  await page.locator('input[type=password]').fill(PASS);
  await Promise.all([
    page.waitForResponse((r) => r.url().includes('/auth/login'), { timeout: 30000 }).catch(() => null),
    page.getByRole('button', { name: /^Sign in$/ }).click(),
  ]);
  await page.waitForTimeout(1500);
  // Click body to ensure focus is not in an input.
  await page.locator('body').click({ position: { x: 700, y: 300 } }).catch(() => {});
  await page.keyboard.press('?');
  await page.waitForTimeout(500);
  helpShown = await page.getByRole('heading', { name: /Keyboard shortcuts/i }).isVisible().catch(() => false);
  note('help overlay on "?": ' + helpShown);
  await shot('kbd-01-help');
  await page.keyboard.press('Escape');
  await page.waitForTimeout(300);
  helpClosed = !(await page.getByRole('heading', { name: /Keyboard shortcuts/i }).isVisible().catch(() => false));
  note('help closed on Escape: ' + helpClosed);

  // "g" then "i" -> Intelligence.
  await page.keyboard.press('g');
  await page.waitForTimeout(150);
  await page.keyboard.press('i');
  await page.waitForTimeout(1200);
  navigated = await page.getByRole('heading', { name: /^Intelligence$/ }).isVisible().catch(() => false);
  note('g i -> Intelligence: ' + navigated);
  await shot('kbd-02-nav');

  fail = !(helpShown && helpClosed && navigated);
  note(`RESULT: help=${helpShown} closed=${helpClosed} nav=${navigated} => ${fail ? 'FAIL' : 'PASS'}`);
} catch (e) { fail = true; note('FATAL: ' + e.message); await shot('kbd-99-fatal'); }
finally { fs.writeFileSync(`${OUT}/keyboard-log.txt`, log.join('\n')); await browser.close(); process.exit(fail ? 1 : 0); }
