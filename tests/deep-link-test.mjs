// Pass-3 cross-tab deep-linking: from a Landscape asset row, "Forecast this" jumps
// to the Forecast tab and auto-runs the prediction; "View in graph" jumps to the
// Graph tab centered on that asset. Removes the siloed-tabs friction.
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

let asset = '', fcPanel = false, fcInputOk = false, fcCard = false, grCentered = false, fail = false;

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
  await page.getByRole('button', { name: /^Landscape$/ }).click({ timeout: 10000 }).catch(() => null);
  await page.waitForResponse((x) => x.url().includes('/landscape/assets'), { timeout: 20000 }).catch(() => null);
  await page.waitForTimeout(1000);

  const tbl = page.locator('[data-testid=landscape-asset-table]');
  asset = ((await tbl.locator('tbody tr:nth-child(1) td:nth-child(1) a').first().textContent().catch(() => '')) || '').trim();
  note(`first asset = "${asset}"`);

  // "Forecast this" deep-link
  const predictP = page.waitForResponse(
    (x) => x.request().method() === 'POST' && new URL(x.url()).pathname.endsWith('/predict'),
    { timeout: 90000 },
  ).catch(() => null);
  await tbl.locator('tbody tr:nth-child(1) [data-testid=asset-forecast]').click();
  fcPanel = await page.locator('[data-testid=forecast-panel]').isVisible().catch(() => false);
  const inputVal = await page.locator('[data-testid=predict-input]').inputValue().catch(() => '');
  fcInputOk = inputVal.trim().toLowerCase() === asset.toLowerCase();
  await predictP;
  await page.waitForTimeout(1500);
  fcCard = await page.locator('[data-testid=forecast-card]').isVisible().catch(() => false);
  note(`forecast: panel=${fcPanel} inputPrefilled="${inputVal}"(${fcInputOk}) card=${fcCard}`);
  await shot('deep-link-forecast');

  // back to Landscape, then "View in graph" deep-link
  await page.getByRole('button', { name: /^Landscape$/ }).click({ timeout: 10000 });
  await page.waitForTimeout(800);
  const entP = page.waitForResponse((x) => x.url().includes('/graph/entity'), { timeout: 20000 }).catch(() => null);
  await tbl.locator('tbody tr:nth-child(1) [data-testid=asset-graph]').click();
  const entResp = await entP;
  let center = null;
  try { center = entResp ? (await entResp.json()).center : null; } catch { /* */ }
  await page.waitForTimeout(1200);
  const grVisible = await page.locator('[data-testid=graph-explorer]').isVisible().catch(() => false);
  grCentered = grVisible && !!center;
  note(`graph: explorer=${grVisible} center=${center ? center.label : 'null'}`);
  await shot('deep-link-graph');

  fail = !(fcPanel && fcInputOk && fcCard && grCentered);
  note(`RESULT: fcPanel=${fcPanel} input=${fcInputOk} card=${fcCard} graph=${grCentered} => ${fail ? 'FAIL' : 'PASS'}`);
} catch (e) {
  fail = true;
  note('FATAL: ' + e.message);
  await shot('deep-link-99-fatal');
} finally {
  fs.writeFileSync(`${OUT}/deep-link-log.txt`, log.join('\n'));
  await browser.close();
  process.exit(fail ? 1 : 0);
}
