// UI test: Morning Brief is the landing after login — greeting, stat strip,
// and the three sections (signals / catalysts / coverage) render. Also verify
// a stat card jumps to the right tab.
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

let briefStatus = null, greeting = false, stats = 0, changed = false, jumped = false;

try {
  await page.goto(BASE, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await page.locator('input[type=email]').fill(EMAIL, { timeout: 20000 });
  await page.locator('input[type=password]').fill(PASS);
  // brief is the default landing -> /me/brief should fire right after login
  const [resp] = await Promise.all([
    page.waitForResponse((r) => r.url().includes('/me/brief') && r.request().method() === 'GET', { timeout: 30000 }).catch(() => null),
    page.getByRole('button', { name: /^Sign in$/ }).click(),
  ]);
  briefStatus = resp ? resp.status() : null;
  note('brief GET status: ' + briefStatus);
  await page.waitForTimeout(1500);

  greeting = await page.getByText(/Good (morning|afternoon|evening)/i).isVisible().catch(() => false);
  note('greeting visible: ' + greeting);
  // stat cards (4)
  stats = await page.getByText(/High-priority news|New signals|Catalysts \(14d\)|Awaiting review/i).count().catch(() => 0);
  changed = await page.getByText(/What changed/i).first().isVisible().catch(() => false);
  note(`stat labels: ${stats} | 'What changed' section: ${changed}`);
  await shot('brief-01-landing');

  // click the "Awaiting review" stat -> jumps to pipeline
  await page.getByText('Awaiting review', { exact: true }).click({ timeout: 8000 }).catch(() => {});
  await page.waitForTimeout(1500);
  jumped = await page.getByRole('button', { name: /^Review Queue$/ }).isVisible().catch(() => false);
  note('jumped to pipeline via stat card: ' + jumped);
  await shot('brief-02-after-jump');

  note(`RESULT: brief=${briefStatus} greeting=${greeting} stats=${stats} changed=${changed} jumped=${jumped}`);
} catch (e) {
  note('FATAL: ' + e.message);
  await shot('brief-99-fatal');
} finally {
  fs.writeFileSync(`${OUT}/brief-log.txt`, log.join('\n'));
  await browser.close();
}
