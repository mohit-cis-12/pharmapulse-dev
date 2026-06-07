// UI test for MoA crowding / whitespace (Plan.txt A8). Frontend-only: groups the
// landscape assets by mechanism. Needs landscape data (run /landscape/sync first).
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

let crowdingVisible = false, moaRows = 0, fail = false;

try {
  await page.goto(BASE, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await page.locator('input[type=email]').fill(EMAIL, { timeout: 20000 });
  await page.locator('input[type=password]').fill(PASS);
  await Promise.all([
    page.waitForResponse((r) => r.url().includes('/auth/login'), { timeout: 30000 }).catch(() => null),
    page.getByRole('button', { name: /^Sign in$/ }).click(),
  ]);
  await page.waitForTimeout(1500);

  await page.getByRole('button', { name: /^Intelligence$/ }).click({ timeout: 10000 });
  // Landscape is the default sub-view; wait for assets to load.
  await page.waitForResponse((r) => r.url().includes('/landscape/assets'), { timeout: 20000 }).catch(() => null);
  await page.waitForTimeout(2000);

  crowdingVisible = await page.getByRole('heading', { name: /Mechanism crowding/i }).isVisible().catch(() => false);
  // Each mechanism row shows "N asset(s)".
  moaRows = await page.getByText(/\d+ assets?$/).count().catch(() => 0);
  note('crowding heading visible: ' + crowdingVisible + ' | MoA rows: ' + moaRows);
  // Scroll the crowding card into view for the screenshot.
  await page.getByRole('heading', { name: /Mechanism crowding/i }).scrollIntoViewIfNeeded().catch(() => {});
  await shot('moa-01-crowding');

  fail = !(crowdingVisible && moaRows >= 1);
  note(`RESULT: crowding=${crowdingVisible} rows=${moaRows} => ${fail ? 'FAIL' : 'PASS'}`);
} catch (e) {
  fail = true;
  note('FATAL: ' + e.message);
  await shot('moa-99-fatal');
} finally {
  fs.writeFileSync(`${OUT}/moa-crowding-log.txt`, log.join('\n'));
  await browser.close();
  process.exit(fail ? 1 : 0);
}
