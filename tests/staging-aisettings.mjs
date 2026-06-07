// Verify the AI-settings consolidation: Admin home has Team & Access | AI Models
// tabs with the 3 profiles; the old Summarize + News feed entries are gone.
import { chromium } from '@playwright/test';
import fs from 'fs';
const OUT = 'tests/shots-staging'; fs.mkdirSync(OUT, { recursive: true });
const log = []; const note = (m) => { log.push(m); console.log(m); };
const BASE = process.env.BASE || 'http://localhost:8001';
const browser = await chromium.launch({ headless: true });
const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
const errs = [];
page.on('console', (m) => { if (m.type() === 'error') errs.push(m.text().slice(0, 160)); });
page.on('pageerror', (e) => errs.push('PAGEERR ' + e.message));
const shot = (n) => page.screenshot({ path: `${OUT}/${n}.png`, fullPage: true }).then(() => note('shot ' + n)).catch(() => {});
const has = async (re) => (await page.getByText(re).count()) > 0;

try {
  await page.goto(BASE, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await page.locator('input[type=email]').fill('staging-admin@ciscientists.com', { timeout: 20000 });
  await page.locator('input[type=password]').fill('Staging#Admin1');
  await Promise.all([
    page.waitForResponse((r) => r.url().includes('/auth/login'), { timeout: 30000 }).catch(() => null),
    page.getByRole('button', { name: /^Sign in$/ }).click(),
  ]);
  await page.waitForTimeout(2500);

  // ── Admin home → tabs ──
  await page.locator('header button.rounded-full').last().click({ timeout: 8000 });
  await page.waitForTimeout(400);
  await page.getByText(/Team & Access/i).click({ timeout: 8000 });
  await page.waitForTimeout(1500);
  note('Admin: Team & Access tab present: ' + (await has(/^Team & Access$/)));
  note('Admin: AI Models tab present: ' + (await has(/^AI Models$/)));
  await shot('ai-01-admin-team');

  // ── AI Models tab ──
  const [aiResp] = await Promise.all([
    page.waitForResponse((r) => r.url().includes('/ai-settings'), { timeout: 15000 }).catch(() => null),
    page.getByRole('button', { name: /^AI Models$/ }).click({ timeout: 8000 }),
  ]);
  note('GET /ai-settings status: ' + (aiResp ? aiResp.status() : 'n/a'));
  await page.waitForTimeout(2000);
  note('AI Models: News Collation card: ' + (await has(/News Collation/i)));
  note('AI Models: Alert Generation card: ' + (await has(/Alert Generation/i)));
  note('AI Models: Alert subtitle mentions Summarize: ' + (await has(/Summarize hub/i)));
  note('AI Models: News Monitoring card: ' + (await has(/News Monitoring/i)));
  await shot('ai-02-admin-aimodels');

  // ── Summarize hub: no "AI Settings" in sidebar ──
  await page.getByText(/^Summarize$/).first().click({ timeout: 8000 });
  await page.waitForTimeout(1500);
  note('Summarize sidebar still has "AI Settings": ' + (await has(/^AI Settings$/)));
  await shot('ai-03-summarize');

  // ── News feed: no "AI model settings" in Feed settings ──
  await page.getByText(/^News$/).first().click({ timeout: 8000 });
  await page.waitForTimeout(2000);
  await page.getByText(/\bMASH\b/i).first().click({ timeout: 9000 }).catch(() => note('no MASH feed'));
  await page.waitForTimeout(2500);
  await page.getByRole('button', { name: /Feed settings/i }).click({ timeout: 9000 }).catch(() => note('no Feed settings btn'));
  await page.waitForTimeout(800);
  note('Feed settings menu still has "AI model settings": ' + (await has(/AI model settings/i)));
  await shot('ai-04-feed-settings');

} catch (e) {
  note('FATAL ' + e.message); await shot('ai-99-fatal');
} finally {
  note('\nCONSOLE/PAGE ERRORS (' + errs.length + '): ' + ([...new Set(errs)].join(' | ') || 'none'));
  fs.writeFileSync(`${OUT}/aisettings-log.txt`, log.join('\n'));
  await browser.close();
}
