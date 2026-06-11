// Slice 1.1 test — Shared screening engine + Trial screener (P017-S001 / P019-S001).
// API: schema endpoint, filtered screens, facets, sorting, validation (422).
// UI:  Intelligence → Trials tab renders the screener grid with status pills.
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

  // ---- API: schema ----
  const schema = await (await req.get(`${BASE}/screen/schema/trial`, { headers: hdr })).json();
  check(schema.entity_type === 'trial' && Array.isArray(schema.fields), 'schema endpoint returns trial fields');
  const byName = Object.fromEntries(schema.fields.map((f) => [f.name, f]));
  check(!!byName.phase && byName.phase.type === 'ordinal' && byName.phase.ops.includes('gte'), 'phase field is ordinal with gte');
  check(!!byName.status && (byName.status.values || []).includes('TERMINATED'), 'status enum includes TERMINATED');
  check(!!byName.indication && (byName.indication.values || []).includes('MASH'), 'indication vocab from therapy_areas includes MASH');

  // ---- API: unfiltered screen returns rows ----
  const all = await (await req.post(`${BASE}/screen`, { headers: hdr, data: { entity_type: 'trial', filter: null, sort: [], limit: 50, offset: 0, facets: ['status', 'phase'] } })).json();
  check(all.total > 0 && all.rows.length > 0, `unfiltered screen returns rows (total=${all.total})`);
  check(all.facets && Array.isArray(all.facets.status) && all.facets.status.length > 0, 'status facet populated');
  check(Array.isArray(all.facets.phase), 'phase facet present');

  // ---- API: phase>=3 AND status in [...] honors predicates ----
  const screened = await (await req.post(`${BASE}/screen`, { headers: hdr, data: {
    entity_type: 'trial',
    filter: { op: 'and', children: [
      { field: 'phase', op: 'gte', value: 3 },
      { field: 'status', op: 'in', value: ['RECRUITING', 'ACTIVE_NOT_RECRUITING'] },
    ] },
    sort: [{ field: 'primary_completion_date', dir: 'asc' }], limit: 100, offset: 0, facets: [],
  } })).json();
  check(screened.rows.length > 0, `phase>=3 recruiting screen returns rows (${screened.rows.length})`);
  check(screened.rows.every((r) => r.phase_rank >= 3), 'every row phase_rank >= 3');
  check(screened.rows.every((r) => ['RECRUITING', 'ACTIVE_NOT_RECRUITING'].includes(r.status)), 'every row status matches the in-filter');
  const dts = screened.rows.map((r) => r.primary_completion_date).filter(Boolean);
  let asc = true;
  for (let k = 1; k < dts.length; k++) if (new Date(dts[k]) < new Date(dts[k - 1])) asc = false;
  check(asc, 'rows sorted by primary_completion_date asc');

  // ---- API: indication eq filter ----
  const mash = await (await req.post(`${BASE}/screen`, { headers: hdr, data: { entity_type: 'trial', filter: { op: 'and', children: [{ field: 'indication', op: 'eq', value: 'MASH' }] }, sort: [], limit: 50, offset: 0, facets: [] } })).json();
  check(mash.rows.length > 0 && mash.rows.every((r) => r.indication === 'MASH'), `indication=MASH filter honored (${mash.rows.length} rows)`);

  // ---- API: sort by enrollment desc ----
  const byEnroll = await (await req.post(`${BASE}/screen`, { headers: hdr, data: { entity_type: 'trial', filter: null, sort: [{ field: 'enrollment', dir: 'desc' }], limit: 50, offset: 0, facets: [] } })).json();
  const ens = byEnroll.rows.map((r) => r.enrollment).filter((e) => e != null);
  let desc = true;
  for (let k = 1; k < ens.length; k++) if (ens[k] > ens[k - 1]) desc = false;
  check(desc && ens.length > 1, 'sort by enrollment desc works (nulls last)');

  // ---- API: validation — unknown field → 422 ----
  const bad = await req.post(`${BASE}/screen`, { headers: hdr, data: { entity_type: 'trial', filter: { op: 'and', children: [{ field: 'no_such_field', op: 'eq', value: 1 }] }, sort: [], limit: 10, offset: 0, facets: [] } });
  check(bad.status() === 422, `unknown field rejected with 422 (got ${bad.status()})`);
  const badOp = await req.post(`${BASE}/screen`, { headers: hdr, data: { entity_type: 'trial', filter: { op: 'and', children: [{ field: 'status', op: 'gte', value: 'X' }] }, sort: [], limit: 10, offset: 0, facets: [] } });
  check(badOp.status() === 422, `disallowed op rejected with 422 (got ${badOp.status()})`);

  // ---- API: pagination ----
  const p1 = await (await req.post(`${BASE}/screen`, { headers: hdr, data: { entity_type: 'trial', filter: null, sort: [], limit: 10, offset: 0, facets: [] } })).json();
  const p2 = await (await req.post(`${BASE}/screen`, { headers: hdr, data: { entity_type: 'trial', filter: null, sort: [], limit: 10, offset: 10, facets: [] } })).json();
  const ids1 = new Set(p1.rows.map((r) => r.nct_id));
  check(p2.rows.length > 0 && p2.rows.every((r) => !ids1.has(r.nct_id)), 'pagination pages do not overlap');

  // ---- UI: Intelligence → Trials tab ----
  await page.getByRole('button', { name: /^Intelligence$/ }).click();
  await page.waitForTimeout(1200);
  await page.getByRole('button', { name: /^Trials$/ }).click();
  await page.waitForTimeout(2000);
  const heading = await page.getByText(/Trial screener/i).first().isVisible().catch(() => false);
  check(heading, 'Trial screener view opens');
  const nctLink = await page.locator('a[href*="clinicaltrials.gov"]').first().isVisible().catch(() => false);
  check(nctLink, 'grid shows NCT links');
  const addFilter = await page.getByText(/Add filter/i).first().isVisible().catch(() => false);
  check(addFilter, 'Add filter control visible');
  const totalText = await page.getByText(/of \d+/).first().isVisible().catch(() => false);
  check(totalText, 'pagination summary visible');
  await page.screenshot({ path: `${OUT}/s11-trial-screener.png`, fullPage: true });
  note('shot s11-trial-screener');

  note(`\nRESULT: ${fails === 0 ? 'ALL GREEN' : fails + ' FAILURES'}`);
} catch (e) {
  note('FATAL: ' + e.message);
  await page.screenshot({ path: `${OUT}/s11-fatal.png`, fullPage: true }).catch(() => {});
  fails++;
} finally {
  fs.writeFileSync(`${OUT}/trial-screener-log.txt`, log.join('\n'));
  await browser.close();
  process.exit(fails === 0 ? 0 : 1);
}
