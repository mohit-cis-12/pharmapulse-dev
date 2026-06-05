// Verify a CI-skill run in Summarize is PERSISTED to Sync History and can be
// re-opened (after a full page reload) with the branded .docx still downloadable.
import { chromium } from '@playwright/test';
import fs from 'fs';

const OUT = 'tests/shots';
fs.mkdirSync(OUT, { recursive: true });
const log = [];
const note = (m) => { log.push(m); console.log(m); };
const shot = async (p, n) => { await p.screenshot({ path: `${OUT}/${n}.png`, fullPage: true }); note('shot ' + n); };

const RELEASE = `Viking Therapeutics today reported fourth quarter and full-year 2025 financial results. The company ended the year with approximately $800 million in cash and reported a net loss for the period. Management discussed the VK2809 Phase 2b VOYAGE program in MASH, enrollment, and guidance during the earnings call.`;

const browser = await chromium.launch({ headless: process.env.HEADED ? false : true });
const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
const page = await ctx.newPage();

const toSummarize = async () => {
  await page.getByText(/^Summarize$/i).first().click({ timeout: 10000 });
  await page.waitForTimeout(2000);
};

try {
  await page.goto('http://localhost:3000', { waitUntil: 'domcontentloaded', timeout: 60000 });
  await page.waitForTimeout(2500);
  await toSummarize();

  // Generate a skill alert.
  await page.locator('textarea').first().fill(RELEASE);
  const [resp] = await Promise.all([
    page.waitForResponse((r) => /\/skills\/[^/]+\/run/.test(r.url()) && r.request().method() === 'POST', { timeout: 90000 }),
    page.getByRole('button', { name: /Generate Branded Alert/i }).click({ timeout: 8000 }),
  ]);
  const j = await resp.json().catch(() => ({}));
  note('generated: status=' + resp.status() + ' company=' + j.matched_company);
  await page.waitForTimeout(1500);

  // History sidebar should now show the run (it was "0 ITEMS" before).
  const histType = page.getByText(/Earnings Alert/i).first();
  const inHistory = await histType.isVisible().catch(() => false);
  note('run appears in Sync History: ' + inHistory);
  await shot(page, 'hist-01-after-generate');

  // Full reload — history is persisted (localStorage / SQLite), React state is not.
  await page.reload({ waitUntil: 'domcontentloaded' });
  await page.waitForTimeout(2500);
  await toSummarize();
  await page.waitForTimeout(1000);

  const histAfterReload = page.getByText(/Earnings Alert/i).first();
  const persisted = await histAfterReload.isVisible().catch(() => false);
  note('history entry survives reload: ' + persisted);

  // Re-open it — the branded-alert output card should restore.
  await histAfterReload.click({ timeout: 8000 });
  await page.waitForTimeout(1500);
  const dl = page.getByRole('button', { name: /Download branded \.docx/i }).first();
  const restored = await dl.isVisible().catch(() => false);
  note('reopened from history → Download .docx available: ' + restored);
  await shot(page, 'hist-02-reopened');

  note(`RESULT: inHistory=${inHistory} persistedAfterReload=${persisted} reopenedDownloadable=${restored}`);
} catch (e) {
  note('FATAL: ' + e.message);
  await shot(page, 'hist-99-fatal');
} finally {
  fs.writeFileSync(`${OUT}/summarize-skill-history-log.txt`, log.join('\n'));
  await browser.close();
}
