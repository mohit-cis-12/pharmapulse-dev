// Catalyst calendar — past-catalyst review. Slice 1.3 replaced the old
// Upcoming/Past toggle (testid catalyst-when) with the Month/Agenda calendar;
// past catalysts now live in the Agenda view's collapsible "Past 30 days"
// section. This verifies the Agenda renders and that the past section, when
// present, expands to show rows (empty-past is also valid on a forward-looking
// data set, so it is tolerated).
import { chromium } from '@playwright/test';
import fs from 'fs';

const OUT = 'tests/shots-staging';
fs.mkdirSync(OUT, { recursive: true });
const log = [];
const note = (m) => { log.push(m); console.log(m); };
const BASE = process.env.BASE || 'http://localhost:8001';
const EMAIL = process.env.EMAIL || 'dikshant.b@ciscientists.com';
const PASS = process.env.PASS || 'bhatia@770B2';

const browser = await chromium.launch({ headless: process.env.HEADED ? false : true });
const page = await browser.newPage({ viewport: { width: 1440, height: 950 } });
page.on('pageerror', (e) => note('PAGEERROR: ' + e.message));
const shot = async (n) => { await page.screenshot({ path: `${OUT}/${n}.png`, fullPage: true }); note('shot ' + n); };

let fail = false;
const check = (cond, msg) => { note(`${cond ? 'PASS' : 'FAIL'}: ${msg}`); if (!cond) fail = true; };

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
  await page.waitForTimeout(1200);

  // The calendar renders with its Month|Agenda toggle (Agenda is the default).
  const viewToggle = page.getByTestId('catalyst-view');
  check(await viewToggle.isVisible().catch(() => false), 'catalyst calendar view toggle visible');
  await viewToggle.getByRole('button', { name: /agenda/i }).click().catch(() => {});
  await page.waitForTimeout(600);

  // Agenda shows upcoming catalyst rows grouped by month.
  const agendaRows = await page.locator('.space-y-6 > div').count().catch(() => 0);
  check(agendaRows > 0, `agenda renders catalyst groups (${agendaRows})`);

  // The "Past 30 days (N)" section appears only when past catalysts exist.
  const pastBtn = page.getByRole('button', { name: /Past 30 days/i });
  const hasPast = await pastBtn.isVisible().catch(() => false);
  if (hasPast) {
    await pastBtn.click();
    await page.waitForTimeout(600);
    const expanded = await page.getByText(/Past 30 days \(\d+\) ▾/).isVisible().catch(() => false);
    check(expanded, 'Past 30 days section expands');
    await shot('catalyst-past-01');
  } else {
    note('no past-30-days catalysts in this dataset — forward-looking calendar, acceptable');
    await shot('catalyst-past-01');
  }

  note(`RESULT: ${fail ? 'FAIL' : 'PASS'}`);
} catch (e) {
  fail = true;
  note('FATAL: ' + e.message);
  await shot('catalyst-past-99-fatal');
} finally {
  fs.writeFileSync(`${OUT}/catalyst-past-log.txt`, log.join('\n'));
  await browser.close();
  process.exit(fail ? 1 : 0);
}
