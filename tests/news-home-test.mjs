// Salutation-removal + MASH-casing UI test. Verifies (1) NO personalized salutation anywhere after
// login — neither the time-based dashboard greeting ("Good morning/afternoon/evening, <name>.") nor the
// News-home "Welcome, <name>" — both replaced by neutral page titles; and (2) the indication renders
// ALL-CAPS "MASH" (never title-case "Mash") on the News-home feed cards.
import { chromium } from '@playwright/test';

const BASE = process.env.BASE || 'http://localhost:8001';
const EMAIL = process.env.EMAIL || 'dikshant.b@ciscientists.com';
const PASS = process.env.PASS || 'bhatia@770B2';
const SALUTATION = /Welcome,|Good (morning|afternoon|evening),/i;

let fails = 0;
const note = (m) => console.log(m);
const check = (cond, msg) => { note(`${cond ? 'PASS' : 'FAIL'}: ${msg}`); if (!cond) fails++; };

const browser = await chromium.launch({ headless: process.env.HEADED ? false : true });
const page = await browser.newPage({ viewport: { width: 1440, height: 950 } });
page.on('pageerror', (e) => note('PAGEERROR: ' + e.message));

try {
  await page.goto(BASE, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await page.locator('input[type=email]').fill(EMAIL, { timeout: 20000 });
  await page.locator('input[type=password]').fill(PASS);
  await page.getByRole('button', { name: /^Sign in$/ }).click();
  await page.waitForTimeout(3500);

  // (1a) The default landing (the Brief dashboard) has no time-based salutation.
  const landing = await page.locator('body').innerText();
  check(!SALUTATION.test(landing), 'Landing (Brief) has no salutation greeting');
  const briefTitle = await page.getByRole('heading', { name: /^Your brief$/ }).first().isVisible().catch(() => false);
  check(briefTitle, 'Brief shows the neutral "Your brief" title (greeting removed)');

  // Navigate to the News home (its own landing with feed cards).
  await page.getByRole('button', { name: /^News$/ }).first().click().catch(() => {});
  await page.waitForTimeout(2000);
  const news = await page.locator('body').innerText();

  // (1b) News home has no "Welcome, <name>" salutation.
  check(!SALUTATION.test(news), 'News home has no "Welcome," salutation');
  const newsTitle = await page.getByRole('heading', { name: /^News feeds$/ }).first().isVisible().catch(() => false);
  check(newsTitle, 'News home shows the neutral "News feeds" title');

  // (2) Indication renders all-caps MASH, never title-case "Mash".
  check(/MASH/.test(news), 'News home renders "MASH" (all-caps)');
  check(!/\bMash\b/.test(news), 'News home has no title-case "Mash"');

  await page.screenshot({ path: 'tests/shots/news-home.png' });
} catch (e) {
  note('FATAL: ' + (e && e.message));
  fails++;
} finally {
  await browser.close();
}

console.log(fails === 0 ? 'RESULT: PASS — salutations removed (Brief + News home) + MASH all-caps' : `RESULT: FAIL (${fails})`);
process.exit(fails === 0 ? 0 : 1);
