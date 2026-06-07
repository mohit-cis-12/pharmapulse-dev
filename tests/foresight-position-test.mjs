// Foresight CI-director enhancement: Position watch now shows "you lead: …"
// (Position.behind), not just "ahead of you", completing the competitive
// standing. FE-only — behind[] was already in the payload.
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

let panelSeen = false, behindSeen = false, anyBehind = false, fail = false;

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

  await api.put(`${BASE}/me/assets`, { headers: auth, data: { assets: ['semaglutide', 'survodutide'] } });
  for (const a of ['semaglutide', 'survodutide']) {
    const pos = await (await api.get(`${BASE}/foresight/position/${a}`, { headers: auth })).json();
    note(`position ${a}: rank=${pos.rank}/${pos.total} ahead=${pos.ahead_of.length} behind=${pos.behind.length}`);
    if ((pos.behind || []).length > 0) anyBehind = true;
  }

  await page.getByRole('button', { name: /^Intelligence$/ }).click({ timeout: 10000 });
  await page.waitForTimeout(600);
  await page.getByRole('button', { name: /^Foresight$/ }).click({ timeout: 10000 });
  await page.waitForResponse((x) => x.url().includes('/foresight/threats'), { timeout: 20000 }).catch(() => null);
  await page.waitForTimeout(1500);

  panelSeen = await page.locator('[data-testid=position-watch]').isVisible().catch(() => false);
  behindSeen = await page.locator('[data-testid=position-behind]').first().isVisible().catch(() => false);
  note(`UI panel=${panelSeen} behindShown=${behindSeen} apiAnyBehind=${anyBehind}`);
  await shot('foresight-position-01');

  // Panel must render; if the API says a my-asset leads someone, the UI must show it.
  const ok = panelSeen && (anyBehind ? behindSeen : true);
  fail = !ok;
  note(`RESULT: panel=${panelSeen} behind=${behindSeen}(api=${anyBehind}) => ${fail ? 'FAIL' : 'PASS'}`);
} catch (e) {
  fail = true;
  note('FATAL: ' + e.message);
  await shot('foresight-position-99-fatal');
} finally {
  fs.writeFileSync(`${OUT}/foresight-position-log.txt`, log.join('\n'));
  await browser.close();
  process.exit(fail ? 1 : 0);
}
