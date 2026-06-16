// Slice 2.3 test — Indication ontology DAG (P070-S001).
// API: normalize synonyms -> canonical terms; multi-parent DAG traversal
//      (MASH under Cardiometabolic AND Liver disease); descendants roll-up;
//      seed idempotency (second run inserts nothing).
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

let fails = 0;
const check = (cond, msg) => { note(`${cond ? 'PASS' : 'FAIL'}: ${msg}`); if (!cond) fails++; };

const browser = await chromium.launch({ headless: true });
const page = await browser.newPage();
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
  const normalize = async (text, dimension) =>
    req.post(`${BASE}/ontology/normalize`, { headers: hdr, data: { text, dimension } });

  // ---- synonym normalization ----
  const nash = await normalize('NASH', 'indication');
  check(nash.status() === 200, 'NASH normalizes (200)');
  const nashBody = await nash.json();
  check(nashBody.canonical_label === 'MASH', `NASH -> MASH (got ${nashBody.canonical_label})`);
  const nafld = await (await normalize('NAFLD', 'indication')).json();
  check(nafld.canonical_label === 'MASLD', `NAFLD -> MASLD (got ${nafld.canonical_label})`);
  // alcoholic hepatitis: after the full real-MONDO ingest this is its OWN disease term (a subtype),
  // not just an ALD synonym — but it must still ROLL UP to ALD via the DAG (that is what associates
  // its content with the ALD indication). Verify the rollup, which is the property that matters.
  const ah = await (await normalize('alcoholic hepatitis', 'indication')).json();
  check(!!ah.term_id, `alcoholic hepatitis resolves to a term (got ${ah.canonical_label})`);
  const ahAnc = await (await req.get(`${BASE}/ontology/terms/${ah.term_id}/ancestors`, { headers: hdr })).json();
  const rollsToAld = Array.isArray(ahAnc) && ahAnc.some((a) => /alcoholic liver disease|^ALD$/i.test(a.canonical_label));
  check(rollsToAld, `alcoholic hepatitis rolls up to ALD via the DAG (anc: ${(ahAnc || []).map((a) => a.canonical_label).slice(0, 3).join(', ')})`);
  const t2dm = await (await normalize('T2DM', 'indication')).json();
  check(t2dm.canonical_label === 'T2D', `T2DM -> T2D (got ${t2dm.canonical_label})`);
  const miss = await normalize('flurbergastis', 'indication');
  check(miss.status() === 404, `unknown term 404 (got ${miss.status()})`);

  // ---- MoA dimension (seeded from live moa_class values) ----
  const glp1 = await normalize('GLP-1 receptor agonist', 'moa');
  if (glp1.status() === 200) {
    const g = await glp1.json();
    check(/incretin/i.test(g.canonical_label), `GLP-1 RA -> incretin class (got ${g.canonical_label})`);
  } else note('NOTE: moa dimension empty (no landscape sync yet?) — skipped');

  // ---- DAG: MASH multi-parent + descendants roll-up ----
  const terms = await (await req.get(`${BASE}/ontology/terms?dimension=indication&q=mash`, { headers: hdr })).json();
  const mash = terms.find((t) => t.canonical_label === 'MASH');
  check(!!mash, 'MASH term listed');
  const anc = await (await req.get(`${BASE}/ontology/terms/${mash.id}/ancestors`, { headers: hdr })).json();
  const ancLabels = anc.map((t) => t.canonical_label);
  check(ancLabels.includes('Cardiometabolic') && ancLabels.includes('Liver disease'), `MASH has BOTH parents (got ${ancLabels})`);
  const cardio = (await (await req.get(`${BASE}/ontology/terms?dimension=indication&q=cardiometabolic`, { headers: hdr })).json()).find((t) => t.canonical_label === 'Cardiometabolic');
  const desc = await (await req.get(`${BASE}/ontology/terms/${cardio.id}/descendants`, { headers: hdr })).json();
  const descLabels = desc.map((t) => t.canonical_label);
  check(['MASH', 'MASLD', 'Obesity', 'T2D'].every((l) => descLabels.includes(l)), `Cardiometabolic rolls up to ${descLabels}`);

  // ---- seed idempotency ----
  const run = execSync(`"${DOCKER}" exec pharmaci_staging-api-1 python scripts/seed_ontology.py`, { encoding: 'utf8', timeout: 120000 });
  note(`re-seed: ${run.trim().split('\n').pop()}`);
  const zeroInserts = /(\b0 (new )?(terms?|inserts?|rows?)|inserted 0|added 0|0 inserted)/i.test(run);
  check(zeroInserts, 'second seed run inserts nothing (idempotent)');

  note(`\nRESULT: ${fails === 0 ? 'ALL GREEN' : fails + ' FAILURES'}`);
} catch (e) {
  note('FATAL: ' + e.message);
  fails++;
} finally {
  fs.writeFileSync(`${OUT}/ontology-log.txt`, log.join('\n'));
  await browser.close();
  process.exit(fails === 0 ? 0 : 1);
}
