// API + UI test for P1 — base-rate priors / the reference class.
// Verifies: the literature priors seed; the reference-class endpoint returns a
// grounded, cited base rate with TA conditioning (oncology < MASH at Phase 1) and
// an observed-in-coverage overlay; and the Intelligence → Forecast panel renders
// a real estimate.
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

let tableRows = 0, mash = null, onc = null, estVisible = false, estText = '', fail = false;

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

  // 1. Seed (idempotent) + table is populated with the literature ladder.
  await api.post(`${BASE}/forecast/priors/seed`, { headers: auth });
  const tres = await api.get(`${BASE}/forecast/priors/table`, { headers: auth });
  const table = tres.status() === 200 ? (await tres.json()).priors : [];
  tableRows = table.length;
  const transitions = table.filter((r) => r.kind === 'transition');
  note(`priors table rows=${tableRows} transitions=${transitions.length}`);

  // 2. Reference class for MASH Phase 3 — grounded + cited + observed overlay.
  const mres = await api.get(`${BASE}/forecast/priors?phase=3&indication=MASH`, { headers: auth });
  mash = await mres.json();
  note(`MASH P3: est=${mash.adjusted_estimate.p} next=${mash.next_transition.p} loa=${mash.loa_from_phase.p} `
    + `ta=${mash.ta_benchmark.area} obs_n=${mash.observed_in_coverage.n_trials} cite=${!!mash.loa_from_phase.citation}`);

  // 3. TA conditioning: oncology Phase 1 LOA < MASH Phase 1 LOA.
  const ores = await api.get(`${BASE}/forecast/priors?phase=1&indication=ONCOLOGY`, { headers: auth });
  onc = await ores.json();
  const mres1 = await api.get(`${BASE}/forecast/priors?phase=1&indication=MASH`, { headers: auth });
  const mash1 = await mres1.json();
  note(`Phase-1 LOA — oncology=${onc.adjusted_estimate.p} vs MASH=${mash1.adjusted_estimate.p}`);
  const taConditioningOk = onc.adjusted_estimate.p < mash1.adjusted_estimate.p;

  // 4. UI: Intelligence → Forecast panel renders a real estimate.
  await page.getByRole('button', { name: /^Intelligence$/ }).click({ timeout: 10000 });
  await page.waitForTimeout(600);
  await page.getByRole('button', { name: /^Forecast$/ }).click({ timeout: 10000 });
  await page.waitForResponse((x) => x.url().includes('/forecast/priors?'), { timeout: 20000 }).catch(() => null);
  await page.waitForTimeout(1200);
  estVisible = await page.locator('[data-testid=forecast-estimate]').isVisible().catch(() => false);
  estText = await page.locator('[data-testid=forecast-estimate]').innerText().catch(() => '');
  const observedVisible = await page.locator('[data-testid=forecast-observed]').isVisible().catch(() => false);
  note(`UI estimate visible=${estVisible} text="${estText}" observed=${observedVisible}`);
  await shot('priors-01');

  // switch phase → reloads
  await page.locator('[data-testid=forecast-phase-1]').click().catch(() => {});
  await page.waitForResponse((x) => x.url().includes('/forecast/priors?'), { timeout: 10000 }).catch(() => null);
  await page.waitForTimeout(800);
  await shot('priors-02-phase1');

  const structOk = mash && mash.adjusted_estimate && mash.adjusted_estimate.p > 0 && mash.adjusted_estimate.p < 1
    && mash.next_transition.p > 0 && mash.loa_from_phase.p > 0 && !!mash.loa_from_phase.citation
    && typeof mash.observed_in_coverage.n_trials === 'number';
  fail = !(tableRows >= 17 && transitions.length === 4 && structOk && taConditioningOk
    && estVisible && /%/.test(estText) && observedVisible);
  note(`RESULT: rows=${tableRows} struct=${structOk} taCond=${taConditioningOk} estVisible=${estVisible} => ${fail ? 'FAIL' : 'PASS'}`);
} catch (e) {
  fail = true;
  note('FATAL: ' + e.message);
  await shot('priors-99-fatal');
} finally {
  fs.writeFileSync(`${OUT}/priors-log.txt`, log.join('\n'));
  await browser.close();
  process.exit(fail ? 1 : 0);
}
