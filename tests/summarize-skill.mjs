// UI test of the CI Skill as the PRIMARY generator in the Summarize tab.
// Switch to Summarize -> confirm skill mode is default -> paste an earnings
// release -> Generate Branded Alert -> verify the alert text + Download .docx.
//
// Run:  node tests/summarize-skill.mjs   (HEADED=1 to watch)
import { chromium } from '@playwright/test';
import fs from 'fs';

const OUT = 'tests/shots';
fs.mkdirSync(OUT, { recursive: true });
const log = [];
const note = (m) => { log.push(m); console.log(m); };

const RELEASE = `Akero Therapeutics today reported fourth quarter and full-year 2025 financial results and provided a business update. The company reported a net loss of $78.4 million for the full year 2025 and ended the year with $825 million in cash, cash equivalents and marketable securities, expected to fund operations into 2028. Management reiterated guidance and discussed the efruxifermin (EFX) Phase 3 SYNCHRONY program timelines, enrollment progress, and competitive positioning in MASH during the earnings call Q&A.`;

const browser = await chromium.launch({ headless: process.env.HEADED ? false : true });
const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
page.on('pageerror', (e) => note('PAGEERROR: ' + e.message));

const shot = async (n) => { await page.screenshot({ path: `${OUT}/${n}.png`, fullPage: true }); note('shot ' + n); };

try {
  await page.goto('http://localhost:3000', { waitUntil: 'domcontentloaded', timeout: 60000 });
  await page.waitForTimeout(2500);

  // Switch to the Summarize tab.
  await page.getByText(/^Summarize$/i).first().click({ timeout: 10000 });
  await page.waitForTimeout(2500);
  await shot('summ-01-intake');

  // Skill mode should be the default (a "Skill" / "Template" toggle is present).
  const skillToggle = page.getByRole('button', { name: /^\s*Skill\s*$/ }).first();
  const toggleVisible = await skillToggle.isVisible().catch(() => false);
  note('skill/template toggle present: ' + toggleVisible);

  // Confirm the skill grid shows the categories (Earnings, Regulatory, …).
  const body0 = await page.evaluate(() => document.body.innerText || '');
  const hasSkillGrid = /Earnings Alert/i.test(body0) && /Regulatory Alert/i.test(body0);
  note('skill grid shows categories: ' + hasSkillGrid);

  // Paste the earnings release.
  const ta = page.locator('textarea').first();
  await ta.fill(RELEASE);
  await page.waitForTimeout(400);
  await shot('summ-02-pasted');

  // Generate — wait on the /skills/{id}/run response.
  const genBtn = page.getByRole('button', { name: /Generate Branded Alert/i });
  note('clicking Generate Branded Alert…');
  let ok = false, hasDocx = false, company = null;
  try {
    const [resp] = await Promise.all([
      page.waitForResponse(
        (r) => /\/skills\/[^/]+\/run/.test(r.url()) && r.request().method() === 'POST',
        { timeout: 90000 },
      ),
      genBtn.click({ timeout: 8000 }),
    ]);
    note('run status: ' + resp.status());
    const j = await resp.json().catch(() => ({}));
    ok = resp.ok();
    hasDocx = !!j.docx_base64;
    company = j.matched_company;
    note('response: skill_id=' + j.skill_id + ' company=' + j.matched_company + ' headline=' + (j.headline || '').slice(0, 70));
  } catch (e) {
    note('no run response: ' + e.message);
  }
  await page.waitForTimeout(1500);
  await shot('summ-03-output');

  // Output card shows the headline + a Download branded .docx button.
  const dl = page.getByRole('button', { name: /Download branded \.docx/i }).first();
  const dlVisible = await dl.isVisible().catch(() => false);
  note('Download branded .docx button visible: ' + dlVisible);

  note(`RESULT: toggle=${toggleVisible} skillGrid=${hasSkillGrid} ran=${ok} hasDocx=${hasDocx} company=${company} downloadBtn=${dlVisible}`);
} catch (e) {
  note('FATAL: ' + e.message);
  await shot('summ-99-fatal');
} finally {
  fs.writeFileSync(`${OUT}/summarize-skill-log.txt`, log.join('\n'));
  await browser.close();
}
