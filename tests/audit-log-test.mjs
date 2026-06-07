// API + UI test for the admin action audit log (Plan.txt G101).
import { chromium } from '@playwright/test';
import fs from 'fs';
const OUT = 'tests/shots'; fs.mkdirSync(OUT, { recursive: true });
const log = []; const note = (m) => { log.push(m); console.log(m); };
const BASE = process.env.BASE || 'http://localhost:8001';
const EMAIL = process.env.EMAIL || 'staging-admin@ciscientists.com';
const PASS = process.env.PASS || 'Staging#Admin1';
const KEY = 'AUDITTEST';
const browser = await chromium.launch({ headless: process.env.HEADED ? false : true });
const page = await browser.newPage({ viewport: { width: 1440, height: 950 } });
page.on('pageerror', (e) => note('PAGEERROR: ' + e.message));
const shot = async (n) => { await page.screenshot({ path: `${OUT}/${n}.png`, fullPage: true }); note('shot ' + n); };
let recorded = false, apiStatus = null, fail = false;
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
  const auth = { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' };
  const api = page.context().request;

  // Perform an admin action that should be audited.
  await api.post(`${BASE}/therapy-areas`, { headers: auth, data: { key: KEY, label: 'Audit test' } });

  const r = await api.get(`${BASE}/admin/audit-log?limit=50`, { headers: auth });
  apiStatus = r.status();
  const rows = apiStatus === 200 ? await r.json() : [];
  recorded = rows.some((x) => x.action === 'therapy_area.create' && (x.target || '').includes(KEY));
  note(`audit-log status=${apiStatus} entries=${rows.length} recorded_create=${recorded}`);

  await shot('audit-01');

  // Cleanup (this delete is itself audited).
  await api.delete(`${BASE}/therapy-areas/${KEY}`, { headers: auth }).catch(() => {});

  fail = !(apiStatus === 200 && recorded);
  note(`RESULT: api=${apiStatus} recorded=${recorded} => ${fail ? 'FAIL' : 'PASS'}`);
} catch (e) { fail = true; note('FATAL: ' + e.message); await shot('audit-99-fatal'); }
finally { fs.writeFileSync(`${OUT}/audit-log-log.txt`, log.join('\n')); await browser.close(); process.exit(fail ? 1 : 0); }
