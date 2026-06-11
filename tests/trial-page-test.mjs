// Slice 1.2 test — Trial function page + change-diff widget (P026-S001/S016).
// API: GET /trials/{nct} composition shape, 404 on unknown.
// UI:  Trials screener row click -> trial page (header, timeline, diff widget,
//      outcomes, sites) -> back returns to the screener.
import { chromium } from '@playwright/test';
import fs from 'fs';

const OUT = 'tests/shots';
fs.mkdirSync(OUT, { recursive: true });
const log = [];
const note = (m) => { log.push(m); console.log(m); };
const BASE = process.env.BASE || 'http://localhost:8001';
const EMAIL = process.env.EMAIL || 'staging-admin@ciscientists.com';
const PASS = process.env.PASS || 'change-me-staging';

let fails = 0;
const check = (cond, msg) => { note(`${cond ? 'PASS' : 'FAIL'}: ${msg}`); if (!cond) fails++; };

const browser = await chromium.launch({ headless: process.env.HEADED ? false : true });
const page = await browser.newPage({ viewport: { width: 1440, height: 950 } });
page.on('pageerror', (e) => note('PAGEERROR: ' + e.message));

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

  // ---- pick a trial via the screening engine ----
  const screen = await (await req.post(`${BASE}/screen`, { headers: hdr, data: { entity_type: 'trial', filter: null, sort: [], limit: 5, offset: 0, facets: [] } })).json();
  check(screen.rows.length > 0, 'screen returns candidate trials');
  const nct = screen.rows[0].nct_id;
  note(`using trial ${nct}`);

  // seed some change history on demand (idempotent; tolerate CT.gov hiccups)
  const det = await req.post(`${BASE}/trials/${nct}/detect-changes`, { headers: hdr, timeout: 60000 }).catch(() => null);
  note(`detect-changes status: ${det ? det.status() : 'skipped'}`);

  // ---- API: composition endpoint ----
  const tp = await (await req.get(`${BASE}/trials/${nct}`, { headers: hdr })).json();
  check(tp.trial && tp.trial.nct_id === nct, 'trial payload has matching nct_id');
  check(typeof tp.trial.title === 'string' || tp.trial.title === null, 'trial.title present (or null)');
  check(Array.isArray(tp.status_history), `status_history is an array (${tp.status_history.length})`);
  if (tp.status_history.length > 1) {
    const ts = tp.status_history.map((s) => s.recorded_at).filter(Boolean);
    let asc = true;
    for (let k = 1; k < ts.length; k++) if (new Date(ts[k]) < new Date(ts[k - 1])) asc = false;
    check(asc, 'status_history oldest-first');
  }
  check(Array.isArray(tp.investigators), `investigators is an array (${tp.investigators.length})`);
  check(tp.changes_summary && typeof tp.changes_summary.total === 'number' && typeof tp.changes_summary.material === 'number', `changes_summary present (total=${tp.changes_summary.total}, material=${tp.changes_summary.material})`);
  check(tp.latest_version === null || typeof tp.latest_version.version_no === 'number', 'latest_version null or well-formed');

  // ---- API: 404 unknown ----
  const missing = await req.get(`${BASE}/trials/NCT00000000`, { headers: hdr });
  check(missing.status() === 404, `unknown trial returns 404 (got ${missing.status()})`);

  // ---- UI: screener row -> trial page ----
  await page.getByRole('button', { name: /^Intelligence$/ }).click();
  await page.waitForTimeout(1200);
  await page.getByRole('button', { name: /^Trials$/ }).click();
  await page.waitForTimeout(2500);
  const firstRow = page.locator('tbody tr').first();
  check(await firstRow.isVisible().catch(() => false), 'screener grid has rows');
  await firstRow.click();
  await page.waitForTimeout(2000);
  const backBtn = await page.getByText(/Trials/, { exact: false }).first().isVisible().catch(() => false);
  check(backBtn, 'trial page opened (back control visible)');
  const timeline = await page.getByText(/Status timeline/i).first().isVisible().catch(() => false);
  check(timeline, 'Status timeline card visible');
  const diffWidget = await page.getByText(/Trial changes/i).first().isVisible().catch(() => false);
  check(diffWidget, 'Trial changes (diff widget) card visible');
  const outcomes = await page.getByText(/Outcomes & eligibility/i).first().isVisible().catch(() => false);
  check(outcomes, 'Outcomes & eligibility card visible');
  const sites = await page.getByText(/Sites & investigators/i).first().isVisible().catch(() => false);
  check(sites, 'Sites & investigators card visible');
  const materialToggle = await page.getByText(/Material only/i).first().isVisible().catch(() => false);
  check(materialToggle, 'Material-only toggle visible');
  const ctgov = await page.locator('a[href*="clinicaltrials.gov"]').first().isVisible().catch(() => false);
  check(ctgov, 'CT.gov source link present');
  await page.screenshot({ path: `${OUT}/s12-trial-page.png`, fullPage: true });
  note('shot s12-trial-page');

  // ---- UI: back returns to screener ----
  await page.getByTestId('trial-page-back').click();
  await page.waitForTimeout(1500);
  const gridBack = await page.getByText(/Add filter/i).first().isVisible().catch(() => false);
  check(gridBack, 'back returns to the screener grid');

  note(`\nRESULT: ${fails === 0 ? 'ALL GREEN' : fails + ' FAILURES'}`);
} catch (e) {
  note('FATAL: ' + e.message);
  await page.screenshot({ path: `${OUT}/s12-fatal.png`, fullPage: true }).catch(() => {});
  fails++;
} finally {
  fs.writeFileSync(`${OUT}/trial-page-log.txt`, log.join('\n'));
  await browser.close();
  process.exit(fails === 0 ? 0 : 1);
}
