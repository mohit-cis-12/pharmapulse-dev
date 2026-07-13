// Verify the DeepSeek provider + model dropdown appear in Admin > AI Models,
// and that the Summarize hub generates real output through DeepSeek.
import { chromium } from '@playwright/test';
import fs from 'fs';

const BASE = process.env.BASE || 'http://localhost:8000';
const OUT = 'tests/_auto/shots';
fs.mkdirSync(OUT, { recursive: true });
const browser = await chromium.launch({ headless: true });
const page = await browser.newPage({ viewport: { width: 1500, height: 950 } });
const log = (m) => console.log(m);

try {
  await page.goto(BASE, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await page.waitForTimeout(2000);
  const emailBox = page.locator('input[type="email"]').first();
  if (await emailBox.isVisible({ timeout: 4000 }).catch(() => false)) {
    await emailBox.fill('dikshant.b@ciscientists.com');
    await page.locator('input[type="password"]').first().fill('bhatia@770B2');
    await page.locator('button[type="submit"]').first().click();
    await page.waitForTimeout(3500);
  }

  // Profile avatar menu -> Team & Access (admin mode) -> AI Models tab
  await page.locator('header button, nav button').last().click({ timeout: 6000 });
  await page.waitForTimeout(800);
  await page.getByText('Team & Access').first().click({ timeout: 6000 });
  await page.waitForTimeout(2000);
  await page.getByRole('button', { name: 'AI Models' }).click({ timeout: 8000 });
  await page.waitForTimeout(2500);
  const body = await page.evaluate(() => document.body.innerText);
  log('DeepSeek provider visible: ' + /DeepSeek/i.test(body));
  log('deepseek-chat selected visible: ' + /deepseek-chat/i.test(body));
  await page.screenshot({ path: `${OUT}/50-ai-settings-deepseek.png`, fullPage: true });

  // Summarize flow end-to-end on DeepSeek
  await page.getByText(/^Summarize$/).first().click({ timeout: 8000 }).catch(async () => {
    await page.goto(BASE, { waitUntil: 'domcontentloaded' });
    await page.waitForTimeout(2000);
    await page.getByText(/^Summarize$/).first().click({ timeout: 8000 });
  });
  await page.waitForTimeout(2500);
  // Switch to Template mode if a Skill/Template toggle exists (template mode uses /generate).
  await page.getByText(/^Template$/).first().click({ timeout: 4000 }).catch(() => {});
  await page.waitForTimeout(800);
  const ta = page.locator('textarea').first();
  await ta.fill('Akero Therapeutics announced topline results from its Phase 3 SYNCHRONY Histology study of efruxifermin in pre-cirrhotic MASH. 39% of patients on 50mg achieved fibrosis improvement vs 15% placebo (p<0.001). BLA submission planned for H1 2027.');
  await page.waitForTimeout(500);
  await page.locator('button:has-text("Summarize"), button:has-text("Generate")').last().click({ timeout: 6000 });
  await page.waitForTimeout(45000);
  await page.screenshot({ path: `${OUT}/51-summarize-deepseek.png`, fullPage: true });
  const after = await page.evaluate(() => document.body.innerText);
  log('Summarize produced output: ' + /SYNCHRONY|fibrosis|Akero/i.test(after.slice(after.indexOf('SOURCE') > -1 ? after.indexOf('SOURCE') : 0)));
  log('Quota/config error shown: ' + /quota|not configured|unavailable|failed/i.test(after));
} catch (e) {
  log('FATAL: ' + e.message);
} finally {
  await browser.close();
}
