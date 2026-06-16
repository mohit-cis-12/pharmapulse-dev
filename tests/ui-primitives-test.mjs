// UI test for the shared primitives package (UX overhaul slice A2).
// The pipeline + news component files now delegate to src/components/ui —
// this verifies the wrapped components still render (status badges, stat
// cards, pagination), that dark + compact modes hold up on the pipeline
// dashboard, that the unified PriorityPill colors landed (high = rose), and
// that no page errors fire anywhere along the way.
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
const pageErrors = [];

const browser = await chromium.launch({ headless: process.env.HEADED ? false : true });
const page = await browser.newPage({ viewport: { width: 1440, height: 950 } });
page.on('pageerror', (e) => { pageErrors.push(e.message); note('PAGEERROR: ' + e.message); });
const shot = async (n) => { await page.screenshot({ path: `${OUT}/${n}.png`, fullPage: true }); note('shot ' + n); };

// Wrapped StatusBadge → StatusPill renders as a bordered rounded-full pill.
const BADGE_SEL = 'span.rounded-full.border.px-2';

try {
  // ── Login ─────────────────────────────────────────────────────────────────
  await page.goto(BASE, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await page.locator('input[type=email]').fill(EMAIL, { timeout: 20000 });
  await page.locator('input[type=password]').fill(PASS);
  await Promise.all([
    page.waitForResponse((r) => r.url().includes('/auth/login'), { timeout: 30000 }).catch(() => null),
    page.getByRole('button', { name: /^Sign in$/ }).click(),
  ]);
  await page.waitForTimeout(2000);

  // ── Pipeline dashboard (avatar menu → Pipeline Console) ──────────────────
  await page.locator('header button.rounded-full').first().click({ timeout: 8000 });
  await page.getByText('Pipeline Console', { exact: true }).click({ timeout: 8000 });
  await page.waitForTimeout(2000);

  check(await page.getByText('Pipeline Overview').isVisible().catch(() => false),
    'pipeline dashboard renders');

  // Wrapped StatCard (Card.tsx) — KPI labels + big tabular numbers.
  const statLabels = await Promise.all(['Active sources', 'Articles · 24h', 'Review queue', 'Alerts · 24h']
    .map((t) => page.getByText(t, { exact: true }).isVisible().catch(() => false)));
  check(statLabels.every(Boolean), `stat cards visible (${statLabels.filter(Boolean).length}/4 labels)`);
  const bigValues = await page.locator('p.text-3xl').count();
  check(bigValues >= 4, `stat card values render (${bigValues} found)`);

  // Wrapped SectionCard headers.
  check(await page.getByText('Ingestion Funnel').isVisible().catch(() => false),
    'section card (Ingestion Funnel) renders');

  // Wrapped StatusBadge → StatusPill (Articles by Status panel).
  let dashBadges = await page.locator(BADGE_SEL).count();
  note(`dashboard status badges: ${dashBadges}`);
  await shot('ui-prim-01-pipeline-light');

  // ── Dark mode ─────────────────────────────────────────────────────────────
  await page.getByRole('button', { name: /Toggle dark mode/i }).click({ timeout: 8000 });
  await page.waitForTimeout(600);
  const isDark = await page.evaluate(() => document.documentElement.classList.contains('dark'));
  check(isDark, 'dark mode toggled on');
  await shot('ui-prim-02-pipeline-dark');
  await page.getByRole('button', { name: /Toggle dark mode/i }).click({ timeout: 8000 });
  await page.waitForTimeout(400);

  // ── Compact density ───────────────────────────────────────────────────────
  await page.getByRole('button', { name: /Toggle compact density/i }).click({ timeout: 8000 });
  await page.waitForTimeout(500);
  const isCompact = await page.evaluate(() => document.documentElement.classList.contains('compact'));
  check(isCompact, 'compact density toggled on');
  await shot('ui-prim-03-pipeline-compact');
  await page.getByRole('button', { name: /Toggle compact density/i }).click({ timeout: 8000 });
  await page.waitForTimeout(400);

  // ── Articles view: badges per row + wrapped Pagination ───────────────────
  await page.getByRole('button', { name: /^Articles$/ }).click({ timeout: 10000 });
  await page.waitForResponse((r) => /\/articles(\?|$)/.test(r.url()) && r.request().method() === 'GET', { timeout: 20000 }).catch(() => null);
  await page.waitForTimeout(1500);
  const articleBadges = await page.locator(BADGE_SEL).count();
  check(dashBadges + articleBadges > 0, `status badges render (dashboard=${dashBadges}, articles=${articleBadges})`);
  const pagination = page.locator('nav[aria-label="Pagination"]');
  if (await pagination.count()) {
    const prevNext = await pagination.getByRole('button', { name: /^(Prev|Next)$/ }).count();
    check(prevNext === 2, 'pagination renders with Prev/Next');
  } else {
    note('pagination not present (single page) — skipped');
  }
  await shot('ui-prim-04-articles');

  // ── News feed: CategoryTag + unified PriorityPill colors ─────────────────
  await page.getByRole('button', { name: /^News$/ }).click({ timeout: 8000 });
  await page.waitForTimeout(1000);
  await page.getByText(/MASH Intelligence/i).first().click({ timeout: 10000 }).catch(() => note('feed tile not found — staying on news home'));
  await page.waitForTimeout(2500);
  const tags = await page.locator('span.rounded-md').count();
  check(tags > 0, `news feed renders category tags (${tags})`);
  // Deliberate unification: high = rose (was orange), low = slate (was emerald).
  const pillCheck = async (label, want, forbid) => {
    const pills = page.locator('span.rounded-full.border', { hasText: new RegExp(`^${label}$`, 'i') });
    const n = await pills.count();
    if (n === 0) { note(`no ${label}-priority pills in view — color check skipped`); return; }
    const cls = (await pills.first().getAttribute('class')) || '';
    check(want.test(cls), `${label} PriorityPill uses unified tone (${n} pills)`);
    check(!forbid.test(cls), `${label} PriorityPill dropped its legacy color`);
  };
  await pillCheck('high', /rose/, /orange/);
  await pillCheck('low', /slate/, /emerald/);
  await shot('ui-prim-05-news-feed');

  // ── No crashes anywhere along the way ─────────────────────────────────────
  check(pageErrors.length === 0, `no PAGEERROR console crashes (${pageErrors.length})`);

  note(`\nRESULT: ${fails === 0 ? 'ALL GREEN' : fails + ' FAILURES'}`);
} catch (e) {
  fails++;
  note('FATAL: ' + e.message);
  await shot('ui-prim-99-fatal').catch(() => {});
} finally {
  fs.writeFileSync(`${OUT}/ui-primitives-log.txt`, log.join('\n'));
  await browser.close();
  process.exit(fails === 0 ? 0 : 1);
}
