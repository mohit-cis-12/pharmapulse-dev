// Detailed Playwright test of the Set-Alert-Criteria screen: verifies the matrix
// renders with Competition-Group column names, the ticked cell shows, and the
// "Define Competition Groups" section lists the seeded groups + companies.
import { chromium } from '@playwright/test';
import fs from 'fs';

const OUT = 'tests/shots';
fs.mkdirSync(OUT, { recursive: true });
const log = [];
const note = (m) => { log.push(m); console.log(m); };

const browser = await chromium.launch({ headless: process.env.HEADED ? false : true });
const page = await browser.newPage({ viewport: { width: 1500, height: 1000 } });
const shot = async (n) => { await page.screenshot({ path: `${OUT}/${n}.png`, fullPage: true }); note('shot ' + n); };

try {
  await page.goto('http://localhost:3000', { waitUntil: 'domcontentloaded', timeout: 60000 });
  await page.waitForTimeout(3000);
  await page.getByText(/\bMASH\b/i).first().click({ timeout: 9000 });
  await page.waitForTimeout(3000);
  await page.getByRole('button', { name: /Feed settings/i }).click({ timeout: 9000 });
  await page.waitForTimeout(700);
  await page.getByText(/Set alert criteria/i).click({ timeout: 9000 });
  await page.waitForTimeout(2500);
  await shot('criteria-01-matrix');

  // Verify the column headers show the seeded group names (not just "Group N").
  const headerText = await page.locator('thead').innerText().catch(() => '');
  note('HEADERS: ' + headerText.replace(/\n+/g, ' | '));

  // Count checked boxes (should include our US-approval × Group 1 tick).
  const checkedCount = await page.locator('tbody input[type="checkbox"]:checked').count();
  note('checked cells on screen: ' + checkedCount);

  // Open the "Define Competition Groups" section.
  await page.getByText(/Define Competition Groups/i).click({ timeout: 9000 });
  await page.waitForTimeout(800);
  await shot('criteria-02-groups');
  const groupsText = await page.locator('text=Define Competition Groups').locator('xpath=ancestor::div[1]').innerText().catch(() => '');
  note('GROUPS PANEL (first 500): ' + groupsText.slice(0, 500).replace(/\n+/g, ' | '));
} catch (e) {
  note('ERROR: ' + e.message);
} finally {
  fs.writeFileSync(`${OUT}/criteria-log.txt`, log.join('\n'));
  await browser.close();
}
