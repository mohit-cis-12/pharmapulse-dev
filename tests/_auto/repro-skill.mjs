// Repro: after running a CI SKILL in the Summarize hub, does the OLD
// template-summary + humanization panel ALSO appear alongside the branded-docx
// download? Drives the real app at :8000 (login required).
//
// Run from repo root:  node tests\_auto\repro-skill.mjs
import { chromium } from 'playwright';
import fs from 'fs';
import path from 'path';

const BASE = process.env.BASE || 'http://localhost:8000';
const EMAIL = 'dikshant.b@ciscientists.com';
const PASSWORD = 'bhatia@770B2';
const OUT = path.resolve('tests/_auto/shots');
fs.mkdirSync(OUT, { recursive: true });
const SHOT = path.join(OUT, 'repro-skill-result.png');

const log = [];
const note = (m) => { log.push(m); console.log(m); };

// Realistic earnings/regulatory release (Madrigal / Rezdiffra MASH).
const RELEASE = `Madrigal Pharmaceuticals today reported second quarter 2026 financial results and provided a business update. Rezdiffra (resmetirom) net sales were $311 million for the quarter, up 127% year over year, driven by continued strong demand in MASH and expanded prescriber adoption across the United States. Management raised full-year 2026 Rezdiffra revenue guidance. On the pipeline, the company reiterated timelines for its MASH program in patients with compensated cirrhosis (F4c), with the Phase 3 MAESTRO-NASH-OUTCOMES trial enrolling on schedule, and noted ongoing regulatory engagement with the FDA on a potential label expansion. The company ended the quarter with approximately $1.1 billion in cash and marketable securities.`;

const browser = await chromium.launch({ headless: process.env.HEADED ? false : true });
const ctx = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
const page = await ctx.newPage();
page.on('pageerror', (e) => note('PAGEERROR: ' + e.message));
page.on('console', (m) => { if (m.type() === 'error') note('CONSOLE.ERR: ' + m.text().slice(0, 180)); });

// Final findings flags.
const out = {
  loggedIn: false,
  onSummarize: false,
  skillModeSelected: false,
  pickedEarnings: false,
  runStatus: null,
  runOk: false,
  apiHasDocx: false,
  matchedCompany: null,
  headline: null,
  // panel detection
  skillDownloadBtnVisible: false,
  templateTabsVisible: false,    // Synthesis / Q&A / Edit / Raw Source
  humanizePanelVisible: false,   // HumanizedOutput control
  createAlertFileVisible: false, // SummaryOutput "Create Alert Ready File" docx button
  bothPanelsVisible: false,
};

try {
  // ---- 1) Login ----
  await page.goto(BASE, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await page.waitForTimeout(1500);
  await page.locator('input[type=email]').first().fill(EMAIL, { timeout: 15000 });
  await page.locator('input[type=password]').first().fill(PASSWORD);
  await Promise.all([
    page.waitForResponse((r) => r.url().includes('/auth/login'), { timeout: 30000 }).catch(() => null),
    page.getByRole('button', { name: /^Sign in$/ }).click({ timeout: 10000 }),
  ]);
  await page.waitForTimeout(3000);
  out.loggedIn = !(await page.locator('input[type=password]').first().isVisible().catch(() => false));
  note('logged in: ' + out.loggedIn);

  // ---- 2) Summarize top-nav tab ----
  await page.getByText(/^Summarize$/).first().click({ timeout: 15000 });
  await page.waitForTimeout(2500);
  const body0 = await page.evaluate(() => document.body.innerText || '');
  out.onSummarize = /Intelligence Intake|CI Skill|Source Input/i.test(body0);
  note('on Summarize hub: ' + out.onSummarize);

  // ---- 3) Ensure SKILL mode, pick "Earnings Alert" ----
  // Click the "Skill" toggle (idempotent — it's the default when skills load).
  const skillToggle = page.getByRole('button', { name: /^\s*Skill\s*$/ }).first();
  if (await skillToggle.isVisible().catch(() => false)) {
    await skillToggle.click({ timeout: 5000 }).catch(() => {});
    await page.waitForTimeout(400);
  }
  // The skill grid should list the category buttons.
  const body1 = await page.evaluate(() => document.body.innerText || '');
  out.skillModeSelected = /Earnings Alert/i.test(body1) && /Regulatory Alert/i.test(body1)
    && /Generate Branded Alert/i.test(body1);
  note('SKILL mode w/ skill grid + Generate Branded Alert: ' + out.skillModeSelected);

  const earningsBtn = page.getByRole('button', { name: /^\s*Earnings Alert\s*$/ }).first();
  if (await earningsBtn.isVisible().catch(() => false)) {
    await earningsBtn.click({ timeout: 6000 });
    out.pickedEarnings = true;
  } else {
    // fallback: any element whose text is exactly Earnings Alert
    await page.getByText(/^\s*Earnings Alert\s*$/).first().click({ timeout: 6000 }).catch(() => {});
    out.pickedEarnings = true;
  }
  note('picked Earnings Alert: ' + out.pickedEarnings);
  await page.waitForTimeout(400);

  // ---- 4) Paste the source release ----
  const ta = page.locator('textarea').first();
  await ta.fill(RELEASE, { timeout: 10000 });
  await page.waitForTimeout(400);

  // ---- 5) Run the skill — wait generously for DeepSeek ----
  const genBtn = page.getByRole('button', { name: /Generate Branded Alert/i }).first();
  note('clicking Generate Branded Alert — waiting up to 60s for the skill run…');
  try {
    const [resp] = await Promise.all([
      page.waitForResponse(
        (r) => /\/skills\/[^/]+\/run/.test(r.url()) && r.request().method() === 'POST',
        { timeout: 60000 },
      ),
      genBtn.click({ timeout: 8000 }),
    ]);
    out.runStatus = resp.status();
    out.runOk = resp.ok();
    const j = await resp.json().catch(() => ({}));
    out.apiHasDocx = !!j.docx_base64;
    out.matchedCompany = j.matched_company ?? null;
    out.headline = (j.headline || '').slice(0, 120) || null;
    note(`run: status=${out.runStatus} ok=${out.runOk} hasDocx=${out.apiHasDocx} company=${out.matchedCompany} headline=${out.headline}`);
  } catch (e) {
    note('no /skills/{id}/run response captured: ' + e.message);
  }
  // Let the UI settle / render the output card(s).
  await page.waitForTimeout(4000);

  // ---- 6) Screenshot + capture innerText ----
  await page.screenshot({ path: SHOT, fullPage: true });
  note('screenshot -> ' + SHOT);
  const bodyText = await page.evaluate(() => document.body.innerText || '');
  fs.writeFileSync(path.join(OUT, 'repro-skill-bodytext.txt'), bodyText);

  // ---- Panel detection ----
  // (a) skill download button
  out.skillDownloadBtnVisible = await page
    .getByRole('button', { name: /Download branded \.docx/i }).first()
    .isVisible().catch(() => false);

  // (b) template-summary tabs (SummaryOutput): Synthesis / Q&A / Edit / Raw Source
  const synth = await page.getByRole('button', { name: /^Synthesis$/ }).first().isVisible().catch(() => false);
  const qa = await page.getByRole('button', { name: /Q&A/ }).first().isVisible().catch(() => false);
  const rawSrc = await page.getByRole('button', { name: /Raw Source/ }).first().isVisible().catch(() => false);
  out.templateTabsVisible = synth || qa || rawSrc;

  // (c) humanization control (HumanizedOutput / "Humanize")
  out.humanizePanelVisible = await page.getByText(/Humaniz/i).first().isVisible().catch(() => false);

  // (d) SummaryOutput's "Create Alert Ready File" docx button (by title attr)
  out.createAlertFileVisible = await page.locator('[title*="Create Alert Ready File"]').first()
    .isVisible().catch(() => false);

  out.bothPanelsVisible = out.skillDownloadBtnVisible
    && (out.templateTabsVisible || out.humanizePanelVisible || out.createAlertFileVisible);

  // What of the canonical label set is literally present in the visible text?
  const labels = ['Humanize', 'Humanization', 'Download branded .docx', 'Download', 'Synthesis',
    'Summary', 'Q&A', 'Chat', 'Edit', 'Raw Source', 'Raw', 'Create Alert Ready File',
    'Source Integrity Verified', 'Template:', 'Synthesized Output'];
  const present = labels.filter((l) => bodyText.toLowerCase().includes(l.toLowerCase()));
  note('visible labels present in body text: ' + JSON.stringify(present));

  note('PANELS: skillDownloadBtn=' + out.skillDownloadBtnVisible
    + ' templateTabs=' + out.templateTabsVisible
    + ' humanize=' + out.humanizePanelVisible
    + ' createAlertFile=' + out.createAlertFileVisible);
  note('RESULT_JSON ' + JSON.stringify(out));
} catch (e) {
  note('FATAL: ' + e.message);
  await page.screenshot({ path: SHOT, fullPage: true }).catch(() => {});
} finally {
  fs.writeFileSync(path.join(OUT, 'repro-skill-log.txt'), log.join('\n'));
  await browser.close();
}
