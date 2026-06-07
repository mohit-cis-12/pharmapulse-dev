// Pass-3 Forecast coherence: after predicting an asset, the base-rate reference
// class auto-syncs to that asset's phase + mechanism, so the anchor below matches
// what was forecasted. Verifies the refclass MoA input mirrors the predicted MoA.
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

let moaClass = null, moaInput = '', synced = false, fail = false;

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
  const respP = page.waitForResponse(
    (x) => x.request().method() === 'POST' && new URL(x.url()).pathname.endsWith('/predict'),
    { timeout: 90000 },
  ).catch(() => null);
  await page.locator('[data-testid=predict-run]').click();
  const resp = await respP;
  let body = null; try { body = resp ? await resp.json() : null; } catch { /* */ }
  moaClass = body?.subject?.moa_class || null;
  await page.waitForTimeout(2000);

  moaInput = await page.locator('[data-testid=refclass-moa]').inputValue().catch(() => '');
  synced = !!moaClass && moaInput.trim() === moaClass.trim();
  note(`predicted moa_class="${moaClass}" refclass-moa input="${moaInput}" synced=${synced}`);
  await shot('forecast-sync-01');

  // If the asset grounded with a mechanism, the ref-class MoA must mirror it.
  fail = moaClass ? !synced : false;
  note(`RESULT: moa="${moaClass}" synced=${synced} => ${fail ? 'FAIL' : 'PASS'}`);
} catch (e) {
  fail = true;
  note('FATAL: ' + e.message);
  await shot('forecast-sync-99-fatal');
} finally {
  fs.writeFileSync(`${OUT}/forecast-sync-log.txt`, log.join('\n'));
  await browser.close();
  process.exit(fail ? 1 : 0);
}
