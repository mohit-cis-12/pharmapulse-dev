// D1: Morning Brief "What changed" ranking — industry-material items lead, near-
// duplicates collapse into clusters, academic/other hides behind a toggle.
//   API: new_signals = industry clusters only (score desc), each carrying
//        industry/cluster_key/cluster_size; academic clusters ship separately
//        under academic_items with academic_count.
//   UI:  "+N similar" chip on collapsed clusters; quiet "Academic/other (N) — show"
//        toggle row when academic_count > 0 (note-skip when 0).
import { chromium } from '@playwright/test';
import fs from 'fs';

const OUT = 'tests/shots';
fs.mkdirSync(OUT, { recursive: true });
const log = [];
const note = (m) => { log.push(m); console.log(m); };
const BASE = process.env.BASE || 'http://localhost:8001';
const EMAIL = process.env.EMAIL || 'dikshant.b@ciscientists.com';
const PASS = process.env.PASS || 'bhatia@770B2';

let fail = false;
const check = (ok, msg) => { note(`${ok ? 'PASS' : 'FAIL'}: ${msg}`); if (!ok) fail = true; };

// ── 1) API contract ─────────────────────────────────────────────────────────
let brief = null;
try {
  const lr = await fetch(`${BASE}/auth/login`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ email: EMAIL, password: PASS }),
  });
  const { access_token } = await lr.json();
  const br = await fetch(`${BASE}/me/brief`, { headers: { Authorization: `Bearer ${access_token}` } });
  check(br.status === 200, `/me/brief status ${br.status}`);
  brief = await br.json();
} catch (e) {
  check(false, 'API login/brief fetch: ' + e.message);
}

if (brief) {
  const sigs = brief.new_signals || [];
  const acads = brief.academic_items || [];
  // additive fields present (backward compatible: old fields unchanged)
  check(Array.isArray(brief.new_signals) && Array.isArray(brief.upcoming_catalysts) && Array.isArray(brief.new_articles),
    'legacy payload fields intact');
  check(typeof brief.academic_count === 'number' && Array.isArray(brief.academic_items),
    `academic_count (${brief.academic_count}) + academic_items present`);
  // cluster-collapse fields on every signal
  const hasMeta = (s) => typeof s.industry === 'boolean' && typeof s.cluster_key === 'string' && Number.isInteger(s.cluster_size) && s.cluster_size >= 1;
  check(sigs.length === 0 || sigs.every(hasMeta), 'every new_signals item carries industry/cluster_key/cluster_size');
  check(acads.every(hasMeta), 'every academic_items item carries industry/cluster_key/cluster_size');
  // industry precedes academic: top list is industry-only, academic shipped separately
  check(sigs.every((s) => s.industry === true), `new_signals is industry-only (${sigs.length} items)`);
  check(acads.every((s) => s.industry === false), `academic_items is non-industry (${acads.length} items)`);
  check(brief.academic_count >= acads.length, 'academic_count covers academic_items');
  // within the industry list: score desc
  const scoreSorted = sigs.every((s, i) => i === 0 || sigs[i - 1].score >= s.score);
  check(scoreSorted, 'new_signals sorted by score desc');
  // no duplicate clusters survive the collapse
  const keys = sigs.map((s) => s.cluster_key);
  check(new Set(keys).size === keys.length, 'cluster_keys unique in new_signals (near-dupes collapsed)');
  const collapsed = sigs.filter((s) => s.cluster_size > 1);
  note(`collapsed clusters in top list: ${collapsed.length} (sizes: ${collapsed.map((s) => s.cluster_size).join(',') || '—'})`);
}

// ── 2) UI ───────────────────────────────────────────────────────────────────
const browser = await chromium.launch({ headless: !process.env.HEADED });
const page = await browser.newPage({ viewport: { width: 1440, height: 950 } });
page.on('pageerror', (e) => note('PAGEERROR: ' + e.message));
const shot = async (n) => { await page.screenshot({ path: `${OUT}/${n}.png`, fullPage: true }); };

try {
  await page.goto(BASE, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await page.locator('input[type=email]').fill(EMAIL, { timeout: 20000 });
  await page.locator('input[type=password]').fill(PASS);
  await Promise.all([
    page.waitForResponse((r) => r.url().includes('/me/brief') && r.request().method() === 'GET', { timeout: 30000 }).catch(() => null),
    page.getByRole('button', { name: /^Sign in$/ }).click(),
  ]);
  await page.waitForTimeout(1500);

  const changed = await page.getByText('What changed', { exact: true }).first().isVisible().catch(() => false);
  check(changed, '"What changed" section visible');
  // the list renders rows (signal type label + score)
  const rows = await page.locator('text=/score \\d+\\.\\d/').count().catch(() => 0);
  check(!brief || brief.new_signals.length === 0 || rows > 0, `signal rows rendered (${rows})`);
  // collapsed-cluster chip
  const wantChip = !!brief && brief.new_signals.some((s) => (s.cluster_size ?? 1) > 1);
  if (wantChip) {
    const chip = await page.getByText(/\+\d+ similar/).first().isVisible().catch(() => false);
    check(chip, '"+N similar" chip visible for collapsed cluster');
  } else {
    note('SKIP: no collapsed clusters in payload — chip check skipped');
  }
  await shot('brief-ranking-01-list');

  // academic toggle: default hidden, reveals on click
  if (brief && brief.academic_count > 0) {
    const toggle = page.getByText(/Academic\/other \(\d+\) — show/).first();
    check(await toggle.isVisible().catch(() => false), 'academic toggle row visible');
    const firstAcad = (brief.academic_items[0]?.title || '').slice(0, 40);
    if (firstAcad) {
      check(!(await page.getByText(firstAcad).first().isVisible().catch(() => false)), 'academic items hidden by default');
    }
    await toggle.click({ timeout: 8000 }).catch(() => {});
    await page.waitForTimeout(400);
    if (firstAcad) {
      check(await page.getByText(firstAcad).first().isVisible().catch(() => false), 'academic items revealed on toggle');
    }
    await shot('brief-ranking-02-academic');
  } else {
    note('SKIP: academic_count is 0 — toggle should be absent');
    const toggle = await page.getByText(/Academic\/other \(\d+\)/).first().isVisible().catch(() => false);
    check(!toggle, 'no academic toggle rendered when academic_count = 0');
  }
} catch (e) {
  fail = true;
  note('FATAL: ' + e.message);
  await shot('brief-ranking-99-fatal');
} finally {
  note(`RESULT: ${fail ? 'FAIL' : 'PASS'}`);
  fs.writeFileSync(`${OUT}/brief-ranking-log.txt`, log.join('\n'));
  await browser.close();
  process.exit(fail ? 1 : 0);
}
