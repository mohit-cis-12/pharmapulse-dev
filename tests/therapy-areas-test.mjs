// API + UI test for the configurable therapy-area registry (Plan.txt B14).
import { chromium } from '@playwright/test';
import fs from 'fs';

const OUT = 'tests/shots';
fs.mkdirSync(OUT, { recursive: true });
const log = [];
const note = (m) => { log.push(m); console.log(m); };
const BASE = process.env.BASE || 'http://localhost:8001';
const EMAIL = process.env.EMAIL || 'staging-admin@ciscientists.com';
const PASS = process.env.PASS || 'Staging#Admin1';
const KEY = 'TESTTA';

const browser = await chromium.launch({ headless: process.env.HEADED ? false : true });
const page = await browser.newPage({ viewport: { width: 1440, height: 950 } });
page.on('pageerror', (e) => note('PAGEERROR: ' + e.message));
const shot = async (n) => { await page.screenshot({ path: `${OUT}/${n}.png`, fullPage: true }); note('shot ' + n); };

let created = null, listed = false, patched = false, deleted = null, gone = false, managerUi = false, defaultsSeeded = false, fail = false;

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

  // Defaults seeded?
  const l0 = await api.get(`${BASE}/therapy-areas`, { headers: auth });
  const before = l0.status() === 200 ? await l0.json() : [];
  defaultsSeeded = ['MASH', 'AUD', 'ALD'].every((k) => before.some((a) => a.key === k));
  note('defaults seeded (MASH/AUD/ALD): ' + defaultsSeeded);

  // Create.
  const c = await api.post(`${BASE}/therapy-areas`, { headers: auth, data: { key: KEY, label: 'Test TA', ct_gov_query: 'obesity' } });
  created = c.status();
  note('create status: ' + created);

  // List includes it.
  const l = await api.get(`${BASE}/therapy-areas`, { headers: auth });
  listed = (l.status() === 200 ? await l.json() : []).some((a) => a.key === KEY);
  note('listed: ' + listed);

  // Patch (disable).
  const p = await api.patch(`${BASE}/therapy-areas/${KEY}`, { headers: auth, data: { enabled: false } });
  patched = p.status() === 200 && (await p.json()).enabled === false;
  note('patched(disabled): ' + patched);

  // UI: admin manager shows the defaults + our TA.
  await page.getByRole('button', { name: /^Intelligence$/ }).click({ timeout: 10000 });
  await page.waitForTimeout(1200);
  await page.getByRole('button', { name: /Manage therapy areas/i }).click({ timeout: 8000 }).catch(() => {});
  await page.waitForTimeout(800);
  managerUi = await page.getByRole('heading', { name: /Therapy areas/i }).isVisible().catch(() => false);
  note('manager UI visible: ' + managerUi);
  await shot('ta-01-manager');

  // Delete + confirm gone.
  const d = await api.delete(`${BASE}/therapy-areas/${KEY}`, { headers: auth });
  deleted = d.status();
  const l2 = await api.get(`${BASE}/therapy-areas`, { headers: auth });
  gone = !(l2.status() === 200 ? await l2.json() : []).some((a) => a.key === KEY);
  note(`delete status=${deleted} gone=${gone}`);

  fail = !(defaultsSeeded && created === 201 && listed && patched && deleted === 200 && gone && managerUi);
  note(`RESULT: seeded=${defaultsSeeded} create=${created} listed=${listed} patch=${patched} del=${deleted} gone=${gone} ui=${managerUi} => ${fail ? 'FAIL' : 'PASS'}`);
} catch (e) {
  fail = true;
  note('FATAL: ' + e.message);
  await shot('ta-99-fatal');
} finally {
  fs.writeFileSync(`${OUT}/therapy-areas-log.txt`, log.join('\n'));
  await browser.close();
  process.exit(fail ? 1 : 0);
}
