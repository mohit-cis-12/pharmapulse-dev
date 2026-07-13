// Verify the Summarize hub is skill-only: no Template toggle, no Advanced
// Options, no Categories&Templates / Background Intel sidebar items, and a
// skill run shows ONLY the SkillOutput card (no Matched Background banner,
// no humanize/Summary-Chat-Edit-Raw controls).
import { chromium } from '@playwright/test';
import fs from 'fs';

const BASE = process.env.BASE || 'http://localhost:8000';
const OUT = 'tests/_auto/shots';
fs.mkdirSync(OUT, { recursive: true });
const browser = await chromium.launch({ headless: true });
const page = await browser.newPage({ viewport: { width: 1500, height: 1000 } });
const out = {};

try {
  await page.goto(BASE, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await page.waitForTimeout(2000);
  const emailBox = page.locator('input[type="email"]').first();
  if (await emailBox.isVisible({ timeout: 5000 }).catch(() => false)) {
    await emailBox.fill('dikshant.b@ciscientists.com');
    await page.locator('input[type="password"]').first().fill('bhatia@770B2');
    await page.locator('button[type="submit"]').first().click();
    await page.waitForTimeout(3500);
  }

  await page.getByText(/^Summarize$/).first().click({ timeout: 8000 });
  await page.waitForTimeout(2500);
  await page.screenshot({ path: `${OUT}/70-summarize-skillonly.png`, fullPage: true });
  let body = await page.evaluate(() => document.body.innerText);

  out.hasSkillLabel = /CI Skill/.test(body);
  out.hasTemplateToggle = /\bTemplate\b/.test(body) && /\bSkill\b/.test(body) && /Advanced Options/.test(body);
  out.hasAdvancedOptions = /Advanced Options/.test(body);
  out.hasCategoriesTemplates = /Categories & Templates/.test(body);
  out.hasBackgroundIntel = /Background Intel/.test(body);
  out.hasGenerateBrandedAlert = /Generate Branded Alert/.test(body);

  // Run a skill
  const ta = page.locator('textarea').first();
  await ta.fill('Madrigal Pharmaceuticals reported Q2 Rezdiffra (resmetirom) net sales of $137 million, up sharply quarter over quarter, and reaffirmed its MASH commercial expansion. The company also noted progress in its compensated-cirrhosis program.');
  await page.waitForTimeout(400);
  await page.locator('button:has-text("Generate Branded Alert")').first().click({ timeout: 6000 });
  await page.waitForTimeout(40000);
  await page.screenshot({ path: `${OUT}/71-skill-result-only.png`, fullPage: true });
  body = await page.evaluate(() => document.body.innerText);

  out.afterRun_hasDownload = /Download|\.docx/i.test(body);
  out.afterRun_hasMatchedBackground = /Matched Background/i.test(body);
  out.afterRun_hasHumanize = /Humaniz/i.test(body);

  console.log(JSON.stringify(out, null, 1));
} catch (e) {
  console.log('FATAL: ' + e.message);
} finally {
  await browser.close();
}
