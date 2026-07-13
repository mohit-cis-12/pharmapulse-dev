// Verify the News-feed "Generated Alert" modal has NO Humanize controls after
// running a skill — only the alert content + Export to Docs + close.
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

  // News → open a feed → open the first article.
  await page.getByText(/^News$/).first().click({ timeout: 8000 });
  await page.waitForTimeout(2500);
  await page.getByText(/\bMASH\b/i).first().click({ timeout: 9000 }).catch(() => {});
  await page.waitForTimeout(3500);
  // Open the first article — its title is a full-width left-aligned button.
  const titleBtn = page.locator('button[class*="text-left"]').first();
  await titleBtn.click({ timeout: 8000 });
  await page.waitForTimeout(3500);
  await page.screenshot({ path: `${OUT}/72-article-detail.png` });

  // Find the Run Skill button in the AlertControls row.
  const runBtn = page.locator('button:has-text("Run Skill")').first();
  out.foundRunSkill = await runBtn.isVisible({ timeout: 8000 }).catch(() => false);
  if (out.foundRunSkill) {
    await runBtn.click({ timeout: 6000 });
    // Wait for the LLM (DeepSeek) to generate + the modal to open.
    await page.waitForSelector('text=Generated Alert', { timeout: 90000 });
    await page.waitForTimeout(1500);
    await page.screenshot({ path: `${OUT}/72-generated-alert-modal.png`, fullPage: false });
    const modal = await page.evaluate(() => document.body.innerText);
    out.modalShows_GeneratedAlert = /Generated Alert/.test(modal);
    out.modalShows_ExportToDocs = /Export to Docs/.test(modal);
    out.modalShows_HumanizeAs = /Humanize as/.test(modal);
    out.modalShows_HumanizeButton = /\bHumanize\b/.test(modal);
  }
  console.log(JSON.stringify(out, null, 1));
} catch (e) {
  console.log('FATAL: ' + e.message + '\n' + JSON.stringify(out, null, 1));
  await page.screenshot({ path: `${OUT}/72-fatal.png`, fullPage: false }).catch(() => {});
} finally {
  await browser.close();
}
