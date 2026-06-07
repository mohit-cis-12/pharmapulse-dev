// API + UI test for the tokenised .ics subscribe URL (Plan.txt A11).
// The crux: the token URL returns a valid calendar WITHOUT an auth header.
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

let urlStatus = null, noAuthStatus = null, isCalendar = false, badStatus = null, uiUrlShown = false, fail = false;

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
  const api = page.context().request;

  // Get the tokenised subscribe URL (auth required).
  const u = await api.get(`${BASE}/catalysts/subscribe-url`, { headers: { Authorization: `Bearer ${token}` } });
  urlStatus = u.status();
  const subUrl = urlStatus === 200 ? (await u.json()).url : '';
  note('subscribe-url status=' + urlStatus + ' url=' + subUrl.slice(0, 70) + '…');

  // The crux: fetch the .ics with NO auth header — must still work.
  const noAuth = await api.get(subUrl, { headers: {} });
  noAuthStatus = noAuth.status();
  const body = noAuthStatus === 200 ? await noAuth.text() : '';
  isCalendar = body.startsWith('BEGIN:VCALENDAR');
  note(`no-auth .ics status=${noAuthStatus} isCalendar=${isCalendar} bytes=${body.length}`);

  // A bogus token must be rejected.
  const bad = await api.get(`${BASE}/catalysts/subscribe/not-a-real-token/calendar.ics`, { headers: {} });
  badStatus = bad.status();
  note('bogus token status (expect 403): ' + badStatus);

  // UI: Catalysts -> Subscribe URL button reveals the link.
  await page.getByRole('button', { name: /^Intelligence$/ }).click({ timeout: 10000 });
  await page.waitForTimeout(600);
  await page.getByRole('button', { name: /Catalysts/i }).first().click({ timeout: 8000 });
  await page.waitForTimeout(1000);
  await page.getByRole('button', { name: /Subscribe URL/i }).click({ timeout: 8000 });
  await page.waitForTimeout(1200);
  uiUrlShown = await page.getByText(/Subscribe in your calendar app/i).isVisible().catch(() => false);
  note('UI subscribe URL shown: ' + uiUrlShown);
  await shot('ics-01-subscribe');

  fail = !(urlStatus === 200 && noAuthStatus === 200 && isCalendar && badStatus === 403 && uiUrlShown);
  note(`RESULT: url=${urlStatus} noAuth=${noAuthStatus} cal=${isCalendar} bad=${badStatus} ui=${uiUrlShown} => ${fail ? 'FAIL' : 'PASS'}`);
} catch (e) {
  fail = true;
  note('FATAL: ' + e.message);
  await shot('ics-99-fatal');
} finally {
  fs.writeFileSync(`${OUT}/ics-subscribe-log.txt`, log.join('\n'));
  await browser.close();
  process.exit(fail ? 1 : 0);
}
