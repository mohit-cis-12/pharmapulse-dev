// Screenshot the admin Team & Access tab showing the new "Section access" toggles.
import { chromium } from '@playwright/test';
import fs from 'fs';

const BASE = process.env.BASE || 'http://localhost:8000';
const OUT = 'tests/_auto/shots';
fs.mkdirSync(OUT, { recursive: true });
const browser = await chromium.launch({ headless: true });
const page = await browser.newPage({ viewport: { width: 1500, height: 1100 } });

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
  // Open avatar menu → Team & Access
  await page.locator('header button').last().click({ timeout: 6000 });
  await page.waitForTimeout(700);
  await page.getByText('Team & Access').first().click({ timeout: 6000 });
  await page.waitForTimeout(2500);
  // Scroll to the News-only user card so its Section access block is visible.
  const card = page.locator('text=newsonly@ciscientists.com').first();
  await card.scrollIntoViewIfNeeded().catch(() => {});
  await page.waitForTimeout(500);
  const body = await page.evaluate(() => document.body.innerText);
  console.log('Section access label present: ' + /Section access/i.test(body));
  console.log('Restricted hint present: ' + /Restricted to 1 section/i.test(body));
  await page.screenshot({ path: `${OUT}/62-admin-section-toggles.png`, fullPage: true });
} catch (e) {
  console.log('FATAL: ' + e.message);
} finally {
  await browser.close();
}
