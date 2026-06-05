// UI test for the Competitors tab + Watchlist. Drives the SERVED prod app at
// :8000 (the api serves dist) like a user: log in, open Competitors, open an
// entity, Follow it, open My Watchlist, verify the feed, then unfollow.
//
// Run:  node tests/watchlist-test.mjs
//       HEADED=1 node tests/watchlist-test.mjs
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

  // 1) Log in.
  await page.locator('input[type=email]').fill(EMAIL, { timeout: 20000 });
  await page.locator('input[type=password]').fill(PASS);
  const [loginResp] = await Promise.all([
    page.waitForResponse((r) => r.url().includes('/auth/login') && r.request().method() === 'POST', { timeout: 30000 }).catch(() => null),
    page.getByRole('button', { name: /^Sign in$/ }).click(),
  ]);
  note('login status: ' + (loginResp ? loginResp.status() : 'n/a'));
  await page.waitForTimeout(2500);
  await shot('wl-01-after-login');

  // 2) Competitors tab.
  await page.getByRole('button', { name: /^Competitors$/ }).click({ timeout: 10000 });
  await page.waitForResponse((r) => r.url().includes('/entities?'), { timeout: 20000 }).catch(() => null);
  await page.waitForTimeout(2000);
  const cardCount = await page.locator('.grid button.text-left').count();
  note('entity cards: ' + cardCount);
  await shot('wl-02-competitors');

  // 3) Open first entity.
  const firstName = await page.locator('.grid button.text-left p').first().innerText().catch(() => '');
  note('opening entity: ' + firstName);
  await page.locator('.grid button.text-left').first().click({ timeout: 8000 });
  await page.waitForResponse((r) => /\/entities\/[^?]+/.test(r.url()), { timeout: 15000 }).catch(() => null);
  await page.waitForTimeout(1500);
  const recentVisible = await page.getByText(/Recent coverage/i).first().isVisible().catch(() => false);
  note('entity detail "Recent coverage" visible: ' + recentVisible);
  await shot('wl-03-entity-detail');

  // 4) Follow.
  let followOk = false;
  try {
    const [r] = await Promise.all([
      page.waitForResponse((rr) => rr.url().includes('/me/follows') && rr.request().method() === 'POST', { timeout: 15000 }),
      page.getByRole('button', { name: /^Follow$/ }).click({ timeout: 8000 }),
    ]);
    followOk = r.ok();
    note('follow POST status: ' + r.status());
  } catch (e) { note('follow click/resp: ' + e.message); }
  await page.waitForTimeout(1000);
  const followingNow = await page.getByRole('button', { name: /Following/ }).isVisible().catch(() => false);
  note('button now shows "Following": ' + followingNow);
  await shot('wl-04-following');

  // 5) Back → My Watchlist → verify feed.
  await page.getByRole('button', { name: /Back to all/i }).click({ timeout: 8000 });
  await page.waitForTimeout(800);
  await page.getByRole('button', { name: /My Watchlist/ }).click({ timeout: 8000 });
  await page.waitForResponse((r) => r.url().includes('/me/watchlist/feed'), { timeout: 15000 }).catch(() => null);
  await page.waitForTimeout(2000);
  const feedRows = await page.locator('.space-y-2 > div').count().catch(() => 0);
  note('watchlist feed rows: ' + feedRows);
  await shot('wl-05-my-watchlist');

  // 6) Cleanup — unfollow via the chip ×.
  await page.getByTitle('Unfollow').first().click({ timeout: 5000 }).catch(() => note('no unfollow chip'));
  await page.waitForTimeout(800);

  note(`RESULT: cards=${cardCount} detail=${recentVisible} followOk=${followOk} following=${followingNow} feedRows=${feedRows}`);
} catch (e) {
  note('FATAL: ' + e.message);
  await shot('wl-99-fatal');
} finally {
  fs.writeFileSync(`${OUT}/watchlist-log.txt`, log.join('\n'));
  await browser.close();
}
