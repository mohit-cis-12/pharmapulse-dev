// Event-history CI-director enhancements: type + validation-status filters and a
// clickable status breakdown for triage. FE-only (client-side over the loaded set).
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

let total = 0, confirmed = 0, breakdownSeen = false, rowsAll = 0, rowsConfirmed = 0, fail = false;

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

  const data = await (await api.get(`${BASE}/events?indication=MASH&limit=300`, { headers: auth })).json();
  total = data.count;
  confirmed = (data.events || []).filter((e) => e.validation_status === 'confirmed').length;
  note(`events(MASH)=${total} confirmed=${confirmed}`);

  await page.getByRole('button', { name: /^Intelligence$/ }).click({ timeout: 10000 });
  await page.waitForTimeout(600);
  await page.getByRole('button', { name: /Event history/ }).click({ timeout: 10000 });
  await page.waitForResponse((x) => x.url().includes('/events'), { timeout: 20000 }).catch(() => null);
  await page.waitForTimeout(1200);

  breakdownSeen = await page.locator('[data-testid=events-breakdown]').isVisible().catch(() => false);
  rowsAll = await page.locator('[data-testid=events-list] > div').count().catch(() => 0);

  // Filter to confirmed and confirm the list shrinks to the confirmed count.
  if (confirmed > 0) {
    await page.locator('[data-testid=events-status-filter]').selectOption('confirmed');
    await page.waitForTimeout(500);
    rowsConfirmed = await page.locator('[data-testid=events-list] > div').count().catch(() => 0);
  }
  note(`UI breakdown=${breakdownSeen} rowsAll=${rowsAll} rowsConfirmed=${rowsConfirmed}`);
  await shot('events-ui-01');

  const apiOk = total > 0;
  const uiOk = breakdownSeen && rowsAll === total && (confirmed === 0 || rowsConfirmed === confirmed);
  fail = !(apiOk && uiOk);
  note(`RESULT: api=${apiOk} ui=${uiOk} => ${fail ? 'FAIL' : 'PASS'}`);
} catch (e) {
  fail = true;
  note('FATAL: ' + e.message);
  await shot('events-ui-99-fatal');
} finally {
  fs.writeFileSync(`${OUT}/events-ui-log.txt`, log.join('\n'));
  await browser.close();
  process.exit(fail ? 1 : 0);
}
