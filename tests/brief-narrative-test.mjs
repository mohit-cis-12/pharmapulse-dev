// API + UI test for the autonomous morning-brief narrative (Plan.txt F82).
import { chromium } from '@playwright/test';
import fs from 'fs';
const OUT = 'tests/shots'; fs.mkdirSync(OUT, { recursive: true });
const log = []; const note = (m) => { log.push(m); console.log(m); };
const BASE = process.env.BASE || 'http://localhost:8001';
const EMAIL = process.env.EMAIL || 'staging-admin@ciscientists.com';
const PASS = process.env.PASS || 'Staging#Admin1';
const browser = await chromium.launch({ headless: process.env.HEADED ? false : true });
const page = await browser.newPage({ viewport: { width: 1440, height: 950 } });
page.on('pageerror', (e) => note('PAGEERROR: ' + e.message));
const shot = async (n) => { await page.screenshot({ path: `${OUT}/${n}.png`, fullPage: true }); note('shot ' + n); };
let apiStatus = null, hasText = false, items = -1, card = false, fail = false;
try {
  await page.goto(BASE, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await page.locator('input[type=email]').fill(EMAIL, { timeout: 20000 });
  await page.locator('input[type=password]').fill(PASS);
  await Promise.all([
    page.waitForResponse((r) => r.url().includes('/auth/login'), { timeout: 30000 }).catch(() => null),
    page.getByRole('button', { name: /^Sign in$/ }).click(),
  ]);
  await page.waitForTimeout(1500);
  const token = await page.evaluate(() => localStorage.getItem('pharma_ci_token'));
  const r = await page.context().request.get(`${BASE}/me/brief/narrative`, { headers: { Authorization: `Bearer ${token}` } });
  apiStatus = r.status();
  const body = apiStatus === 200 ? await r.json() : {};
  hasText = (body.narrative || '').length > 20;
  items = body.item_count ?? -1;
  note(`narrative status=${apiStatus} item_count=${items} chars=${(body.narrative || '').length} model=${body.model}`);

  await page.getByRole('button', { name: /^Brief$/ }).click({ timeout: 10000 }).catch(() => {});
  await page.waitForResponse((x) => x.url().includes('/me/brief/narrative'), { timeout: 60000 }).catch(() => null);
  await page.waitForTimeout(1500);
  card = await page.getByRole('heading', { name: /^The brief$/i }).isVisible().catch(() => false);
  note('brief narrative card visible: ' + card);
  await shot('brief-narrative-01');

  fail = !(apiStatus === 200 && hasText && card);
  note(`RESULT: api=${apiStatus} text=${hasText} items=${items} card=${card} => ${fail ? 'FAIL' : 'PASS'}`);
} catch (e) { fail = true; note('FATAL: ' + e.message); await shot('brief-narrative-99-fatal'); }
finally { fs.writeFileSync(`${OUT}/brief-narrative-log.txt`, log.join('\n')); await browser.close(); process.exit(fail ? 1 : 0); }
