// API + UI test for KOL / investigator intelligence (Plan.txt F87).
// Requires the landscape to have been synced AFTER the investigators feature
// (so trial_investigators is populated).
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
let apiStatus = null, count = 0, panel = false, fail = false;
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
  const r = await page.context().request.get(`${BASE}/landscape/investigators?indication=MASH`, { headers: { Authorization: `Bearer ${token}` } });
  apiStatus = r.status();
  const body = apiStatus === 200 ? await r.json() : { investigators: [] };
  count = (body.investigators || []).length;
  note(`investigators status=${apiStatus} count=${count} top=${body.investigators?.[0]?.name} (${body.investigators?.[0]?.trial_count})`);
  await page.getByRole('button', { name: /^Intelligence$/ }).click({ timeout: 10000 });
  await page.waitForResponse((x) => x.url().includes('/landscape/investigators'), { timeout: 20000 }).catch(() => null);
  await page.waitForTimeout(1500);
  panel = await page.getByRole('heading', { name: /Key investigators/i }).isVisible().catch(() => false);
  note('KOL panel visible: ' + panel);
  await page.getByRole('heading', { name: /Key investigators/i }).scrollIntoViewIfNeeded().catch(() => {});
  await shot('kol-01');
  fail = !(apiStatus === 200 && count > 0 && panel);
  note(`RESULT: api=${apiStatus} count=${count} panel=${panel} => ${fail ? 'FAIL' : 'PASS'}`);
} catch (e) { fail = true; note('FATAL: ' + e.message); await shot('kol-99-fatal'); }
finally { fs.writeFileSync(`${OUT}/kol-log.txt`, log.join('\n')); await browser.close(); process.exit(fail ? 1 : 0); }
