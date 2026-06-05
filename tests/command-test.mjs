// UI test: global ⌘K/Ctrl+K command palette — opens, searches, renders entity +
// article results, Enter on an entity jumps to Competitors, Esc closes.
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

let opened = false, cmdStatus = null, rows = 0, jumped = false, closed = false;

try {
  await page.goto(BASE, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await page.locator('input[type=email]').fill(EMAIL, { timeout: 20000 });
  await page.locator('input[type=password]').fill(PASS);
  await Promise.all([
    page.waitForResponse((r) => r.url().includes('/auth/login'), { timeout: 30000 }).catch(() => null),
    page.getByRole('button', { name: /^Sign in$/ }).click(),
  ]);
  await page.waitForTimeout(2000);

  // open palette with Ctrl+K
  await page.keyboard.press('Control+k');
  await page.waitForTimeout(500);
  opened = await page.locator('[data-testid="command-palette"]').isVisible().catch(() => false);
  note('palette opened (Ctrl+K): ' + opened);

  // type a query
  const [resp] = await Promise.all([
    page.waitForResponse((r) => r.url().includes('/search/command') && r.request().method() === 'GET', { timeout: 15000 }).catch(() => null),
    page.locator('[data-testid="command-palette"] input').fill('madrigal'),
  ]);
  cmdStatus = resp ? resp.status() : null;
  note('command GET status: ' + cmdStatus);
  await page.waitForTimeout(1000);
  rows = await page.locator('[data-testid="command-palette"] button').count().catch(() => 0);
  note('result rows (buttons): ' + rows);
  await shot('cmd-01-results');

  // Enter selects the first row (an entity) -> jump to Competitors
  await page.locator('[data-testid="command-palette"] input').press('Enter');
  await page.waitForTimeout(1500);
  jumped = await page.getByRole('button', { name: /^Competitors$/ }).first().isVisible().catch(() => false);
  // Competitors tab should now be active (palette closed)
  const paletteGone = !(await page.locator('[data-testid="command-palette"]').isVisible().catch(() => false));
  note('jumped to competitors: ' + jumped + ' | palette closed: ' + paletteGone);

  // reopen + Esc closes
  await page.keyboard.press('Control+k');
  await page.waitForTimeout(400);
  await page.keyboard.press('Escape');
  await page.waitForTimeout(400);
  closed = !(await page.locator('[data-testid="command-palette"]').isVisible().catch(() => false));
  note('Esc closes palette: ' + closed);
  await shot('cmd-02-closed');

  note(`RESULT: opened=${opened} cmd=${cmdStatus} rows=${rows} jumped=${jumped} escClosed=${closed}`);
} catch (e) {
  note('FATAL: ' + e.message);
  await shot('cmd-99-fatal');
} finally {
  fs.writeFileSync(`${OUT}/command-log.txt`, log.join('\n'));
  await browser.close();
}
