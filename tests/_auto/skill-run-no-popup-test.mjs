// Acceptance criteria for the "Run CI Skill" row, in the REAL UI, on a Breast Cancer article:
//
//   1. Clicking "Run Skill" opens NO popup. The old AlertOutputModal ("Generated Alert · …")
//      is gone; success just lights up the download buttons in place.
//   2. BOTH deliverables are offered: "Download .docx" AND "Download .pdf".
//   3. Both downloads actually WORK. This is the sharp end: the buttons used to be a bare
//      <a href> to a Bearer-protected route, so the browser navigated without the
//      Authorization header and got a 401 JSON body instead of a file. We therefore assert
//      the BYTES — a .docx must start with "PK", a .pdf with "%PDF" — not merely that a
//      click happened.
//
// Running a skill costs an LLM call and ~30-60s, so this is a separate script from the
// fast dropdown test (skill-dropdown-bc-test.mjs).
//
//   node tests/_auto/skill-run-no-popup-test.mjs
import { chromium } from 'playwright';
import { readFileSync } from 'node:fs';

const BASE = process.env.BASE || 'http://localhost:8000';
const EMAIL = process.env.EMAIL || 'dikshant.b@ciscientists.com';
const PASS = process.env.PASS || 'bhatia@770B2';
const FEED = process.env.FEED || 'Breast Cancer- HR+/HER2- Intelligence';

const failures = [];
const check = (name, cond, detail = '') => {
  console.log(`  [${cond ? 'PASS' : 'FAIL'}] ${name}${detail ? `  (${detail})` : ''}`);
  if (!cond) failures.push(name);
};

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1600, height: 1200 } });
const consoleErrors = [];
page.on('console', (m) => { if (m.type() === 'error') consoleErrors.push(m.text().slice(0, 160)); });

// ---- login (session is in-memory; never page.goto again after this) ----
await page.goto(BASE, { waitUntil: 'domcontentloaded' });
await page.locator('input[type=email]').fill(EMAIL, { timeout: 20000 });
await page.locator('input[type=password]').fill(PASS);
await Promise.all([
  page.waitForResponse((r) => r.url().includes('/auth/login'), { timeout: 30000 }).catch(() => null),
  page.locator('button[type=submit], button:has-text("Sign in")').first().click(),
]);
await page.waitForTimeout(2500);

// ---- open a BC article ----
console.log(`\nOpening a "${FEED}" article`);
let opened = false;
for (let attempt = 1; attempt <= 3 && !opened; attempt++) {
  await page.locator('nav a, header a, button, a').filter({ hasText: /^\s*news\s*$/i })
    .first().click().catch(() => {});
  await page.waitForTimeout(1500);
  await page.getByText(FEED, { exact: true }).first().click({ timeout: 20000 }).catch(() => {});
  const items = page.locator('li').filter({ hasText: /.{30,}/ });
  await items.first().waitFor({ state: 'visible', timeout: 25000 }).catch(() => {});
  if (await items.count() === 0) { console.log(`  attempt ${attempt}: rail empty, retrying`); continue; }
  const [resp] = await Promise.all([
    page.waitForResponse((r) => /\/articles\/.+\/alert-skills/.test(r.url()), { timeout: 25000 }).catch(() => null),
    items.first().click({ timeout: 20000 }).catch(() => {}),
  ]);
  opened = Boolean(resp);
}
check('opened a BC article with a scoped skill list', opened);

const runBtn = page.locator('button:has-text("Run Skill")').first();
await runBtn.waitFor({ state: 'visible', timeout: 15000 }).catch(() => {});
check('the "Run Skill" button is present', await runBtn.count() > 0);

// ---- run the skill ----
console.log('\nRunning the skill (LLM call — this takes a while)…');
await Promise.all([
  page.waitForResponse((r) => /\/articles\/.+\/alert\/skill/.test(r.url()) && r.request().method() === 'POST',
    { timeout: 180000 }).catch(() => null),
  runBtn.click(),
]);
await page.waitForTimeout(2000);

// ---- 1. NO POPUP ----
console.log('\n(1) the popup must be gone');
const modalTitle = page.locator('text=Generated Alert');
const overlay = page.locator('div.fixed.inset-0.z-50');
check('no "Generated Alert" modal appears', await modalTitle.count() === 0);
check('no full-screen modal overlay appears', await overlay.count() === 0);
check('no "Humanize" control leaked onto the page', await page.locator('button:has-text("Humanize")').count() === 0);
check('no "Export to Docs" control leaked onto the page', await page.locator('button:has-text("Export to Docs")').count() === 0);

// ---- 2. BOTH download buttons ----
console.log('\n(2) both deliverables are offered');
const docxBtn = page.locator('button:has-text("Download .docx")').first();
const pdfBtn = page.locator('button:has-text("Download .pdf")').first();
await docxBtn.waitFor({ state: 'visible', timeout: 20000 }).catch(() => {});
check('"Download .docx" is offered', await docxBtn.count() > 0);
check('"Download .pdf" is offered', await pdfBtn.count() > 0);

// ---- 3. both downloads produce REAL files ----
console.log('\n(3) the downloads actually work (bytes, not a 401 body)');
async function grab(btn, label, magic) {
  if (await btn.count() === 0) { check(`${label}: downloadable`, false, 'button missing'); return; }
  const [dl] = await Promise.all([
    page.waitForEvent('download', { timeout: 30000 }).catch(() => null),
    btn.click(),
  ]);
  if (!dl) { check(`${label}: a download actually fires`, false, 'no download event'); return; }
  const path = await dl.path();
  const buf = readFileSync(path);
  const head = buf.subarray(0, magic.length).toString('latin1');
  check(`${label}: a download actually fires`, true, dl.suggestedFilename());
  check(`${label}: bytes are a real ${label} (starts with ${JSON.stringify(magic)})`, head === magic, `got ${JSON.stringify(head)}`);
  check(`${label}: file is non-trivial`, buf.length > 5000, `${buf.length} bytes`);
}
await grab(docxBtn, '.docx', 'PK');
await grab(pdfBtn, '.pdf', '%PDF');

check('no console errors', consoleErrors.length === 0, consoleErrors.slice(0, 2).join(' | '));

await browser.close();
console.log(`\n${failures.length ? `FAILURES: ${failures.join(', ')}` : 'ALL PASS'}\n`);
process.exit(failures.length ? 1 : 0);
