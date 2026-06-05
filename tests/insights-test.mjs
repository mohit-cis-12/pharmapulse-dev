// UI test: Competitors -> Insights tab -> share-of-voice + weekly + breakdowns.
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

  await page.getByRole('button', { name: /^Competitors$/ }).click({ timeout: 10000 });
  await page.waitForTimeout(1200);
  await Promise.all([
    page.waitForResponse((r) => r.url().includes('/analytics/competitive'), { timeout: 20000 }).catch(() => null),
    page.getByRole('button', { name: /Insights/i }).click({ timeout: 8000 }),
  ]);
  await page.waitForTimeout(2000);

  const sov = await page.getByText(/Share of voice/i).isVisible().catch(() => false);
  const weekly = await page.getByText(/Weekly activity/i).isVisible().catch(() => false);
  const evt = await page.getByText(/By event type/i).isVisible().catch(() => false);
  const novo = await page.getByText(/Novo Nordisk/i).first().isVisible().catch(() => false);
  note('Share of voice: ' + sov + ' | Weekly: ' + weekly + ' | By event type: ' + evt + ' | Novo bar: ' + novo);
  await shot('ins-01-insights');

  note(`RESULT: sov=${sov} weekly=${weekly} eventType=${evt} novo=${novo}`);
} catch (e) {
  note('FATAL: ' + e.message);
  await shot('ins-99-fatal');
} finally {
  fs.writeFileSync(`${OUT}/insights-log.txt`, log.join('\n'));
  await browser.close();
}
