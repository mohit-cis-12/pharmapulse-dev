// Slice 3.3 test — Catalyst impact + position-watch threat (P037/P042).
// API: recompute-impact scores upcoming catalysts (magnitude/severity/read-
//      through); /position-watch ranks rival catalysts against My Assets.
// UI:  Position-watch card on the catalyst calendar; impact chips on rows.
import { chromium } from '@playwright/test';
import fs from 'fs';

const OUT = 'tests/shots';
fs.mkdirSync(OUT, { recursive: true });
const log = [];
const note = (m) => { log.push(m); console.log(m); };
const BASE = process.env.BASE || 'http://localhost:8001';
const EMAIL = process.env.EMAIL || 'dikshant.b@ciscientists.com';
const PASS = process.env.PASS || 'bhatia@770B2';

let fails = 0;
const check = (cond, msg) => { note(`${cond ? 'PASS' : 'FAIL'}: ${msg}`); if (!cond) fails++; };

const browser = await chromium.launch({ headless: process.env.HEADED ? false : true });
const page = await browser.newPage({ viewport: { width: 1440, height: 950 } });
page.on('pageerror', (e) => note('PAGEERROR: ' + e.message));

let prevAssets = null;
try {
  await page.goto(BASE, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await page.locator('input[type=email]').fill(EMAIL, { timeout: 20000 });
  await page.locator('input[type=password]').fill(PASS);
  await page.getByRole('button', { name: /^Sign in$/ }).click();
  let token = null;
  for (let i = 0; i < 20 && !token; i++) {
    await page.waitForTimeout(500);
    token = await page.evaluate(() => localStorage.getItem('pharma_ci_token'));
  }
  check(!!token, 'logged in');
  const req = page.context().request;
  const hdr = { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' };

  // ---- recompute impact ----
  const rc = await req.post(`${BASE}/catalysts/recompute-impact?days_ahead=400`, { headers: hdr, timeout: 120000 });
  check(rc.status() === 200, `recompute-impact 200 (${rc.status()})`);
  const rcBody = await rc.json();
  note(`recompute: ${JSON.stringify(rcBody)}`);

  // ---- catalysts carry impact ----
  const list = await (await req.get(`${BASE}/catalysts?days_ahead=400`, { headers: hdr })).json();
  const items = Array.isArray(list) ? list : (list.catalysts || list.items || []);
  const withImpact = items.filter((c) => c.impact && typeof c.impact.magnitude === 'number');
  check(withImpact.length > 0, `catalysts carry impact (${withImpact.length}/${items.length})`);
  check(withImpact.every((c) => ['high', 'medium', 'low'].includes(c.impact.severity_tier)), 'severity tiers valid');
  check(withImpact.every((c) => c.impact.magnitude >= 0 && c.impact.magnitude <= 100), 'magnitude in [0,100]');
  const withRivals = withImpact.filter((c) => (c.impact.affected_assets || []).length > 0);
  note(`catalysts with read-through: ${withRivals.length}`);
  check(withRivals.every((c) => c.impact.affected_assets.length <= 8), 'read-through capped at 8');

  // ---- position watch against a real portfolio ----
  prevAssets = (await (await req.get(`${BASE}/me/assets`, { headers: hdr })).json()).assets || [];
  await req.put(`${BASE}/me/assets`, { headers: hdr, data: { assets: ['Resmetirom', 'Semaglutide'] } });
  const pw = await (await req.get(`${BASE}/position-watch?days=180`, { headers: hdr })).json();
  check(Array.isArray(pw.my_assets) && pw.my_assets.length === 2, `position-watch echoes my assets (${pw.my_assets})`);
  check(Array.isArray(pw.threats), `threats array (${pw.threats.length})`);
  if (pw.threats.length > 1) {
    let sorted = true;
    for (let k = 1; k < pw.threats.length; k++) if (pw.threats[k].threat_score > pw.threats[k - 1].threat_score) sorted = false;
    check(sorted, 'threats sorted by score desc');
  }
  if (pw.threats.length > 0) {
    const t = pw.threats[0];
    check(t.rival_asset && t.my_asset && t.catalyst && typeof t.threat_score === 'number' && typeof t.days_until === 'number', `threat shape ok (top: ${t.rival_asset} -> ${t.my_asset} @ ${t.threat_score})`);
  } else note('NOTE: zero threats for probe portfolio (acceptable but unusual)');

  // ---- UI: position watch card + impact chips ----
  await page.getByRole('button', { name: /^Intelligence$/ }).click();
  await page.waitForTimeout(1000);
  await page.getByRole('button', { name: /^Catalysts$/ }).click();
  await page.waitForTimeout(2500);
  const pwCard = await page.getByText(/Position watch/i).first().isVisible().catch(() => false);
  check(pwCard, 'Position-watch card visible');
  await page.screenshot({ path: `${OUT}/s33-position-watch.png`, fullPage: true });
  note('shot s33-position-watch');

  note(`\nRESULT: ${fails === 0 ? 'ALL GREEN' : fails + ' FAILURES'}`);
} catch (e) {
  note('FATAL: ' + e.message);
  await page.screenshot({ path: `${OUT}/s33-fatal.png`, fullPage: true }).catch(() => {});
  fails++;
} finally {
  try {
    const token2 = await page.evaluate(() => localStorage.getItem('pharma_ci_token')).catch(() => null);
    if (token2 && prevAssets) {
      await page.context().request.put(`${BASE}/me/assets`, { headers: { Authorization: `Bearer ${token2}`, 'Content-Type': 'application/json' }, data: { assets: prevAssets } }).catch(() => {});
    }
  } catch { /* best effort */ }
  fs.writeFileSync(`${OUT}/catalyst-impact-log.txt`, log.join('\n'));
  await browser.close();
  process.exit(fails === 0 ? 0 : 1);
}
