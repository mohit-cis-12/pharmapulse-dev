// API + UI test for entity resolution / merge (Plan.txt A6).
// Non-destructive: records a fake variant as an alias of a real top entity and
// asserts it surfaces on the entity detail; checks self-merge is rejected; and
// verifies the admin "Merge / resolve" panel renders.
import { chromium } from '@playwright/test';
import fs from 'fs';

const OUT = 'tests/shots';
fs.mkdirSync(OUT, { recursive: true });
const log = [];
const note = (m) => { log.push(m); console.log(m); };
const BASE = process.env.BASE || 'http://localhost:8001';
const EMAIL = process.env.EMAIL || 'staging-admin@ciscientists.com';
const PASS = process.env.PASS || 'Staging#Admin1';
const VARIANT = 'ZZ Test Variant Co (merge-test)';

const browser = await chromium.launch({ headless: process.env.HEADED ? false : true });
const page = await browser.newPage({ viewport: { width: 1440, height: 950 } });
page.on('pageerror', (e) => note('PAGEERROR: ' + e.message));
const shot = async (n) => { await page.screenshot({ path: `${OUT}/${n}.png`, fullPage: true }); note('shot ' + n); };

let mergeStatus = null, aliasPresent = false, selfMerge = null, panelVisible = false, target = '', fail = false;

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

  // Pick a real top company entity as the merge target.
  const listR = await api.get(`${BASE}/entities?type=company&limit=1`, { headers: auth });
  const list = listR.status() === 200 ? await listR.json() : [];
  target = list[0]?.name || '';
  note('merge target entity: ' + target);
  if (!target) throw new Error('no company entities to test merge against');

  // Merge a fake variant into the target (records an alias; 0 real rows moved).
  const mR = await api.post(`${BASE}/entities/company/merge`, {
    headers: auth, data: { from_value: VARIANT, into_value: target },
  });
  mergeStatus = mR.status();
  const mBody = mergeStatus === 200 ? await mR.json() : {};
  note(`merge status=${mergeStatus} alias_created=${mBody.alias_created} merged=${mBody.merged_articles}`);

  // The variant must now surface as an alias on the target's detail.
  const dR = await api.get(`${BASE}/entities/company/${encodeURIComponent(target)}`, { headers: auth });
  const detail = dR.status() === 200 ? await dR.json() : {};
  aliasPresent = (detail.aliases || []).some((a) => String(a).toLowerCase() === VARIANT.toLowerCase());
  note('alias present on detail: ' + aliasPresent);

  // Self-merge must be rejected.
  const sR = await api.post(`${BASE}/entities/company/merge`, {
    headers: auth, data: { from_value: target, into_value: target },
  });
  selfMerge = sR.status();
  note('self-merge status (expect 422): ' + selfMerge);

  // Admin merge panel renders on the entity detail.
  await page.getByRole('button', { name: /^Competitors$/ }).click({ timeout: 10000 });
  await page.waitForTimeout(1200);
  await page.locator('input[placeholder="Search…"]').fill(target.slice(0, 6), { timeout: 8000 }).catch(() => {});
  await page.waitForTimeout(1000);
  await page.getByText(target, { exact: false }).first().click({ timeout: 8000 }).catch(() => note('could not open target card'));
  await page.waitForTimeout(1200);
  panelVisible = await page.getByRole('heading', { name: /Merge \/ resolve/i }).isVisible().catch(() => false);
  note('merge panel visible: ' + panelVisible);
  await shot('merge-01-panel');

  fail = !(mergeStatus === 200 && aliasPresent && selfMerge === 422 && panelVisible);
  note(`RESULT: merge=${mergeStatus} alias=${aliasPresent} self=${selfMerge} panel=${panelVisible} => ${fail ? 'FAIL' : 'PASS'}`);
} catch (e) {
  fail = true;
  note('FATAL: ' + e.message);
  await shot('merge-99-fatal');
} finally {
  fs.writeFileSync(`${OUT}/entity-merge-log.txt`, log.join('\n'));
  await browser.close();
  process.exit(fail ? 1 : 0);
}
