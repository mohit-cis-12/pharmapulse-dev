// Headed-style UI smoke test of the monitoring system. Drives the real React
// app at :3000 like a user would, screenshotting each view so we can see what
// actually renders (feed, article, Source Manager, AI settings).
//
// Run:  node tests/ui-smoke.mjs        (headless, screenshots to tests/shots)
//       HEADED=1 node tests/ui-smoke.mjs   (visible browser you can watch)
import { chromium } from '@playwright/test';
import fs from 'fs';

const OUT = 'tests/shots';
fs.mkdirSync(OUT, { recursive: true });
const log = [];
const note = (m) => { log.push(m); console.log(m); };

const browser = await chromium.launch({ headless: process.env.HEADED ? false : true });
const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
page.on('pageerror', (e) => note('PAGEERROR: ' + e.message));
page.on('console', (m) => { if (m.type() === 'error') note('CONSOLE.ERR: ' + m.text().slice(0, 160)); });

const shot = async (name) => {
  await page.screenshot({ path: `${OUT}/${name}.png`, fullPage: true });
  note('shot ' + name);
};
const textPeek = async (label) => {
  const t = (await page.evaluate(() => document.body.innerText || '')).replace(/\n{2,}/g, '\n').trim();
  note(`--- ${label} (first 600 chars) ---\n${t.slice(0, 600)}`);
};

try {
  await page.goto('http://localhost:3000', { waitUntil: 'domcontentloaded', timeout: 60000 });
  await page.waitForTimeout(3500);
  note('TITLE: ' + (await page.title()));
  await shot('01-home');
  await textPeek('HOME');

  // Open the MASH feed (it has the most articles).
  try {
    await page.getByText(/\bMASH\b/i).first().click({ timeout: 9000 });
    await page.waitForTimeout(4000);
    await shot('02-feed-mash');
    await textPeek('FEED');
  } catch (e) { note('feed open failed: ' + e.message); }

  // Open the first article in the feed, if any.
  try {
    const article = page.locator('article, [class*="card"], [role="button"]').filter({ hasText: /\w{20,}/ }).first();
    await article.click({ timeout: 7000 });
    await page.waitForTimeout(3500);
    await shot('03-article');
    await textPeek('ARTICLE');
    // back
    await page.goBack().catch(() => {});
    await page.waitForTimeout(1500);
  } catch (e) { note('article open failed: ' + e.message); }

  // Feed settings -> Manage sources (Source Manager).
  try {
    await page.getByText(/\bMASH\b/i).first().click({ timeout: 6000 }).catch(() => {});
    await page.waitForTimeout(2500);
    await page.getByRole('button', { name: /Feed settings/i }).click({ timeout: 9000 });
    await page.waitForTimeout(800);
    await shot('04-feed-settings-menu');
    await page.getByText(/Manage sources/i).click({ timeout: 9000 });
    await page.waitForTimeout(4000);
    await shot('05-source-manager');
    await textPeek('SOURCE MANAGER');
  } catch (e) { note('source manager failed: ' + e.message); }

  // AI model settings (shows the new "News Monitoring (LLM scraping)" card).
  try {
    await page.getByText(/\bMASH\b/i).first().click({ timeout: 6000 }).catch(() => {});
    await page.waitForTimeout(2000);
    await page.getByRole('button', { name: /Feed settings/i }).click({ timeout: 8000 });
    await page.waitForTimeout(600);
    await page.getByText(/AI model settings/i).click({ timeout: 8000 });
    await page.waitForTimeout(2500);
    await shot('06-ai-settings');
    await textPeek('AI SETTINGS');
  } catch (e) { note('ai settings failed: ' + e.message); }
} catch (e) {
  note('FATAL: ' + e.message);
} finally {
  fs.writeFileSync(`${OUT}/log.txt`, log.join('\n'));
  await browser.close();
}
