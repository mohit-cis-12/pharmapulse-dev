// API + UI test for P4 — the forecast ledger + calibration track record.
// Verifies: a live prediction is logged to the ledger; the backtest scores the
// base-rate model against resolved trials; the scorecard returns a Brier score +
// reliability diagram + calibration gap; and the Track-Record panel renders.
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

let bt = null, sc = null, loggedLive = false, scorecardVisible = false, fail = false;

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

  // 1. Backtest scores the base-rate model on resolved trials.
  const bres = await api.post(`${BASE}/forecast/backtest?limit=1000`, { headers: auth });
  bt = await bres.json();
  note(`backtest created=${bt.created}`);

  // 2. Scorecard returns Brier + reliability + calibration gap.
  const sres = await api.get(`${BASE}/forecast/track-record`, { headers: auth });
  sc = await sres.json();
  note(`scorecard resolved=${sc.resolved} brier=${sc.brier} calib_gap=${sc.calibration_gap} bins=${(sc.reliability || []).length}`);

  // 3. A live prediction is logged to the ledger as pending.
  await api.post(`${BASE}/predict`, { headers: auth, timeout: 90000, data: { subject_type: 'asset', subject_value: 'efruxifermin', days: 365 } });
  const pres = await api.get(`${BASE}/forecast/predictions?kind=live&limit=10`, { headers: auth });
  const live = (await pres.json()).predictions || [];
  loggedLive = live.length > 0;
  note(`live ledger rows=${live.length}`);

  // 4. UI: Intelligence → Forecast → Track-record panel renders the scorecard.
  await page.getByRole('button', { name: /^Intelligence$/ }).click({ timeout: 10000 });
  await page.waitForTimeout(600);
  await page.getByRole('button', { name: /^Forecast$/ }).click({ timeout: 10000 });
  await page.waitForResponse((x) => x.url().includes('/forecast/track-record'), { timeout: 20000 }).catch(() => null);
  await page.waitForTimeout(1500);
  await page.locator('[data-testid=track-record]').scrollIntoViewIfNeeded().catch(() => {});
  await page.waitForTimeout(500);
  scorecardVisible = await page.locator('[data-testid=track-record-scorecard]').isVisible().catch(() => false);
  note(`UI track-record scorecard visible=${scorecardVisible}`);
  await shot('track-record-01');

  const scOk = sc && sc.resolved > 0 && sc.brier > 0 && sc.brier < 1
    && (sc.reliability || []).length > 0 && typeof sc.calibration_gap === 'number';
  fail = !(bt.created >= 0 && scOk && loggedLive && scorecardVisible);
  note(`RESULT: backtest=${bt.created} scOk=${scOk} live=${loggedLive} ui=${scorecardVisible} => ${fail ? 'FAIL' : 'PASS'}`);
} catch (e) {
  fail = true;
  note('FATAL: ' + e.message);
  await shot('track-record-99-fatal');
} finally {
  fs.writeFileSync(`${OUT}/track-record-log.txt`, log.join('\n'));
  await browser.close();
  process.exit(fail ? 1 : 0);
}
