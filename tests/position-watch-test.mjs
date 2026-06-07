// API + UI test for T3 — position watch + ahead-of-time alerting.
// Verifies: a my-asset's competitive position (rank + competitors); upcoming
// competitor catalysts scored as threats; the scan emits a capped set of threat
// signals that surface in the notification bell; and the Position-watch panel renders.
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

let pos = null, threats = null, scan = null, badgeBefore = 0, badgeAfter = 0, panelVisible = false, fail = false;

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

  await api.put(`${BASE}/me/assets`, { headers: auth, data: { assets: ['survodutide', 'semaglutide'] } });

  pos = await (await api.get(`${BASE}/foresight/position/survodutide`, { headers: auth })).json();
  note(`position: rank=${pos.rank}/${pos.total} ind=${pos.indication} ahead=${pos.ahead_of.length} threats=${pos.threats.length}`);

  threats = await (await api.get(`${BASE}/foresight/threats`, { headers: auth })).json();
  const tCount = Object.values(threats.threats || {}).reduce((s, a) => s + a.length, 0);
  note(`threats: my_assets=${threats.my_assets.length} total=${tCount}`);

  scan = await (await api.post(`${BASE}/foresight/threats/scan`, { headers: auth, data: { assets: ['survodutide'] } })).json();
  // emitted may be 0 on a re-run (dedup is correct) — what matters is the threat
  // alerts are present and surfaced in the bell.
  const notif = await (await api.get(`${BASE}/notifications`, { headers: auth })).json();
  const threatItems = (notif.items || []).filter((i) => (i.title || '').startsWith('Threat to')).length;
  note(`scan emitted=${scan.emitted} (capped); bell threat items=${threatItems} badge=${notif.badge}`);

  // UI: Foresight → Position watch panel renders.
  await page.getByRole('button', { name: /^Intelligence$/ }).click({ timeout: 10000 });
  await page.waitForTimeout(600);
  await page.getByRole('button', { name: /^Foresight$/ }).click({ timeout: 10000 });
  await page.waitForResponse((x) => x.url().includes('/foresight/threats'), { timeout: 20000 }).catch(() => null);
  await page.waitForTimeout(1500);
  panelVisible = await page.locator('[data-testid=position-watch]').isVisible().catch(() => false);
  note(`UI position-watch visible=${panelVisible}`);
  await shot('position-watch-01');

  const posOk = pos && pos.rank != null && pos.total > 0 && Array.isArray(pos.threats);
  const threatsOk = threats && threats.my_assets.length > 0 && tCount > 0;
  // mechanism works (capped) AND threat alerts surface in the bell (dedup-safe)
  const scanOk = scan && typeof scan.emitted === 'number' && scan.emitted <= 5 && threatItems >= 1;
  fail = !(posOk && threatsOk && scanOk && panelVisible);
  note(`RESULT: pos=${posOk} threats=${threatsOk} scan=${scanOk}(${scan.emitted}) panel=${panelVisible} => ${fail ? 'FAIL' : 'PASS'}`);
} catch (e) {
  fail = true;
  note('FATAL: ' + e.message);
  await shot('position-watch-99-fatal');
} finally {
  fs.writeFileSync(`${OUT}/position-watch-log.txt`, log.join('\n'));
  await browser.close();
  process.exit(fail ? 1 : 0);
}
