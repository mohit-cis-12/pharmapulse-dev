// Pass-3 Catalysts: an Upcoming/Past toggle so a director can also review what
// just happened. Verifies the toggle switches the fetch (upcoming=false) and the
// view (rows or a "No past catalysts" empty-state), then restores Upcoming.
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

let upCount = 0, pastReqUpcomingFalse = false, pastViewOk = false, restored = false, fail = false;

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
  await page.waitForTimeout(600);
  await page.getByRole('button', { name: /^Catalysts$/ }).click({ timeout: 10000 });
  await page.waitForResponse((x) => x.url().includes('/catalysts') && !x.url().includes('subscribe'), { timeout: 20000 }).catch(() => null);
  await page.waitForTimeout(1000);
  upCount = await page.locator('.space-y-6 > div').count().catch(() => 0); // month groups in upcoming view

  // Switch to Past — expect a fetch with upcoming=false.
  const reqP = page.waitForRequest((r) => r.url().includes('/catalysts') && r.url().includes('upcoming=false'), { timeout: 15000 }).catch(() => null);
  await page.locator('[data-testid=catalyst-when] >> text=Past').click();
  const req = await reqP;
  pastReqUpcomingFalse = !!req;
  await page.waitForTimeout(1200);
  // Past view = either past rows, or the "No past catalysts" empty-state.
  const empty = await page.getByText(/No past catalysts/i).isVisible().catch(() => false);
  const rows = await page.locator('.space-y-6 > div').count().catch(() => 0);
  pastViewOk = empty || rows > 0;
  note(`upcomingGroups=${upCount} pastFetchUpcomingFalse=${pastReqUpcomingFalse} pastEmpty=${empty} pastGroups=${rows}`);
  await shot('catalyst-past-01');

  // Restore Upcoming.
  await page.locator('[data-testid=catalyst-when] >> text=Upcoming').click();
  await page.waitForResponse((x) => x.url().includes('/catalysts') && x.url().includes('upcoming=true'), { timeout: 15000 }).catch(() => null);
  await page.waitForTimeout(800);
  restored = (await page.locator('.space-y-6 > div').count().catch(() => 0)) > 0;
  note(`restored upcoming groups=${restored}`);

  fail = !(pastReqUpcomingFalse && pastViewOk && restored);
  note(`RESULT: pastFetch=${pastReqUpcomingFalse} pastView=${pastViewOk} restored=${restored} => ${fail ? 'FAIL' : 'PASS'}`);
} catch (e) {
  fail = true;
  note('FATAL: ' + e.message);
  await shot('catalyst-past-99-fatal');
} finally {
  fs.writeFileSync(`${OUT}/catalyst-past-log.txt`, log.join('\n'));
  await browser.close();
  process.exit(fail ? 1 : 0);
}
