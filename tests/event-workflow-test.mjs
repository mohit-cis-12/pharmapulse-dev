// UI test: create an event-triggered workflow via the Workflow form and verify
// it renders with "Real-time · on match". (Cleanup is done via API afterward.)
import { chromium } from '@playwright/test';
import fs from 'fs';

const OUT = 'tests/shots';
fs.mkdirSync(OUT, { recursive: true });
const log = [];
const note = (m) => { log.push(m); console.log(m); };
const BASE = process.env.BASE || 'http://localhost:8000';
const EMAIL = process.env.EMAIL || 'dikshant.b@ciscientists.com';
const PASS = process.env.PASS || 'PharmaPulse#Admin1';

const browser = await chromium.launch({ headless: process.env.HEADED ? false : true });
const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
page.on('pageerror', (e) => note('PAGEERROR: ' + e.message));
page.on('console', (m) => { if (m.type() === 'error') note('CONSOLE.ERR: ' + m.text().slice(0, 160)); });
const shot = async (n) => { await page.screenshot({ path: `${OUT}/${n}.png`, fullPage: true }); note('shot ' + n); };

try {
  await page.goto(BASE, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await page.locator('input[type=email]').fill(EMAIL, { timeout: 20000 });
  await page.locator('input[type=password]').fill(PASS);
  await Promise.all([
    page.waitForResponse((r) => r.url().includes('/auth/login'), { timeout: 30000 }).catch(() => null),
    page.getByRole('button', { name: /^Sign in$/ }).click(),
  ]);
  await page.waitForTimeout(2000);

  await page.getByRole('button', { name: /^Workflow$/ }).click({ timeout: 10000 });
  await page.waitForTimeout(1200);
  await page.getByRole('button', { name: /New workflow/i }).click({ timeout: 8000 });
  await page.waitForTimeout(600);

  await page.locator('input[placeholder*="MASH weekly digest"]').fill('EVT UI test');
  await page.getByText(/Real-time \(when a matching item appears\)/i).click({ timeout: 5000 });
  const noteVisible = await page.getByText(/Fires the moment/i).isVisible().catch(() => false);
  const scheduleHidden = !(await page.getByText(/Schedule \(UTC\)/i).isVisible().catch(() => false));
  note('event note visible: ' + noteVisible + ' | schedule hidden: ' + scheduleHidden);
  await shot('evt-01-form');

  const [resp] = await Promise.all([
    page.waitForResponse((r) => r.url().endsWith('/workflows') && r.request().method() === 'POST', { timeout: 15000 }).catch(() => null),
    page.getByRole('button', { name: /Create workflow/i }).click({ timeout: 8000 }),
  ]);
  await page.waitForTimeout(1500);
  const realtime = await page.getByText(/Real-time · on match/i).first().isVisible().catch(() => false);
  note('created workflow shows "Real-time · on match": ' + realtime + ' | POST ' + (resp ? resp.status() : 'n/a'));
  await shot('evt-02-created');

  note(`RESULT: note=${noteVisible} scheduleHidden=${scheduleHidden} created=${realtime}`);
} catch (e) {
  note('FATAL: ' + e.message);
  await shot('evt-99-fatal');
} finally {
  fs.writeFileSync(`${OUT}/event-workflow-log.txt`, log.join('\n'));
  await browser.close();
}
