// UX slice B1 test — zoned TopNav + visible Console tab.
// The Pipeline Console is now a first-class tab (was hidden in the avatar
// menu); all original labels are unchanged; the avatar-menu entries remain
// for one release (compat); active tab carries aria-current.
import { chromium } from '@playwright/test';
import fs from 'fs';

const OUT = 'tests/shots';
fs.mkdirSync(OUT, { recursive: true });
const log = [];
const note = (m) => { log.push(m); console.log(m); };
const BASE = process.env.BASE || 'http://localhost:8001';
const EMAIL = process.env.EMAIL || 'dikshant.b@ciscientists.com';
const PASS = process.env.PASS || 'bhatia@770B2';

let fails = 0;
const check = (cond, msg) => { note(`${cond ? 'PASS' : 'FAIL'}: ${msg}`); if (!cond) fails++; };

const browser = await chromium.launch({ headless: process.env.HEADED ? false : true });
const page = await browser.newPage({ viewport: { width: 1440, height: 950 } });
page.on('pageerror', (e) => note('PAGEERROR: ' + e.message));

try {
  await page.goto(BASE, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await page.locator('input[type=email]').fill(EMAIL, { timeout: 20000 });
  await page.locator('input[type=password]').fill(PASS);
  await page.getByRole('button', { name: /^Sign in$/ }).click();
  await page.waitForTimeout(2500);

  // ---- all 8 tabs visible, original labels intact ----
  for (const label of ['Brief', 'News', 'Intelligence', 'Competitors', 'Summarize', 'Agent', 'Workflow', 'Console']) {
    const visible = await page.getByRole('button', { name: new RegExp(`^${label}$`) }).first().isVisible().catch(() => false);
    check(visible, `tab "${label}" visible`);
  }

  // ---- Console tab navigates to the Pipeline dashboard ----
  await page.getByRole('button', { name: /^Console$/ }).click();
  await page.waitForTimeout(2500);
  const pipelineOpen = await page.getByText(/Review Queue|Pipeline|Dashboard/i).first().isVisible().catch(() => false);
  check(pipelineOpen, 'Console tab opens the Pipeline console');

  // ---- aria-current on the active tab ----
  const ariaCurrent = await page.getByRole('button', { name: /^Console$/ }).getAttribute('aria-current').catch(() => null);
  check(ariaCurrent === 'page', `active tab carries aria-current=page (${ariaCurrent})`);

  // ---- avatar-menu compat entries still work ----
  await page.locator('button[class*="rounded-full"]').first().click();
  await page.waitForTimeout(600);
  const menuPipeline = await page.getByText('Pipeline Console').isVisible().catch(() => false);
  check(menuPipeline, 'avatar menu still lists Pipeline Console (compat)');
  await page.getByText('Summarize Hub').click();
  await page.waitForTimeout(1500);
  const summarizeOpen = await page.getByRole('button', { name: /^Summarize$/ }).getAttribute('aria-current').catch(() => null);
  check(summarizeOpen === 'page', 'avatar Summarize Hub entry navigates (aria-current moved)');

  // ---- nav stays one row at 1440 ----
  const nav = page.locator('header nav').first();
  const box = await nav.boundingBox();
  check(box && box.height < 60, `nav renders in one row (h=${box && box.height})`);
  await page.screenshot({ path: `${OUT}/b1-topnav.png` });
  note('shot b1-topnav');

  note(`\nRESULT: ${fails === 0 ? 'ALL GREEN' : fails + ' FAILURES'}`);
} catch (e) {
  note('FATAL: ' + e.message);
  await page.screenshot({ path: `${OUT}/b1-fatal.png`, fullPage: true }).catch(() => {});
  fails++;
} finally {
  fs.writeFileSync(`${OUT}/topnav-log.txt`, log.join('\n'));
  await browser.close();
  process.exit(fails === 0 ? 0 : 1);
}
