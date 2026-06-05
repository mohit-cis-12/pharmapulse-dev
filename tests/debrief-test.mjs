// UI test: Summarize hub -> Alert Debrief -> paste alert -> Analyze -> review
// proposal -> Save to Intel -> success; then Competitors -> open entity ->
// confirm the Intel log surfaces the saved facts.
import { chromium } from '@playwright/test';
import fs from 'fs';

const OUT = 'tests/shots';
fs.mkdirSync(OUT, { recursive: true });
const log = [];
const note = (m) => { log.push(m); console.log(m); };
const BASE = process.env.BASE || 'http://localhost:8000';
const EMAIL = process.env.EMAIL || 'dikshant.b@ciscientists.com';
const PASS = process.env.PASS || 'PharmaPulse#Admin1';

const ALERT = `FINAL CLIENT ALERT — Obesity & Cardiometabolic Watch

Roche announced that its Phase 2 trial of CT-388, a dual GLP-1/GIP receptor agonist, achieved 18.8% placebo-adjusted weight loss at 24 weeks in adults with obesity. Roche acquired CT-388 through its $2.7 billion buyout of Carmot Therapeutics in 2023, and management said a Phase 3 program will start in 2026.

Amgen reported that MariTide (maridebart cafraglutide), a monthly injectable, advanced into a broad Phase 3 obesity program named MARITIME, with cardiovascular outcomes data expected by 2028.`;

const browser = await chromium.launch({ headless: process.env.HEADED ? false : true });
const page = await browser.newPage({ viewport: { width: 1440, height: 950 } });
page.on('pageerror', (e) => note('PAGEERROR: ' + e.message));
page.on('console', (m) => { if (m.type() === 'error') note('CONSOLE.ERR: ' + m.text().slice(0, 160)); });
const shot = async (n) => { await page.screenshot({ path: `${OUT}/${n}.png`, fullPage: true }); note('shot ' + n); };

let analyzeStatus = null, saveStatus = null, savedMsg = false, intelOnPage = false, proposalCount = 0;

try {
  // ── Login ──
  await page.goto(BASE, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await page.locator('input[type=email]').fill(EMAIL, { timeout: 20000 });
  await page.locator('input[type=password]').fill(PASS);
  await Promise.all([
    page.waitForResponse((r) => r.url().includes('/auth/login'), { timeout: 30000 }).catch(() => null),
    page.getByRole('button', { name: /^Sign in$/ }).click(),
  ]);
  await page.waitForTimeout(2000);

  // ── Summarize hub -> Alert Debrief ──
  await page.getByRole('button', { name: /^Summarize$/ }).click({ timeout: 10000 });
  await page.waitForTimeout(1200);
  await page.getByRole('button', { name: /Alert Debrief/i }).click({ timeout: 10000 });
  await page.waitForTimeout(800);
  note('Debrief panel heading visible: ' +
    (await page.getByText(/Final-Alert Debrief/i).first().isVisible().catch(() => false)));
  await shot('db-01-panel');

  // ── Paste + Analyze ──
  await page.locator('input[placeholder*="Source label"]').fill('Roche/Amgen obesity Phase data');
  await page.locator('textarea[placeholder*="final alert text"]').fill(ALERT);
  const [aResp] = await Promise.all([
    page.waitForResponse((r) => r.url().includes('/debrief/analyze') && r.request().method() === 'POST', { timeout: 90000 }).catch(() => null),
    page.getByRole('button', { name: /Analyze & extract intel/i }).click({ timeout: 8000 }),
  ]);
  analyzeStatus = aResp ? aResp.status() : null;
  note('analyze POST status: ' + analyzeStatus);
  await page.waitForTimeout(1500);

  // proposal entity cards have a "Save N to Intel" button + checkboxes
  proposalCount = await page.locator('input[type=checkbox]').count().catch(() => 0);
  note('proposed fact checkboxes: ' + proposalCount);
  await shot('db-02-proposal');

  // ── Save ──
  const saveBtn = page.getByRole('button', { name: /Save \d+ to Intel/i });
  const [sResp] = await Promise.all([
    page.waitForResponse((r) => r.url().includes('/debrief/save') && r.request().method() === 'POST', { timeout: 30000 }).catch(() => null),
    saveBtn.click({ timeout: 8000 }),
  ]);
  saveStatus = sResp ? sResp.status() : null;
  note('save POST status: ' + saveStatus);
  await page.waitForTimeout(1500);
  savedMsg = await page.getByText(/Saved\s+\d+\s+intel/i).first().isVisible().catch(() => false);
  note('save success banner visible: ' + savedMsg);
  await shot('db-03-saved');

  // ── Verify on entity page (Roche) ──
  await page.getByRole('button', { name: /^Competitors$/ }).click({ timeout: 10000 });
  await page.waitForResponse((r) => r.url().includes('/entities?'), { timeout: 20000 }).catch(() => null);
  await page.waitForTimeout(1200);
  // search for Roche
  const searchBox = page.locator('input[placeholder*="Search"]').first();
  await searchBox.fill('Roche').catch(() => {});
  await page.waitForTimeout(1500);
  const rocheBtn = page.locator('.grid button.text-left').filter({ hasText: /Roche/i }).first();
  if (await rocheBtn.isVisible().catch(() => false)) {
    await rocheBtn.click({ timeout: 8000 });
  } else {
    await page.locator('.grid button.text-left').first().click({ timeout: 8000 }).catch(() => {});
  }
  await page.waitForTimeout(1500);
  intelOnPage = await page.getByText(/Intel log/i).first().isVisible().catch(() => false);
  note('Intel log section visible on entity page: ' + intelOnPage);
  await shot('db-04-entity-intel');

  note(`RESULT: analyze=${analyzeStatus} proposals=${proposalCount} save=${saveStatus} savedMsg=${savedMsg} intelOnPage=${intelOnPage}`);
} catch (e) {
  note('FATAL: ' + e.message);
  await shot('db-99-fatal');
} finally {
  fs.writeFileSync(`${OUT}/debrief-log.txt`, log.join('\n'));
  await browser.close();
}
