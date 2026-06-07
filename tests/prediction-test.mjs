// API + UI test for P2 — the grounded prediction engine.
// Verifies: a real asset produces a calibrated, base-rate-anchored, cited forecast
// (probability + drivers + calibration); the GROUNDING GATE returns
// "insufficient signal" (never an invented number) for an unknown subject; and the
// Intelligence → Forecast "Predict outcome" card renders a real probability.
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

let real = null, nonsense = null, cardVisible = false, probText = '', fail = false;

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

  // 1. Real asset → calibrated, anchored, cited forecast.
  const rres = await api.post(`${BASE}/predict`, {
    headers: auth, timeout: 90000, data: { subject_type: 'asset', subject_value: 'efruxifermin', days: 365 },
  });
  real = await rres.json();
  const br = real.base_rate || {};
  note(`efruxifermin: found=${real.subject.found} phase=${real.subject.phase_label} insufficient=${real.insufficient_signal} `
    + `prob=${real.probability} base=${br.p} drivers=${(real.drivers || []).length} calib=${real.calibration ? real.calibration.method : 'none'}`);

  // 2. GROUNDING GATE — an unknown subject must not get an invented probability.
  const nres = await api.post(`${BASE}/predict`, {
    headers: auth, timeout: 90000, data: { subject_type: 'asset', subject_value: 'zzznotarealdrug999' },
  });
  nonsense = await nres.json();
  note(`grounding gate: insufficient=${nonsense.insufficient_signal} prob=${nonsense.probability}`);

  // 3. UI: Intelligence → Forecast → Predict outcome card.
  await page.getByRole('button', { name: /^Intelligence$/ }).click({ timeout: 10000 });
  await page.waitForTimeout(600);
  await page.getByRole('button', { name: /^Forecast$/ }).click({ timeout: 10000 });
  await page.waitForTimeout(800);
  await page.locator('[data-testid=predict-input]').fill('resmetirom');
  await Promise.all([
    page.waitForResponse((x) => x.url().includes('/predict'), { timeout: 60000 }).catch(() => null),
    page.locator('[data-testid=predict-run]').click(),
  ]);
  await page.waitForTimeout(2500);
  cardVisible = await page.locator('[data-testid=forecast-card]').isVisible().catch(() => false);
  probText = await page.locator('[data-testid=forecast-probability]').innerText().catch(() => '');
  note(`UI card visible=${cardVisible} probability text="${probText}"`);
  await shot('prediction-01');

  const realOk = real && real.subject.found && !real.insufficient_signal
    && real.probability > 0 && real.probability < 1
    && real.base_rate && typeof real.base_rate.p === 'number'
    && (real.drivers || []).length > 0 && real.calibration && real.grounded === true;
  const gateOk = nonsense && nonsense.insufficient_signal === true && (nonsense.probability == null);
  fail = !(realOk && gateOk && cardVisible && /%/.test(probText));
  note(`RESULT: realOk=${realOk} gateOk=${gateOk} card=${cardVisible} => ${fail ? 'FAIL' : 'PASS'}`);
} catch (e) {
  fail = true;
  note('FATAL: ' + e.message);
  await shot('prediction-99-fatal');
} finally {
  fs.writeFileSync(`${OUT}/prediction-log.txt`, log.join('\n'));
  await browser.close();
  process.exit(fail ? 1 : 0);
}
