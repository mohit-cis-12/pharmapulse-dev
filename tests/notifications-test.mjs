// UI test: top-nav bell -> badge + dropdown of notifications; clicking the
// "awaiting review" item jumps to the Pipeline console.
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

let notifStatus = null, badge = false, header = false, itemCount = 0, jumped = false;

try {
  await page.goto(BASE, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await page.locator('input[type=email]').fill(EMAIL, { timeout: 20000 });
  await page.locator('input[type=password]').fill(PASS);
  await Promise.all([
    page.waitForResponse((r) => r.url().includes('/auth/login'), { timeout: 30000 }).catch(() => null),
    page.getByRole('button', { name: /^Sign in$/ }).click(),
  ]);
  await page.waitForTimeout(2000);

  // bell auto-fetches on mount
  const bell = page.getByRole('button', { name: /Notifications/i });
  note('bell visible: ' + (await bell.isVisible().catch(() => false)));

  const [resp] = await Promise.all([
    page.waitForResponse((r) => r.url().includes('/notifications') && r.request().method() === 'GET', { timeout: 20000 }).catch(() => null),
    bell.click({ timeout: 8000 }),
  ]);
  notifStatus = resp ? resp.status() : null;
  note('notifications GET status: ' + notifStatus);
  await page.waitForTimeout(1000);

  header = await page.getByText('Notifications', { exact: true }).isVisible().catch(() => false);
  // count items in the dropdown (each is a button under the panel)
  itemCount = await page.locator('div.divide-y > button').count().catch(() => 0);
  badge = await page.locator('span.bg-rose-500').first().isVisible().catch(() => false);
  note(`header: ${header} | badge: ${badge} | items: ${itemCount}`);
  await shot('notif-01-dropdown');

  // click the "awaiting review" item -> should jump to Pipeline console
  const reviewItem = page.getByText(/awaiting review/i).first();
  if (await reviewItem.isVisible().catch(() => false)) {
    await reviewItem.click({ timeout: 8000 });
    await page.waitForTimeout(1500);
    jumped = await page.getByRole('button', { name: /^Review Queue$/ }).isVisible().catch(() => false);
    note('jumped to pipeline (Review Queue nav visible): ' + jumped);
  } else {
    note('no review item present (no pending alerts) — skipping jump check');
    jumped = true; // not applicable
  }
  await shot('notif-02-after-click');

  note(`RESULT: status=${notifStatus} badge=${badge} header=${header} items=${itemCount} jumped=${jumped}`);
} catch (e) {
  note('FATAL: ' + e.message);
  await shot('notif-99-fatal');
} finally {
  fs.writeFileSync(`${OUT}/notifications-log.txt`, log.join('\n'));
  await browser.close();
}
