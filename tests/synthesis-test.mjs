// UI test + grounding regression for the "So What?" synthesis (Plan.txt A1–A4).
//   1. Intelligence -> So What? -> generate a grounded indication brief.
//   2. Competitors -> open a company -> So What? entity brief renders.
//   3. GROUNDING REGRESSION (A4): the Novo Nordisk battlecard must NEVER list
//      Akero's asset/trial (efruxifermin / SYNCHRONY) — asserted at the API.
//
// Defaults target the STAGING stack on :8001 (this is the staging worktree).
import { chromium } from '@playwright/test';
import fs from 'fs';

const OUT = 'tests/shots';
fs.mkdirSync(OUT, { recursive: true });
const log = [];
const note = (m) => { log.push(m); console.log(m); };
// Defaults target the STAGING stack + its seeded admin (override via env for prod).
const BASE = process.env.BASE || 'http://localhost:8001';
const EMAIL = process.env.EMAIL || 'staging-admin@ciscientists.com';
const PASS = process.env.PASS || 'Staging#Admin1';

// Akero's asset + pivotal trial — must never appear in a NOVO battlecard.
const FORBIDDEN = ['efruxifermin', 'synchrony'];

const browser = await chromium.launch({ headless: process.env.HEADED ? false : true });
const page = await browser.newPage({ viewport: { width: 1440, height: 950 } });
page.on('pageerror', (e) => note('PAGEERROR: ' + e.message));
page.on('console', (m) => { if (m.type() === 'error') note('CONSOLE.ERR: ' + m.text().slice(0, 160)); });
const shot = async (n) => { await page.screenshot({ path: `${OUT}/${n}.png`, fullPage: true }); note('shot ' + n); };

let subNav = false, synStatus = null, synText = false;
let entStatus = null, entText = false;
let bcStatus = null, groundingPass = null, synGroundingPass = null;
let fail = false;

try {
  await page.goto(BASE, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await page.locator('input[type=email]').fill(EMAIL, { timeout: 20000 });
  await page.locator('input[type=password]').fill(PASS);
  await Promise.all([
    page.waitForResponse((r) => r.url().includes('/auth/login'), { timeout: 30000 }).catch(() => null),
    page.getByRole('button', { name: /^Sign in$/ }).click(),
  ]);
  await page.waitForTimeout(2000);

  // ── 1. Intelligence -> So What? -> indication brief ────────────────────────
  await page.getByRole('button', { name: /^Intelligence$/ }).click({ timeout: 10000 });
  await page.waitForTimeout(1000);
  subNav = await page.getByRole('button', { name: /So What\?/i }).first().isVisible().catch(() => false);
  note('So What? sub-nav visible: ' + subNav);
  await page.getByRole('button', { name: /So What\?/i }).first().click({ timeout: 8000 });
  await page.waitForTimeout(800);
  // MASH is the default indication; click Generate brief.
  const [synResp] = await Promise.all([
    page.waitForResponse((r) => r.url().includes('/synthesis') && r.request().method() === 'POST', { timeout: 90000 }).catch(() => null),
    page.getByRole('button', { name: /Generate brief/i }).click({ timeout: 8000 }),
  ]);
  synStatus = synResp ? synResp.status() : null;
  note('indication /synthesis POST status: ' + synStatus);
  await page.waitForTimeout(1500);
  synText = await page.getByText(/Key Developments|Implications for Us|Insufficient signal/i).first().isVisible().catch(() => false);
  note('indication brief rendered: ' + synText);
  await shot('syn-01-indication');

  // ── 2. Competitors -> open a company -> So What? entity brief ──────────────
  await page.getByRole('button', { name: /^Competitors$/ }).click({ timeout: 10000 });
  await page.waitForTimeout(1500);
  // Search for Novo (the same entity the grounding check uses) and open it.
  await page.locator('input[placeholder="Search…"]').fill('Novo', { timeout: 8000 }).catch(() => {});
  await page.waitForTimeout(1200);
  const novoCard = page.getByText(/Novo Nordisk/i).first();
  const haveNovo = await novoCard.isVisible().catch(() => false);
  await (haveNovo ? novoCard : page.locator('p.text-sm.font-bold.text-slate-800').first())
    .click({ timeout: 8000 }).catch(() => note('no entity card to open'));
  await page.waitForTimeout(1200);
  const [entResp] = await Promise.all([
    page.waitForResponse((r) => r.url().includes('/synthesis') && r.request().method() === 'POST', { timeout: 90000 }).catch(() => null),
    page.getByRole('button', { name: /So What\?/i }).first().click({ timeout: 8000 }),
  ]);
  entStatus = entResp ? entResp.status() : null;
  note('entity /synthesis POST status: ' + entStatus);
  await page.waitForTimeout(1500);
  entText = await page.getByText(/Key Developments|Implications for Us|Insufficient signal/i).first().isVisible().catch(() => false);
  note('entity brief rendered: ' + entText);
  await shot('syn-02-entity');

  // ── 3. GROUNDING REGRESSION (A4) — at the API, deterministic ───────────────
  const token = await page.evaluate(() => localStorage.getItem('pharma_ci_token'));
  const auth = { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' };
  const req = page.context().request;

  const bc = await req.post(`${BASE}/entities/company/${encodeURIComponent('Novo Nordisk')}/battlecard`, { headers: auth, timeout: 90000 });
  bcStatus = bc.status();
  const bcBody = bcStatus === 200 ? await bc.json() : {};
  const bcMd = (bcBody.markdown || '').toLowerCase();
  const bcHits = FORBIDDEN.filter((w) => bcMd.includes(w));
  groundingPass = bcStatus === 200 && bcHits.length === 0;
  note(`battlecard status=${bcStatus} forbidden_hits=[${bcHits.join(',')}] groundingPass=${groundingPass}`);

  // Same grounding rule on the entity synthesis.
  const sy = await req.post(`${BASE}/synthesis`, {
    headers: auth,
    timeout: 90000,
    data: { scope_type: 'entity', scope_value: 'Novo Nordisk', entity_type: 'company', days: 120 },
  });
  const syBody = sy.status() === 200 ? await sy.json() : {};
  const syMd = (syBody.markdown || '').toLowerCase();
  const syHits = FORBIDDEN.filter((w) => syMd.includes(w));
  synGroundingPass = sy.status() === 200 && syHits.length === 0;
  note(`entity-synthesis status=${sy.status()} forbidden_hits=[${syHits.join(',')}] synGroundingPass=${synGroundingPass}`);

  // Pass criteria: sub-nav present, both briefs returned 200, grounding holds.
  fail = !(subNav && synStatus === 200 && entStatus === 200 && groundingPass && synGroundingPass);
  note(`RESULT: subNav=${subNav} synStatus=${synStatus} synText=${synText} entStatus=${entStatus} entText=${entText} bc=${bcStatus} grounding=${groundingPass} synGrounding=${synGroundingPass} => ${fail ? 'FAIL' : 'PASS'}`);
} catch (e) {
  fail = true;
  note('FATAL: ' + e.message);
  await shot('syn-99-fatal');
} finally {
  fs.writeFileSync(`${OUT}/synthesis-log.txt`, log.join('\n'));
  await browser.close();
  process.exit(fail ? 1 : 0);
}
