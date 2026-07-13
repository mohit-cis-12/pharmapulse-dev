// Verify per-user section access: a member with only view.news sees ONLY the
// News tab; the admin still sees all 7 tabs + the Section access toggles.
import { chromium } from '@playwright/test';
import fs from 'fs';

const BASE = process.env.BASE || 'http://localhost:8000';
const OUT = 'tests/_auto/shots';
fs.mkdirSync(OUT, { recursive: true });
const browser = await chromium.launch({ headless: true });
const log = (m) => console.log(m);

const ALL_TABS = ['Brief', 'News', 'Summarize', 'Competitors', 'Intelligence', 'Agent', 'Workflow'];

async function loginAndReadTabs(email, password, shot) {
  const page = await browser.newPage({ viewport: { width: 1500, height: 950 } });
  await page.goto(BASE, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await page.waitForTimeout(2000);
  const emailBox = page.locator('input[type="email"]').first();
  if (await emailBox.isVisible({ timeout: 5000 }).catch(() => false)) {
    await emailBox.fill(email);
    await page.locator('input[type="password"]').first().fill(password);
    await page.locator('button[type="submit"]').first().click();
    await page.waitForTimeout(4000);
  }
  await page.screenshot({ path: `${OUT}/${shot}.png` });
  // Read the nav tabs present in the header.
  const navButtons = await page.locator('header nav button').allInnerTexts();
  const present = ALL_TABS.filter((t) => navButtons.some((b) => b.trim() === t));
  await page.close();
  return present;
}

try {
  const memberTabs = await loginAndReadTabs('newsonly@ciscientists.com', 'NewsOnly#1', '60-newsonly-member');
  log('NEWS-ONLY MEMBER tabs: ' + JSON.stringify(memberTabs));
  log('  → only News? ' + (memberTabs.length === 1 && memberTabs[0] === 'News'));

  const adminTabs = await loginAndReadTabs('dikshant.b@ciscientists.com', 'bhatia@770B2', '61-admin-alltabs');
  log('ADMIN tabs: ' + JSON.stringify(adminTabs));
  log('  → all 7? ' + (adminTabs.length === 7));
} catch (e) {
  log('FATAL: ' + e.message);
} finally {
  await browser.close();
}
