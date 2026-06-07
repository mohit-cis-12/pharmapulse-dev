// Deals CI-director enhancements: surface the competitive read-through
// (competitive_implications), indication tags, priority badge, and "yours"
// highlighting — fields the API already returned but the UI dropped. FE-only.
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

let count = 0, indTagSeen = false, cardSeen = false, fail = false;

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

  const deals = await (await api.get(`${BASE}/deals?indication=MASH&days=540&limit=200`, { headers: auth })).json();
  count = deals.length;
  const keysOk = count === 0 || ['competitive_implications', 'indications', 'priority'].every((k) => k in deals[0]);
  const withImpl = deals.filter((d) => d.competitive_implications).length;
  note(`deals(MASH)=${count} keysOk=${keysOk} withImplications=${withImpl}`);

  await page.getByRole('button', { name: /^Intelligence$/ }).click({ timeout: 10000 });
  await page.waitForTimeout(600);
  await page.getByRole('button', { name: /^Deals$/ }).click({ timeout: 10000 });
  await page.waitForResponse((x) => x.url().includes('/deals'), { timeout: 20000 }).catch(() => null);
  await page.waitForTimeout(1200);

  if (count > 0) {
    cardSeen = await page.getByText(/Roche|acqui|merger|licens|partnership/i).first().isVisible().catch(() => false);
    // indication tags now render in the deal header (MASH on the 89bio/Roche deal)
    indTagSeen = await page.locator('.space-y-2 >> text=MASH').first().isVisible().catch(() => false);
  }
  await shot('deals-ui-01');

  // If implications exist anywhere, the read-through block must render.
  const implSeen = withImpl > 0
    ? await page.locator('[data-testid=deal-implications]').first().isVisible().catch(() => false)
    : true;
  const apiOk = keysOk;
  const uiOk = count === 0 ? true : (cardSeen && indTagSeen && implSeen);
  fail = !(apiOk && uiOk);
  note(`RESULT: api=${apiOk} card=${cardSeen} indTag=${indTagSeen} impl=${implSeen} => ${fail ? 'FAIL' : 'PASS'}`);
} catch (e) {
  fail = true;
  note('FATAL: ' + e.message);
  await shot('deals-ui-99-fatal');
} finally {
  fs.writeFileSync(`${OUT}/deals-ui-log.txt`, log.join('\n'));
  await browser.close();
  process.exit(fail ? 1 : 0);
}
