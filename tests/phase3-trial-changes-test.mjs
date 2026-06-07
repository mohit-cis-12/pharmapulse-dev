// Phase 3 deep test — Trial Change Intelligence.
// API: feed trial-changes, per-trial timeline, asset roll-up, on-demand detect.
// UI:  the Trial changes page renders change cards with so-what + provenance.
// Uses the ALD feed (populated by the CT.gov-history backfill).
import { chromium } from '@playwright/test';
import fs from 'fs';

const OUT = 'tests/shots';
fs.mkdirSync(OUT, { recursive: true });
const log = [];
const note = (m) => { log.push(m); console.log(m); };
const BASE = process.env.BASE || 'http://localhost:8001';
const EMAIL = process.env.EMAIL || 'staging-admin@ciscientists.com';
const PASS = process.env.PASS || 'bhatia@770B2';
const FEED = 'ALD';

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
  const hdr = { Authorization: `Bearer ${token}` };

  // ---- API: feed trial-changes ----
  const all = await (await req.get(`${BASE}/feed/${FEED}/trial-changes?min_materiality=0`, { headers: hdr })).json();
  check(all.length > 0, `feed trial-changes returns rows (${all.length})`);
  const wellFormed = all.every((c) => c.field && typeof c.materiality === 'number');
  check(wellFormed, 'every change has field + materiality');
  const haveSoWhat = all.filter((c) => c.so_what).length;
  check(haveSoWhat === all.length, `every change has a so-what (${haveSoWhat}/${all.length})`);
  const haveProvenance = all.filter((c) => c.version_to != null).length;
  check(haveProvenance === all.length, 'every change has version provenance');

  // ---- materiality filter monotonic ----
  const hi = await (await req.get(`${BASE}/feed/${FEED}/trial-changes?min_materiality=75`, { headers: hdr })).json();
  check(hi.length <= all.length && hi.every((c) => c.materiality >= 75), `min_materiality=75 filters (${hi.length} <= ${all.length})`);

  // ---- terminations detected + graded high ----
  const terms = all.filter((c) => c.field === 'status' && ['TERMINATED', 'WITHDRAWN', 'SUSPENDED'].includes((c.new_value || '').toUpperCase()));
  check(terms.length > 0, `detected ${terms.length} terminations/withdrawals`);
  check(terms.every((c) => c.materiality >= 90), 'terminations graded high materiality (>=90)');

  // ---- per-trial timeline ----
  const nct = terms[0]?.nct_id || all[0].nct_id;
  const timeline = await (await req.get(`${BASE}/trials/${nct}/changes`, { headers: hdr })).json();
  check(timeline.length >= 1, `trial ${nct} timeline (${timeline.length} changes)`);
  // dates descending
  const dts = timeline.map((c) => c.version_to_date).filter(Boolean);
  let desc = true;
  for (let k = 1; k < dts.length; k++) if (new Date(dts[k]) > new Date(dts[k - 1])) desc = false;
  check(desc, 'timeline ordered newest-first');

  // ---- asset roll-up ----
  const withAsset = all.find((c) => c.asset);
  if (withAsset) {
    const roll = await (await req.get(`${BASE}/assets/${encodeURIComponent(withAsset.asset)}/trial-activity`, { headers: hdr })).json();
    check(roll.total_changes > 0, `asset roll-up for "${withAsset.asset}" (${roll.total_changes} changes, ${roll.terminations} terminations, ${roll.slips} slips)`);
    check(typeof roll.by_field === 'object', 'roll-up has by_field breakdown');
  } else {
    note('NOTE: no asset-tagged change to roll up (skipping asset roll-up assert)');
  }

  // ---- on-demand detect endpoint ----
  const det = await req.post(`${BASE}/trials/${nct}/detect-changes?indication=${FEED}`, { headers: hdr });
  check(det.status() === 200, `on-demand detect-changes returns 200 (idempotent re-run)`);

  // ---- UI: Trial changes page renders ----
  await page.getByRole('button', { name: /^News$/ }).click().catch(() => {});
  await page.waitForTimeout(700);
  await page.getByText(/ALD Intelligence/i).first().click().catch(() => {});
  await page.waitForTimeout(1500);
  await page.getByRole('button', { name: /Feed settings/i }).click();
  await page.getByText('Trial changes', { exact: true }).click();
  await page.waitForTimeout(1500);
  const heading = await page.getByText(/Trial changes — ALD/i).first().isVisible().catch(() => false);
  check(heading, 'Trial changes page opens');
  const soWhatVisible = await page.getByText(/So what:/i).first().isVisible().catch(() => false);
  check(soWhatVisible, 'change cards show a so-what');
  const provenanceVisible = await page.getByText(/Compared CT\.gov v/i).first().isVisible().catch(() => false);
  check(provenanceVisible, 'change cards show version provenance');
  await page.screenshot({ path: `${OUT}/p3-trial-changes.png`, fullPage: true });
  note('shot p3-trial-changes');

  note(`\nRESULT: ${fails === 0 ? 'ALL GREEN' : fails + ' FAILURES'}`);
} catch (e) {
  note('FATAL: ' + e.message);
  await page.screenshot({ path: `${OUT}/p3-fatal.png`, fullPage: true }).catch(() => {});
  fails++;
} finally {
  fs.writeFileSync(`${OUT}/phase3-log.txt`, log.join('\n'));
  await browser.close();
  process.exit(fails === 0 ? 0 : 1);
}
