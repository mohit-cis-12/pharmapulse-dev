// So What? CI-director enhancement: an evidence-strength cue (well-grounded /
// moderate / thin) on the brief, so source depth is visible at a glance. FE-only.
import { chromium } from '@playwright/test';
import fs from 'fs';

const OUT = 'tests/shots-staging';
fs.mkdirSync(OUT, { recursive: true });
const log = [];
const note = (m) => { log.push(m); console.log(m); };
const BASE = process.env.BASE || 'http://localhost:8001';
const EMAIL = process.env.EMAIL || 'staging-admin@ciscientists.com';
const PASS = process.env.PASS || 'Staging#Admin1';

const browser = await chromium.launch({ headless: process.env.HEADED ? false : true });
const page = await browser.newPage({ viewport: { width: 1440, height: 950 } });
page.on('pageerror', (e) => note('PAGEERROR: ' + e.message));
const shot = async (n) => { await page.screenshot({ path: `${OUT}/${n}.png`, fullPage: true }); note('shot ' + n); };

let strengthSeen = false, strengthText = '', fail = false;

try {
  await page.goto(BASE, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await page.locator('input[type=email]').fill(EMAIL, { timeout: 20000 });
  await page.locator('input[type=password]').fill(PASS);
  await Promise.all([
    page.waitForResponse((r) => r.url().includes('/auth/login'), { timeout: 30000 }).catch(() => null),
    page.getByRole('button', { name: /^Sign in$/ }).click(),
  ]);
  await page.waitForTimeout(1500);

  await page.getByRole('button', { name: /^Intelligence$/ }).click({ timeout: 10000 });
  await page.waitForTimeout(600);
  await page.getByRole('button', { name: 'So What?' }).click({ timeout: 10000 });
  await page.waitForTimeout(800);

  // Generate the MASH brief (default indication) — one LLM call.
  await page.getByRole('button', { name: /Generate brief/ }).click({ timeout: 10000 });
  await page.waitForSelector('[data-testid=evidence-strength]', { timeout: 90000 }).catch(() => null);

  strengthSeen = await page.locator('[data-testid=evidence-strength]').isVisible().catch(() => false);
  strengthText = (await page.locator('[data-testid=evidence-strength]').textContent().catch(() => '')) || '';
  note(`UI evidence-strength visible=${strengthSeen} text="${strengthText.trim()}"`);
  await shot('sowhat-evidence-01');

  fail = !(strengthSeen && /well-grounded|moderate evidence|thin evidence/.test(strengthText));
  note(`RESULT: strength=${strengthSeen} => ${fail ? 'FAIL' : 'PASS'}`);
} catch (e) {
  fail = true;
  note('FATAL: ' + e.message);
  await shot('sowhat-evidence-99-fatal');
} finally {
  fs.writeFileSync(`${OUT}/sowhat-evidence-log.txt`, log.join('\n'));
  await browser.close();
  process.exit(fail ? 1 : 0);
}
