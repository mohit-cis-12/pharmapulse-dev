import { chromium } from '@playwright/test';
import fs from 'fs';
const BASE = 'http://localhost:8000';
const OUT = 'tests/_auto/shots';
fs.mkdirSync(OUT, { recursive: true });
const browser = await chromium.launch({ headless: true });
const page = await browser.newPage({ viewport: { width: 1500, height: 1000 } });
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
  await page.getByText(/^News$/).first().click({ timeout: 8000 });
  await page.waitForTimeout(2500);
  await page.screenshot({ path: `${OUT}/dbg-1-news.png` });
  await page.getByText(/\bMASH\b/i).first().click({ timeout: 9000 });
  await page.waitForTimeout(3500);
  await page.screenshot({ path: `${OUT}/dbg-2-feed.png` });
  console.log('FEED TEXT:', (await page.evaluate(() => document.body.innerText)).replace(/\n{2,}/g,'\n').slice(0, 700));
  // Try clicking the first headline-ish link
  const headline = page.locator('h2, h3, a').filter({ hasText: /\w{25,}/ }).first();
  await headline.click({ timeout: 8000 }).catch((e) => console.log('headline click:', e.message.slice(0,80)));
  await page.waitForTimeout(3500);
  await page.screenshot({ path: `${OUT}/dbg-3-article.png` });
  const t = await page.evaluate(() => document.body.innerText);
  console.log('ARTICLE HAS Run CI Skill:', /Run CI Skill|Run Skill/.test(t));
  console.log('ARTICLE TEXT:', t.replace(/\n{2,}/g,'\n').slice(0, 500));
} catch (e) { console.log('FATAL:', e.message); } finally { await browser.close(); }
