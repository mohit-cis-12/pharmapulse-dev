// UI test: Competitors -> Save a search (chip appears) -> open entity -> Export CSV button.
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

  await page.getByRole('button', { name: /^Competitors$/ }).click({ timeout: 10000 });
  await page.waitForResponse((r) => r.url().includes('/entities?'), { timeout: 20000 }).catch(() => null);
  await page.waitForTimeout(1500);

  // Save a search.
  await page.locator('input[placeholder="Search…"]').fill('Madrigal');
  await page.waitForTimeout(700);
  await Promise.all([
    page.waitForResponse((r) => r.url().includes('/me/searches') && r.request().method() === 'POST', { timeout: 15000 }).catch(() => null),
    page.getByRole('button', { name: /^Save$/ }).click({ timeout: 8000 }),
  ]);
  await page.waitForTimeout(1000);
  const savedLabel = await page.getByText(/^Saved:/i).isVisible().catch(() => false);
  note('Saved chip row visible: ' + savedLabel);
  await shot('exp-01-saved-search');

  // Open an entity, check Export CSV.
  await page.locator('.grid button.text-left').first().click({ timeout: 8000 });
  await page.waitForTimeout(1800);
  const exportBtn = await page.getByRole('button', { name: /Export CSV/i }).isVisible().catch(() => false);
  note('Export CSV button visible: ' + exportBtn);
  await shot('exp-02-entity-export');

  note(`RESULT: saved=${savedLabel} exportBtn=${exportBtn}`);
} catch (e) {
  note('FATAL: ' + e.message);
  await shot('exp-99-fatal');
} finally {
  fs.writeFileSync(`${OUT}/export-saved-log.txt`, log.join('\n'));
  await browser.close();
}
