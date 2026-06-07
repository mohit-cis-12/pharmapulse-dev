// Signals CI-director enhancements: surface the detection timestamp ("2d ago")
// and the signal's subject (asset/entity) — both already in the API payload but
// previously unrendered. Frontend-only.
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

let count = 0, whenSeen = false, fail = false;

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

  // Use ALL so we see signals regardless of indication tagging.
  const items = await (await api.get(`${BASE}/signals`, { headers: auth })).json();
  count = items.length;
  const withDate = items.filter((s) => s.detected_at).length;
  note(`signals(ALL)=${count} withDetectedAt=${withDate}`);

  await page.getByRole('button', { name: /^Intelligence$/ }).click({ timeout: 10000 });
  await page.waitForTimeout(600);
  await page.getByRole('button', { name: /^Signals$/ }).click({ timeout: 10000 });
  await page.waitForResponse((x) => x.url().includes('/signals'), { timeout: 20000 }).catch(() => null);
  // switch the indication filter to ALL so the list isn't empty under MASH
  await page.getByRole('button', { name: /^ALL$/ }).click({ timeout: 8000 }).catch(() => null);
  await page.waitForTimeout(1200);

  whenSeen = await page.locator('[data-testid=signal-when]').first().isVisible().catch(() => false);
  note(`UI signal-when visible=${whenSeen}`);
  await shot('signals-ui-01');

  // If signals exist, the "when" timestamp must render; if none anywhere, empty-state is acceptable.
  const allSignals = await (await api.get(`${BASE}/signals?days=180&limit=500`, { headers: auth })).json();
  const ok = allSignals.length === 0 ? true : whenSeen;
  fail = !ok;
  note(`RESULT: count=${count} totalAny=${allSignals.length} when=${whenSeen} => ${fail ? 'FAIL' : 'PASS'}`);
} catch (e) {
  fail = true;
  note('FATAL: ' + e.message);
  await shot('signals-ui-99-fatal');
} finally {
  fs.writeFileSync(`${OUT}/signals-ui-log.txt`, log.join('\n'));
  await browser.close();
  process.exit(fail ? 1 : 0);
}
