// Scaling-admin UI test — the 'Scaling & Onboarding' view (P5-C2 wizard + P3-A7 templates + P4-A8/F8
// health). Logs in, opens the Summarize/Analysis hub, clicks the Sidebar entry, and verifies the
// ScalingAdmin tabs render + the live backend data loads (config templates list, scheduling health).
import { chromium } from '@playwright/test';
import fs from 'fs';

const OUT = 'tests/shots';
fs.mkdirSync(OUT, { recursive: true });
const note = (m) => console.log(m);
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
  await page.waitForTimeout(2500);

  // Open Admin settings via the account menu (avatar → Team & Access). The scaling control plane
  // now lives UNDER Admin settings (not the Analysis hub) — its proper home.
  await page.locator('button.rounded-full.bg-brand-100').first().click().catch(() => {});
  await page.waitForTimeout(600);
  const adminItem = page.getByRole('button', { name: /Team & Access/i }).first();
  const adminVisible = await adminItem.isVisible().catch(() => false);
  check(adminVisible, 'Account menu exposes Admin (Team & Access)');
  if (adminVisible) { await adminItem.click(); await page.waitForTimeout(1200); }

  // Admin settings → Indications tab (the scaling control plane's home).
  const indTab = page.getByRole('button', { name: /^Indications$/ }).first();
  const indVisible = await indTab.isVisible().catch(() => false);
  check(indVisible, 'Admin settings has the "Indications" tab');
  if (indVisible) { await indTab.click(); await page.waitForTimeout(1200); }

  // ScalingAdmin tabs render.
  for (const tab of ['Onboard indication', 'Manage indications', 'Config templates', 'Scheduling health']) {
    const vis = await page.getByRole('button', { name: new RegExp(tab, 'i') }).first().isVisible().catch(() => false);
    check(vis, `ScalingAdmin tab "${tab}" renders`);
  }

  // Manage-indications tab: the registry control table renders + lists live indications + edit controls.
  await page.getByRole('button', { name: /Manage indications/i }).first().click().catch(() => {});
  await page.waitForTimeout(1500);
  const mhdr = await page.getByText(/Deprecate is the engine off-switch/i).first().isVisible().catch(() => false);
  check(mhdr, 'Manage-indications panel renders');
  const mrow = await page.getByText(/^MASH$/).first().isVisible().catch(() => false);
  check(mrow, 'Manage-indications lists live indications (MASH)');
  const tierCtl = await page.locator('select').first().isVisible().catch(() => false);
  check(tierCtl, 'Manage-indications shows the inline tier control');

  // Open a live indication's edit drawer → the UI-control actions render: "Re-sync now" (live-only,
  // re-runs the landscape+trial backfill on demand) and "Delete complete feed" (the typed-confirm purge).
  const mashEdit = page.locator('tr', { has: page.getByText(/^MASH$/) }).getByRole('button', { name: /^Edit$/ }).first();
  if (await mashEdit.isVisible().catch(() => false)) { await mashEdit.click(); await page.waitForTimeout(800); }
  const resyncVis = await page.getByRole('button', { name: /Re-sync now/i }).first().isVisible().catch(() => false);
  check(resyncVis, 'Edit drawer shows "Re-sync now" for a live indication');
  const purgeVis = await page.getByRole('button', { name: /Delete complete feed/i }).first().isVisible().catch(() => false);
  check(purgeVis, 'Edit drawer shows "Delete complete feed" (complete-feed purge)');
  // Close the drawer so it doesn't overlap the next tab's controls.
  if (await mashEdit.isVisible().catch(() => false)) { await page.getByRole('button', { name: /^Close$/ }).first().click().catch(() => {}); await page.waitForTimeout(400); }

  // Config templates tab loads live data (ci-default exists from the migration).
  await page.getByRole('button', { name: /Config templates/i }).first().click().catch(() => {});
  await page.waitForTimeout(1500);
  const tmplLoaded = await page.getByText(/ci-default/i).first().isVisible().catch(() => false);
  check(tmplLoaded, 'Config-templates tab shows the live ci-default class');

  // Scheduling health tab loads + shows a tier row.
  await page.getByRole('button', { name: /Scheduling health/i }).first().click().catch(() => {});
  await page.waitForTimeout(1500);
  const healthLoaded = await page.getByText(/within SLA|breaching SLA|Tier/i).first().isVisible().catch(() => false);
  check(healthLoaded, 'Scheduling-health tab renders the per-tier SLA view');

  // Onboarding wizard step 1 renders its input.
  await page.getByRole('button', { name: /Onboard indication/i }).first().click().catch(() => {});
  await page.waitForTimeout(1000);
  const wizard = await page.getByText(/Onboard an indication|Create draft/i).first().isVisible().catch(() => false);
  check(wizard, 'Onboarding wizard step 1 renders');

  // Admin → Feature flags tab: the engine-switch control panel renders + lists flags with toggles.
  await page.getByRole('button', { name: /^Feature flags$/ }).first().click().catch(() => {});
  await page.waitForTimeout(1200);
  const flagsHdr = await page.getByText(/scaling-plan engine switches/i).first().isVisible().catch(() => false);
  check(flagsHdr, 'Feature-flags panel renders');
  const flagRow = await page.getByText(/Config resolver cache|Registry feed dispatchers/i).first().isVisible().catch(() => false);
  check(flagRow, 'Feature-flags panel lists the scaling flags');
  const toggle = await page.locator('button[role=switch]').first().isVisible().catch(() => false);
  check(toggle, 'Feature-flags panel shows the toggle switches');

  await page.screenshot({ path: `${OUT}/scaling-admin.png` });
} catch (e) {
  note('FATAL: ' + (e && e.message));
  fails++;
} finally {
  await browser.close();
}

console.log(fails === 0 ? 'RESULT: PASS — scaling-admin UI renders + loads live data' : `RESULT: FAIL (${fails})`);
process.exit(fails === 0 ? 0 : 1);
