// UI test: Pipeline Console -> Articles -> open an article -> expand the Audit
// trail -> provenance (source + AI enrichment model/prompt) renders.
import { chromium } from '@playwright/test';
import fs from 'fs';

const OUT = 'tests/shots';
fs.mkdirSync(OUT, { recursive: true });
const log = [];
const note = (m) => { log.push(m); console.log(m); };
const BASE = process.env.BASE || 'http://localhost:8000';
const EMAIL = process.env.EMAIL || 'dikshant.b@ciscientists.com';
const PASS = process.env.PASS || 'PharmaPulse#Admin1';

const browser = await chromium.launch({ headless: process.env.HEADED ? false : true });
const page = await browser.newPage({ viewport: { width: 1440, height: 950 } });
page.on('pageerror', (e) => note('PAGEERROR: ' + e.message));
page.on('console', (m) => { if (m.type() === 'error') note('CONSOLE.ERR: ' + m.text().slice(0, 160)); });
const shot = async (n) => { await page.screenshot({ path: `${OUT}/${n}.png`, fullPage: true }); note('shot ' + n); };

let auditStatus = null, sourceSeen = false, provSeen = false, modelSeen = false;

try {
  await page.goto(BASE, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await page.locator('input[type=email]').fill(EMAIL, { timeout: 20000 });
  await page.locator('input[type=password]').fill(PASS);
  await Promise.all([
    page.waitForResponse((r) => r.url().includes('/auth/login'), { timeout: 30000 }).catch(() => null),
    page.getByRole('button', { name: /^Sign in$/ }).click(),
  ]);
  await page.waitForTimeout(2000);

  // open account menu (avatar) -> Pipeline Console
  await page.locator('header button.rounded-full').first().click({ timeout: 8000 });
  await page.getByText('Pipeline Console', { exact: true }).click({ timeout: 8000 });
  await page.waitForTimeout(1200);

  // go to Articles
  await page.getByRole('button', { name: /^Articles$/ }).click({ timeout: 10000 });
  await page.waitForResponse((r) => /\/articles(\?|$)/.test(r.url()) && r.request().method() === 'GET', { timeout: 20000 }).catch(() => null);
  await page.waitForTimeout(1500);

  // filter to processed (these carry AI enrichment) so the audit is rich
  await page.locator('select').first().selectOption('processed').catch(() => {});
  await page.waitForResponse((r) => r.url().includes('status=processed'), { timeout: 15000 }).catch(() => null);
  await page.waitForTimeout(1200);

  // open first article
  await page.locator('div.divide-y > button').first().click({ timeout: 8000 });
  await page.waitForTimeout(1200);
  note('drawer open: ' + (await page.getByText('Article detail').isVisible().catch(() => false)));

  // expand Audit trail (fires the /audit fetch)
  const [aResp] = await Promise.all([
    page.waitForResponse((r) => r.url().includes('/audit') && r.request().method() === 'GET', { timeout: 20000 }).catch(() => null),
    page.getByRole('button', { name: /Audit trail/i }).click({ timeout: 8000 }),
  ]);
  auditStatus = aResp ? aResp.status() : null;
  note('audit GET status: ' + auditStatus);
  await page.waitForTimeout(1200);

  sourceSeen = await page.getByText(/^Source$/i).isVisible().catch(() => false);
  provSeen = await page.getByText(/AI enrichment provenance/i).isVisible().catch(() => false);
  modelSeen = await page.getByText(/Model/i).first().isVisible().catch(() => false);
  note(`Source: ${sourceSeen} | provenance: ${provSeen} | model row: ${modelSeen}`);
  await shot('audit-01-drawer');

  note(`RESULT: audit=${auditStatus} source=${sourceSeen} provenance=${provSeen} model=${modelSeen}`);
} catch (e) {
  note('FATAL: ' + e.message);
  await shot('audit-99-fatal');
} finally {
  fs.writeFileSync(`${OUT}/audit-log.txt`, log.join('\n'));
  await browser.close();
}
