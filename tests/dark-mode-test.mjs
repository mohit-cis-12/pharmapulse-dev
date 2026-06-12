// UI test for dark mode (Plan.txt E70). Frontend-only: toggle flips <html>.dark,
// persists to localStorage, and survives a reload.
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

let darkAfterToggle = false, persisted = '', darkAfterReload = false, bgDark = false, catalystCardDark = false, lightAgain = false, fail = false;

try {
  await page.goto(BASE, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await page.locator('input[type=email]').fill(EMAIL, { timeout: 20000 });
  await page.locator('input[type=password]').fill(PASS);
  await Promise.all([
    page.waitForResponse((r) => r.url().includes('/auth/login'), { timeout: 30000 }).catch(() => null),
    page.getByRole('button', { name: /^Sign in$/ }).click(),
  ]);
  await page.waitForTimeout(1500);

  // Flip to dark.
  await page.getByRole('button', { name: /Toggle dark mode/i }).click({ timeout: 10000 });
  await page.waitForTimeout(500);
  darkAfterToggle = await page.evaluate(() => document.documentElement.classList.contains('dark'));
  persisted = await page.evaluate(() => localStorage.getItem('theme') || '');
  bgDark = await page.evaluate(() => {
    const c = getComputedStyle(document.body).backgroundColor;
    const m = c.match(/\d+/g); if (!m) return false;
    const [r, g, b] = m.map(Number); return (r + g + b) / 3 < 80; // dark-ish
  });
  note(`after toggle: dark=${darkAfterToggle} persisted=${persisted} bodyBgDark=${bgDark}`);
  await shot('dark-01-on');

  // Persist across reload.
  await page.reload({ waitUntil: 'domcontentloaded' });
  await page.waitForTimeout(1200);
  darkAfterReload = await page.evaluate(() => document.documentElement.classList.contains('dark'));
  note('dark after reload: ' + darkAfterReload);

  // UX overhaul slice A3: Intelligence → Catalysts must not leak a
  // hardcoded-light card surface in dark mode (first card-ish element).
  await page.getByRole('button', { name: /^Intelligence$/ }).click({ timeout: 10000 });
  await page.waitForTimeout(1000);
  await page.getByRole('button', { name: /^Catalysts$/ }).click({ timeout: 10000 });
  await page.waitForTimeout(1500);
  catalystCardDark = await page.evaluate(() => {
    const el = document.querySelector('[data-testid="position-watch"]')
      || document.querySelector('main .rounded-xl, .rounded-xl');
    if (!el) return false;
    return getComputedStyle(el).backgroundColor !== 'rgb(255, 255, 255)';
  });
  note('catalysts first card not white in dark: ' + catalystCardDark);
  await shot('dark-02-catalysts');

  // Flip back to light.
  await page.getByRole('button', { name: /Toggle dark mode/i }).click({ timeout: 10000 });
  await page.waitForTimeout(400);
  lightAgain = !(await page.evaluate(() => document.documentElement.classList.contains('dark')));
  note('light again after second toggle: ' + lightAgain);

  fail = !(darkAfterToggle && persisted === 'dark' && bgDark && darkAfterReload && catalystCardDark && lightAgain);
  note(`RESULT: dark=${darkAfterToggle} persist=${persisted} bg=${bgDark} reload=${darkAfterReload} catalystCard=${catalystCardDark} light=${lightAgain} => ${fail ? 'FAIL' : 'PASS'}`);
} catch (e) {
  fail = true;
  note('FATAL: ' + e.message);
  await shot('dark-99-fatal');
} finally {
  fs.writeFileSync(`${OUT}/dark-mode-log.txt`, log.join('\n'));
  await browser.close();
  process.exit(fail ? 1 : 0);
}
