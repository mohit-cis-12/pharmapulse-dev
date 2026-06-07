// Forecast CI-director enhancement: a delta-vs-base-rate badge on the prediction
// headline ("+N pts vs base rate" / "in line"), so a director sees instantly
// whether the asset out- or under-performs its reference class. FE-only.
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

let cardSeen = false, deltaSeen = false, insufficient = false, fail = false;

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
  await page.getByRole('button', { name: /^Forecast$/ }).click({ timeout: 10000 });
  await page.waitForSelector('[data-testid=forecast-panel]', { timeout: 15000 });

  await page.locator('[data-testid=predict-input]').fill('efruxifermin');
  // Match the predict POST specifically — "/forecast/predictions/pending" also
  // contains the substring "/predict", so filter by method to avoid the mount GET.
  const respP = page.waitForResponse(
    (x) => x.request().method() === 'POST' && new URL(x.url()).pathname.endsWith('/predict'),
    { timeout: 90000 },
  ).catch(() => null);
  await page.locator('[data-testid=predict-run]').click();
  const resp = await respP;
  let body = null;
  try { body = resp ? await resp.json() : null; } catch { /* non-json */ }
  if (body) { insufficient = !!body.insufficient_signal; note(`predict: prob=${body.probability} base=${body.base_rate?.p} insufficient=${insufficient}`); }
  await page.waitForTimeout(1500);

  cardSeen = await page.locator('[data-testid=forecast-card]').isVisible().catch(() => false);
  deltaSeen = await page.locator('[data-testid=forecast-delta]').isVisible().catch(() => false);
  note(`UI card=${cardSeen} delta=${deltaSeen} insufficient=${insufficient}`);
  await shot('forecast-delta-01');

  // If the forecast grounded (not insufficient), the delta badge must render.
  const ok = cardSeen && (insufficient || deltaSeen);
  fail = !ok;
  note(`RESULT: card=${cardSeen} delta=${deltaSeen} => ${fail ? 'FAIL' : 'PASS'}`);
} catch (e) {
  fail = true;
  note('FATAL: ' + e.message);
  await shot('forecast-delta-99-fatal');
} finally {
  fs.writeFileSync(`${OUT}/forecast-delta-log.txt`, log.join('\n'));
  await browser.close();
  process.exit(fail ? 1 : 0);
}
