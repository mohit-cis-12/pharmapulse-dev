// Slices 4.1+4.4 test — Multi-registry refs + PQL + command palette.
// API: PQL compiles+runs (trials/investigators), helpful 422s, /pql/help;
//      registry sync degrades gracefully; /trials/{nct}/registries serves
//      linked refs; summary shape.
// UI:  Ctrl+K palette TRIAL <nct> jump; PQL bar reseeds the screener;
//      Registries card on the trial page.
import { chromium } from '@playwright/test';
import { execSync } from 'child_process';
import fs from 'fs';

const OUT = 'tests/shots';
fs.mkdirSync(OUT, { recursive: true });
const log = [];
const note = (m) => { log.push(m); console.log(m); };
const BASE = process.env.BASE || 'http://localhost:8001';
const EMAIL = process.env.EMAIL || 'dikshant.b@ciscientists.com';
const PASS = process.env.PASS || 'bhatia@770B2';
const DOCKER = process.env.DOCKER || 'C:\\Program Files\\Docker\\Docker\\resources\\bin\\docker.exe';
const PG = 'pharmaci_staging-postgres-1';
const psql = (sql) => execSync(`"${DOCKER}" exec ${PG} psql -U postgres -d pharma_ci -t -A -c "${sql.replace(/"/g, '\\"')}"`, { encoding: 'utf8' }).trim();

let fails = 0;
const check = (cond, msg) => { note(`${cond ? 'PASS' : 'FAIL'}: ${msg}`); if (!cond) fails++; };

const browser = await chromium.launch({ headless: process.env.HEADED ? false : true });
const page = await browser.newPage({ viewport: { width: 1440, height: 950 } });
page.on('pageerror', (e) => note('PAGEERROR: ' + e.message));

let probeNct = null;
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

  // ---- PQL: three canonical queries ----
  const q1 = await (await req.post(`${BASE}/pql`, { headers: hdr, data: { q: 'trials phase>=2 and indication=MASH and status=RECRUITING sort primary_completion_date asc' } })).json();
  check(q1.result && q1.result.rows.length > 0 && q1.result.rows.every((r) => r.phase_rank >= 2 && r.indication === 'MASH' && r.status === 'RECRUITING'), `PQL trial query honored (${q1.result && q1.result.rows.length} rows)`);
  const q2 = await (await req.post(`${BASE}/pql`, { headers: hdr, data: { q: 'investigators indication in [MASH] and trial_count>=3 sort centrality desc' } })).json();
  check(q2.request.entity_type === 'investigator' && Array.isArray(q2.result.rows), `PQL investigator query (${q2.result.rows.length} rows)`);
  const q3 = await (await req.post(`${BASE}/pql`, { headers: hdr, data: { q: 'phase>=3 and moa_class~GLP' } })).json();
  check(q3.result.rows.every((r) => r.phase_rank >= 3 && /glp/i.test(r.moa_class || '')), `PQL default-entity contains query (${q3.result.rows.length} rows)`);
  // helpful 422
  const bad = await req.post(`${BASE}/pql`, { headers: hdr, data: { q: 'trials phse>=2' } });
  check(bad.status() === 422, `bad field 422 (${bad.status()})`);
  const badBody = await bad.json();
  const badMsg = JSON.stringify(badBody);
  check(/phse/.test(badMsg) && /nct_id|phase/.test(badMsg), 'error names the bad field + lists valid ones');
  const help = await (await req.get(`${BASE}/pql/help`, { headers: hdr })).json();
  check(help.entities && help.grammar && Array.isArray(help.examples), 'pql help payload');

  // ---- registries: sync degrades gracefully + refs serve ----
  const sync = await req.post(`${BASE}/registries/sync`, { headers: hdr, timeout: 300000 });
  check(sync.status() === 200, `registries sync 200 (${sync.status()})`);
  const syncBody = await sync.json();
  note(`registry sync: ${JSON.stringify(syncBody).slice(0, 200)}`);
  const summary = await (await req.get(`${BASE}/registries/summary`, { headers: hdr })).json();
  check(summary.by_registry && 'ctis' in summary.by_registry && 'ictrp' in summary.by_registry, 'summary covers both registries');

  // forge a linked ref for a real trial to test the serving path deterministically
  const screen = await (await req.post(`${BASE}/screen`, { headers: hdr, data: { entity_type: 'trial', filter: null, sort: [], limit: 1, offset: 0, facets: [] } })).json();
  probeNct = screen.rows[0].nct_id;
  psql(`DELETE FROM trial_registry_refs WHERE registry_id='TEST-CTIS-0001'`);
  psql(`INSERT INTO trial_registry_refs (id, registry, registry_id, nct_id, title, status, sponsor, indication, raw, linked, fetched_at) VALUES (gen_random_uuid(), 'ctis', 'TEST-CTIS-0001', '${probeNct}', 'EU mirror of ${probeNct}', 'Ongoing', 'Test Sponsor BV', 'MASH', '{}'::jsonb, true, now())`);
  const refs = await (await req.get(`${BASE}/trials/${probeNct}/registries`, { headers: hdr })).json();
  const ref = refs.find((r) => r.registry_id === 'TEST-CTIS-0001');
  check(!!ref && /ctis-public/.test(ref.url), `linked ref served with CTIS url (${ref && ref.url})`);

  // ---- UI: Ctrl+K palette -> TRIAL <nct> ----
  await page.keyboard.press('Control+k');
  await page.waitForTimeout(800);
  const palette = page.locator('input[placeholder]').last();
  await palette.fill(`TRIAL ${probeNct}`);
  await page.waitForTimeout(800);
  await page.keyboard.press('Enter');
  await page.waitForTimeout(2500);
  const trialOpen = await page.getByText(/Status timeline/i).first().isVisible().catch(() => false);
  check(trialOpen, `palette TRIAL ${probeNct} opens the trial page`);
  const regCard = await page.getByText(/Registries/i).first().isVisible().catch(() => false);
  check(regCard, 'Registries card visible on trial page');
  const regRow = await page.getByText('TEST-CTIS-0001').first().isVisible().catch(() => false);
  check(regRow, 'forged CTIS ref row renders');
  await page.screenshot({ path: `${OUT}/s44-trial-registries.png`, fullPage: true });

  // ---- UI: PQL bar on the screener ----
  await page.getByTestId('trial-page-back').click().catch(() => {});
  await page.waitForTimeout(1500);
  const pqlToggle = page.getByRole('button', { name: /PQL/i }).first();
  if (await pqlToggle.isVisible().catch(() => false)) {
    await pqlToggle.click();
    await page.waitForTimeout(500);
    const pqlInput = page.locator('input[placeholder*="phase>=2"]');
    await pqlInput.fill('phase>=3 and status=RECRUITING');
    await pqlInput.press('Enter');
    await page.waitForTimeout(2500);
    const compiled = await page.getByText(/compiled/i).first().isVisible().catch(() => false);
    check(compiled, 'PQL bar compiled caption shown');
  } else { note('NOTE: PQL toggle not visible'); fails++; }
  await page.screenshot({ path: `${OUT}/s44-pql-bar.png`, fullPage: true });
  note('shots s44-*');

  note(`\nRESULT: ${fails === 0 ? 'ALL GREEN' : fails + ' FAILURES'}`);
} catch (e) {
  note('FATAL: ' + e.message);
  await page.screenshot({ path: `${OUT}/s44-fatal.png`, fullPage: true }).catch(() => {});
  fails++;
} finally {
  try { psql(`DELETE FROM trial_registry_refs WHERE registry_id='TEST-CTIS-0001'`); } catch { /* */ }
  fs.writeFileSync(`${OUT}/pql-registries-log.txt`, log.join('\n'));
  await browser.close();
  process.exit(fails === 0 ? 0 : 1);
}
