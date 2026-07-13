// Feed category-filter UI test — drives the browser:
//   login -> News -> open a feed -> open Filters -> assert the Categories control
//   (All + parent chips) -> click a parent, assert a /feed request carries
//   categories= -> expand a group, pick a leaf -> collapse Filters, assert the
//   active-categories pill -> click All, assert reset. Fails on any console error.
import { chromium } from '@playwright/test';
import fs from 'fs';
const OUT = 'tests/_auto/shots'; fs.mkdirSync(OUT, { recursive: true });
const log = []; const note = (m) => { log.push(m); console.log(m); };
const BASE = process.env.BASE || 'http://localhost:8000';
const EMAIL = process.env.EMAIL || 'dikshant.b@ciscientists.com';
const PASS = process.env.PASS || 'bhatia@770B2';
let fail = false; const bad = (m) => { fail = true; note('FAIL: ' + m); };

const browser = await chromium.launch({ headless: true });
const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
page.on('console', (m) => { if (m.type() === 'error') { fail = true; note('CONSOLE-ERROR: ' + m.text().slice(0, 300)); } });
page.on('pageerror', (e) => { fail = true; note('PAGEERROR: ' + e.message); });
const shot = async (n) => { await page.screenshot({ path: `${OUT}/${n}.png`, fullPage: true }); note('shot ' + n); };
const lastFeedURL = { url: '' };
page.on('request', (r) => { const u = r.url(); if (/\/feed\/[^/]+\?/.test(u) || /\/feed\/[^/?]+$/.test(u)) lastFeedURL.url = u; });

try {
  await page.goto(BASE, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await page.locator('input[type=email]').fill(EMAIL, { timeout: 20000 });
  await page.locator('input[type=password]').fill(PASS);
  await Promise.all([
    page.waitForResponse((r) => r.url().includes('/auth/login'), { timeout: 30000 }).catch(() => null),
    page.getByRole('button', { name: /^Sign in$/ }).click(),
  ]);
  await page.waitForTimeout(1200);

  // News tab -> open the first feed card. Cards render an <h3>{label}</h3>
  // (e.g. "MASH Intelligence") inside their button; heading role is unambiguous
  // here since the top-nav "Intelligence" tab is a <button>, not a heading.
  await page.getByRole('button', { name: /^News$/ }).first().click().catch(() => {});
  await page.waitForTimeout(1500);
  const card = page.getByRole('heading', { level: 3 }).first();
  await card.click({ timeout: 10000 }).catch(() => {});
  // Wait for the feed detail (heading "News on …")
  await page.getByRole('heading', { name: /^News on /i }).waitFor({ timeout: 20000 });
  const feedResp = await page.waitForResponse((r) => /\/feed\/[^/]+(\?|$)/.test(r.url()) && r.request().method() === 'GET', { timeout: 15000 }).catch(() => null);
  note('feed loaded, resp=' + (feedResp ? feedResp.status() : 'n/a'));
  await shot('cat-01-feed');

  // Open Filters
  await page.getByRole('button', { name: /^Filters/ }).click();
  await page.waitForTimeout(400);

  // Categories control present?
  const catLabel = await page.getByText('Categories', { exact: true }).first().isVisible().catch(() => false);
  if (!catLabel) bad('Categories label not found in Filters panel');
  for (const name of ['All', 'Press & PR', 'Regulatory', 'Science', 'Conferences']) {
    const ok = await page.getByRole('button', { name, exact: true }).first().isVisible().catch(() => false);
    if (!ok) bad(`category chip "${name}" not visible`);
    else note(`chip "${name}" visible`);
  }
  await shot('cat-02-filters-open');

  // Click the Regulatory parent -> a /feed request should carry categories=regulatory,filing
  await Promise.all([
    page.waitForResponse((r) => /\/feed\/[^/]+\?.*categories=/.test(r.url()), { timeout: 8000 }).catch(() => null),
    page.getByRole('button', { name: 'Regulatory', exact: true }).click(),
  ]);
  await page.waitForTimeout(600);
  if (/categories=[^&]*regulatory/.test(lastFeedURL.url) && /filing/.test(lastFeedURL.url)) {
    note('request carried categories=regulatory,filing: ' + decodeURIComponent(lastFeedURL.url.split('?')[1] || ''));
  } else {
    bad('feed request did not carry categories=regulatory,filing (last: ' + lastFeedURL.url + ')');
  }
  await shot('cat-03-regulatory-selected');

  // Expand Science group via its caret, then pick "PubMed" leaf
  await page.getByRole('button', { name: /Show Science sub-types/i }).click().catch(() => {});
  await page.waitForTimeout(300);
  const pubmed = page.getByRole('button', { name: 'PubMed', exact: true }).first();
  if (await pubmed.isVisible().catch(() => false)) {
    await Promise.all([
      page.waitForResponse((r) => /\/feed\/[^/]+\?.*categories=/.test(r.url()), { timeout: 8000 }).catch(() => null),
      pubmed.click(),
    ]);
    note('expanded Science, picked PubMed; categories now: ' + decodeURIComponent((lastFeedURL.url.split('?')[1] || '')));
  } else { bad('PubMed leaf not visible after expanding Science'); }
  await shot('cat-04-pubmed-leaf');

  // Collapse Filters -> active-categories pill should persist
  await page.getByRole('button', { name: /^Filters/ }).click();
  await page.waitForTimeout(300);
  const pill = await page.locator('span', { hasText: /FDA\/EMA|SEC Filings|PubMed|\+\d/ }).first().isVisible().catch(() => false);
  note('collapsed active-categories pill visible: ' + pill);
  if (!pill) bad('active-categories pill not visible when panel collapsed');
  await shot('cat-05-collapsed-pill');

  // Re-open, click All -> selection cleared, request has no categories=
  await page.getByRole('button', { name: /^Filters/ }).click();
  await page.waitForTimeout(300);
  await Promise.all([
    page.waitForResponse((r) => /\/feed\/[^/]+(\?|$)/.test(r.url()) && r.request().method() === 'GET', { timeout: 8000 }).catch(() => null),
    page.getByRole('button', { name: 'All', exact: true }).first().click(),
  ]);
  await page.waitForTimeout(600);
  if (/categories=/.test(lastFeedURL.url)) bad('after All, request still carried categories= (' + lastFeedURL.url + ')');
  else note('after All: category filter cleared (no categories= param)');
  await shot('cat-06-reset-all');

  note('RESULT: ' + (fail ? 'FAIL' : 'PASS'));
} catch (e) {
  bad('FATAL: ' + e.message);
  await shot('cat-99-fatal').catch(() => {});
  note('RESULT: FAIL');
} finally {
  fs.writeFileSync(`${OUT}/category-ui-log.txt`, log.join('\n'));
  await browser.close();
  process.exit(fail ? 1 : 0);
}
