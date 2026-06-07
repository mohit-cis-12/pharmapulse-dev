// Pass-4: cross-tab deep-linking extended to Signals rows — a signal about an
// asset gets Forecast/Graph buttons that jump to those tabs for that asset.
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

let btnCount = 0, fcPanel = false, inputFilled = false, fcCard = false, fail = false;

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
  await page.getByRole('button', { name: /^Signals$/ }).click({ timeout: 10000 });
  await page.waitForResponse((x) => x.url().includes('/signals'), { timeout: 20000 }).catch(() => null);
  // ALL indication so the signal list is populated regardless of tagging
  await page.getByRole('button', { name: /^ALL$/ }).click({ timeout: 8000 }).catch(() => null);
  await page.waitForTimeout(1200);

  btnCount = await page.locator('[data-testid=signal-forecast]').count().catch(() => 0);
  note(`signal-forecast buttons = ${btnCount}`);

  if (btnCount > 0) {
    const predictP = page.waitForResponse(
      (x) => x.request().method() === 'POST' && new URL(x.url()).pathname.endsWith('/predict'),
      { timeout: 90000 },
    ).catch(() => null);
    await page.locator('[data-testid=signal-forecast]').first().click();
    fcPanel = await page.locator('[data-testid=forecast-panel]').isVisible().catch(() => false);
    const v = await page.locator('[data-testid=predict-input]').inputValue().catch(() => '');
    inputFilled = v.trim().length > 0;
    await predictP;
    await page.waitForTimeout(1500);
    fcCard = await page.locator('[data-testid=forecast-card]').isVisible().catch(() => false);
    note(`forecast: panel=${fcPanel} inputFilled="${v}" card=${fcCard}`);
  } else {
    note('no asset-bearing signals to deep-link; skipping click (vacuous pass)');
  }
  await shot('signals-deeplink-01');

  // If any signal has an asset, the deep-link must land on a forecast.
  fail = btnCount > 0 ? !(fcPanel && inputFilled && fcCard) : false;
  note(`RESULT: buttons=${btnCount} panel=${fcPanel} input=${inputFilled} card=${fcCard} => ${fail ? 'FAIL' : 'PASS'}`);
} catch (e) {
  fail = true;
  note('FATAL: ' + e.message);
  await shot('signals-deeplink-99-fatal');
} finally {
  fs.writeFileSync(`${OUT}/signals-deeplink-log.txt`, log.join('\n'));
  await browser.close();
  process.exit(fail ? 1 : 0);
}
