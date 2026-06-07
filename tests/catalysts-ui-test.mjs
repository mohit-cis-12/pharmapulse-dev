// Catalysts CI-director enhancements: per-item countdown ("in 12d" / "in 3 mo")
// and "yours" highlighting for My-Asset catalysts. Frontend-only (API already
// carries event_date/asset/company).
import { chromium } from '@playwright/test';
import fs from 'fs';

const OUT = 'tests/shots-staging';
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

let count = 0, countdownSeen = false, fail = false;

try {
  await page.goto(BASE, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await page.locator('input[type=email]').fill(EMAIL, { timeout: 20000 });
  await page.locator('input[type=password]').fill(PASS);
  await Promise.all([
    page.waitForResponse((r) => r.url().includes('/auth/login'), { timeout: 30000 }).catch(() => null),
    page.getByRole('button', { name: /^Sign in$/ }).click(),
  ]);
  await page.waitForTimeout(1500);
  const token = await page.evaluate(() => localStorage.getItem('pharma_ci_token'));
  const auth = { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' };
  const api = page.context().request;

  const items = await (await api.get(`${BASE}/catalysts?indication=MASH`, { headers: auth })).json();
  count = items.length;
  note(`catalysts(MASH)=${count}`);

  await page.getByRole('button', { name: /^Intelligence$/ }).click({ timeout: 10000 });
  await page.waitForTimeout(600);
  await page.getByRole('button', { name: /^Catalysts$/ }).click({ timeout: 10000 });
  await page.waitForResponse((x) => x.url().includes('/catalysts'), { timeout: 20000 }).catch(() => null);
  await page.waitForTimeout(1200);

  // countdown text appears somewhere in the timeline
  const cd = page.locator('text=/in \\d+d|in \\d+ mo|today|tomorrow/').first();
  countdownSeen = await cd.isVisible().catch(() => false);
  note(`UI countdownSeen=${countdownSeen}`);
  await shot('catalysts-ui-01');

  // If there are upcoming catalysts, a countdown must render; if none, empty-state is acceptable.
  const ok = count === 0 ? true : countdownSeen;
  fail = !ok;
  note(`RESULT: count=${count} countdown=${countdownSeen} => ${fail ? 'FAIL' : 'PASS'}`);
} catch (e) {
  fail = true;
  note('FATAL: ' + e.message);
  await shot('catalysts-ui-99-fatal');
} finally {
  fs.writeFileSync(`${OUT}/catalysts-ui-log.txt`, log.join('\n'));
  await browser.close();
  process.exit(fail ? 1 : 0);
}
