// Slice 2.4 test — Phase×MoA matrix drill-down + ontology rollup (P028-S010).
// API: /landscape/matrix/cell mirrors matrix cell counts; ?rollup=Cardiometabolic
//      unions descendant indications; unknown rollup 404.
// UI:  clicking a non-zero matrix cell opens the drill panel; "Screen these
//      trials" jumps to the pre-filtered trial screener.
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
  const hdr = { Authorization: `Bearer ${token}` };

  // ---- matrix -> pick a non-zero cell -> drill mirrors the count ----
  const matrix = await (await req.get(`${BASE}/landscape/matrix?indication=MASH`, { headers: hdr })).json();
  check(Array.isArray(matrix.rows) && matrix.rows.length > 0, `matrix has rows (${matrix.rows.length})`);
  let probe = null;
  for (const row of matrix.rows) {
    for (const [phaseLabel, count] of Object.entries(row.cells || {})) {
      if (count > 0) { probe = { moa: row.moa_class, phaseLabel, count }; break; }
    }
    if (probe) break;
  }
  check(!!probe, `found non-zero cell (${probe && probe.moa} / ${probe && probe.phaseLabel} = ${probe && probe.count})`);
  const rankMatch = probe.phaseLabel.match(/(\d)/);
  const phaseRank = rankMatch ? Number(rankMatch[1]) : matrix.phases.indexOf(probe.phaseLabel) + 1;
  const cell = await (await req.get(`${BASE}/landscape/matrix/cell?indication=MASH&moa_class=${encodeURIComponent(probe.moa)}&phase_rank=${phaseRank}`, { headers: hdr })).json();
  check(Array.isArray(cell.assets), 'cell endpoint returns assets');
  check(cell.assets.length === probe.count, `drill asset count matches matrix cell (${cell.assets.length} == ${probe.count})`);
  check(cell.trial_count_total > 0, `cell trial_count_total > 0 (${cell.trial_count_total})`);
  check(cell.assets.every((a) => Array.isArray(a.nct_ids) && a.nct_ids.length > 0), 'every cell asset carries nct_ids');

  // ---- ontology rollup ----
  const roll = await req.get(`${BASE}/landscape/matrix?rollup=Cardiometabolic`, { headers: hdr });
  check(roll.status() === 200, `rollup matrix 200 (${roll.status()})`);
  const rollBody = await roll.json();
  check((rollBody.rollup_indications || []).includes('MASH'), `rollup includes MASH (${rollBody.rollup_indications})`);
  const badRoll = await req.get(`${BASE}/landscape/matrix?rollup=Nonexistia`, { headers: hdr });
  check(badRoll.status() === 404, `unknown rollup 404 (got ${badRoll.status()})`);

  // ---- UI: click a non-zero cell -> drill panel -> screen jump ----
  await page.getByRole('button', { name: /^Intelligence$/ }).click();
  await page.waitForTimeout(2500);
  // matrix cells are buttons now; click the first enabled one inside the matrix table
  const cellBtn = page.locator('table button').first();
  check(await cellBtn.isVisible().catch(() => false), 'matrix has clickable cells');
  await cellBtn.click();
  await page.waitForTimeout(1500);
  const panelHeader = await page.getByText(/Phase \d+ ·/).first().isVisible().catch(() => false);
  check(panelHeader, 'drill panel header visible');
  await page.screenshot({ path: `${OUT}/s24-matrix-drill.png`, fullPage: true });
  const screenBtn = page.getByText(/Screen these trials/i).first();
  if (await screenBtn.isVisible().catch(() => false)) {
    await screenBtn.click();
    await page.waitForTimeout(2000);
    const screenerOpen = await page.getByText(/Trial screener/i).first().isVisible().catch(() => false);
    check(screenerOpen, 'jump lands on the trial screener');
    const moaChip = await page.getByText(/moa_class|MoA/i).first().isVisible().catch(() => false);
    check(moaChip, 'pre-filter chip visible on screener');
    await page.screenshot({ path: `${OUT}/s24-prefiltered-screener.png`, fullPage: true });
  } else {
    note('NOTE: Screen-these-trials button not visible (empty cell?)');
    fails++;
  }
  note('shots s24-*');

  note(`\nRESULT: ${fails === 0 ? 'ALL GREEN' : fails + ' FAILURES'}`);
} catch (e) {
  note('FATAL: ' + e.message);
  await page.screenshot({ path: `${OUT}/s24-fatal.png`, fullPage: true }).catch(() => {});
  fails++;
} finally {
  fs.writeFileSync(`${OUT}/matrix-cell-log.txt`, log.join('\n'));
  await browser.close();
  process.exit(fails === 0 ? 0 : 1);
}
