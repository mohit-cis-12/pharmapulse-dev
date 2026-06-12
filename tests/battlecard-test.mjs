// UI test: Competitors -> open entity -> Battlecard -> panel + Download .docx.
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
  await page.locator('.grid button.text-left').first().click({ timeout: 8000 });
  await page.waitForTimeout(1500);

  const btn = page.getByRole('button', { name: /^Battlecard$/ });
  const btnVisible = await btn.isVisible().catch(() => false);
  note('Battlecard button visible: ' + btnVisible);
  let status = null;
  const respPromise = page.waitForResponse((r) => r.url().includes('/battlecard') && r.request().method() === 'POST', { timeout: 90000 }).catch(() => null);
  await btn.click({ timeout: 8000 });
  // D4: the staged skeleton ("Collecting coverage" / …) must appear within 2s
  // of clicking generate — no more blank 30s spinner.
  let skeleton = false;
  try {
    await page.getByText(/Collecting coverage/i).first().waitFor({ state: 'visible', timeout: 2000 });
    skeleton = true;
  } catch { /* stays false */ }
  note('D4 staged skeleton visible within 2s: ' + skeleton);
  const resp = await respPromise;
  status = resp ? resp.status() : null;
  note('battlecard POST status: ' + status);
  await page.waitForTimeout(2000);
  const dl = await page.getByRole('button', { name: /Download \.docx/i }).isVisible().catch(() => false);
  const panel = await page.getByText(/Snapshot|Competitive Positioning|Pipeline/i).first().isVisible().catch(() => false);
  note('battlecard panel visible: ' + panel + ' | Download .docx: ' + dl);
  await shot('bc-01-battlecard');

  note(`RESULT: button=${btnVisible} status=${status} panel=${panel} download=${dl} skeleton=${skeleton}`);
} catch (e) {
  note('FATAL: ' + e.message);
  await shot('bc-99-fatal');
} finally {
  fs.writeFileSync(`${OUT}/battlecard-log.txt`, log.join('\n'));
  await browser.close();
}
