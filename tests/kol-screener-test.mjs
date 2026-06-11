// Slice 3.4 test — Investigator/KOL screener + page (P020/P027/P074).
// API: investigator entity in the screening engine (schema, filters incl.
//      ARRAY indication membership, sorting, facets); /investigators/{name}
//      page composition; refresh idempotency.
// UI:  KOLs tab grid -> row click -> investigator page -> back.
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

  // ---- refresh projection (idempotent) ----
  const r1 = await (await req.post(`${BASE}/investigators/refresh`, { headers: hdr, timeout: 120000 })).json();
  const r2 = await (await req.post(`${BASE}/investigators/refresh`, { headers: hdr, timeout: 120000 })).json();
  check(r1.profiles > 0 && r1.profiles === r2.profiles, `refresh idempotent (${r1.profiles} profiles)`);

  // ---- schema ----
  const schema = await (await req.get(`${BASE}/screen/schema/investigator`, { headers: hdr })).json();
  const byName = Object.fromEntries(schema.fields.map((f) => [f.name, f]));
  check(!!byName.trial_count && byName.trial_count.sortable, 'trial_count sortable');
  check(!!byName.indication, 'indication field present');

  // ---- screen: unfiltered + sorted ----
  const all = await (await req.post(`${BASE}/screen`, { headers: hdr, data: { entity_type: 'investigator', filter: null, sort: [{ field: 'trial_count', dir: 'desc' }], limit: 50, offset: 0, facets: ['max_phase'] } })).json();
  check(all.total > 0 && all.rows.length > 0, `investigator screen rows (total=${all.total})`);
  const tc = all.rows.map((r) => r.trial_count);
  let desc = true;
  for (let k = 1; k < tc.length; k++) if (tc[k] > tc[k - 1]) desc = false;
  check(desc, 'sorted by trial_count desc');
  check(Array.isArray(all.facets.max_phase), 'max_phase facet present');

  // ---- ARRAY membership filter: indication in [MASH] ----
  const mash = await (await req.post(`${BASE}/screen`, { headers: hdr, data: { entity_type: 'investigator', filter: { op: 'and', children: [{ field: 'indication', op: 'in', value: ['MASH'] }] }, sort: [], limit: 50, offset: 0, facets: [] } })).json();
  check(mash.rows.length > 0 && mash.rows.every((r) => (r.indications || []).includes('MASH')), `indication-in-MASH honored (${mash.rows.length} rows)`);

  // ---- investigator page composition ----
  const probe = all.rows.find((r) => r.trial_count >= 2) || all.rows[0];
  const pageData = await (await req.get(`${BASE}/investigators/${encodeURIComponent(probe.name)}`, { headers: hdr })).json();
  check(pageData.profile && pageData.profile.trial_count === probe.trial_count, `page profile matches grid (${probe.name})`);
  check(Array.isArray(pageData.trials) && pageData.trials.length > 0, `trials led listed (${pageData.trials.length})`);
  check(Array.isArray(pageData.co_investigators), `co-investigators array (${pageData.co_investigators.length})`);
  const miss = await req.get(`${BASE}/investigators/zz-nonexistent-person`, { headers: hdr });
  check(miss.status() === 404, `unknown investigator 404 (${miss.status()})`);

  // ---- UI: KOLs tab -> page -> back ----
  await page.getByRole('button', { name: /^Intelligence$/ }).click();
  await page.waitForTimeout(1200);
  await page.getByRole('button', { name: /^KOLs$/ }).click();
  await page.waitForTimeout(2500);
  const heading = await page.getByText(/KOL screener/i).first().isVisible().catch(() => false);
  check(heading, 'KOL screener opens');
  const firstRow = page.locator('tbody tr').first();
  check(await firstRow.isVisible().catch(() => false), 'grid has rows');
  await firstRow.click();
  await page.waitForTimeout(2000);
  const trialsLed = await page.getByText(/Trials led/i).first().isVisible().catch(() => false);
  check(trialsLed, 'investigator page opens (Trials led card)');
  const coInv = await page.getByText(/Co-investigators/i).first().isVisible().catch(() => false);
  check(coInv, 'Co-investigators card visible');
  await page.screenshot({ path: `${OUT}/s34-investigator.png`, fullPage: true });
  note('shot s34-investigator');

  note(`\nRESULT: ${fails === 0 ? 'ALL GREEN' : fails + ' FAILURES'}`);
} catch (e) {
  note('FATAL: ' + e.message);
  await page.screenshot({ path: `${OUT}/s34-fatal.png`, fullPage: true }).catch(() => {});
  fails++;
} finally {
  fs.writeFileSync(`${OUT}/kol-screener-log.txt`, log.join('\n'));
  await browser.close();
  process.exit(fails === 0 ? 0 : 1);
}
