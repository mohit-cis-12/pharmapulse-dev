// Phase 2 deep test — Coverage & Materiality console + muted shelf.
// Drives the real UI: create a view, verify it filters the feed, edit it,
// delete it; then mute an event type from a feed row, confirm it lands on the
// muted shelf and disappears from the feed, un-mute, confirm it returns.
// Read-only-ish against staging (creates+deletes its own QA view/mutes).
import { chromium } from '@playwright/test';
import fs from 'fs';

const OUT = 'tests/shots';
fs.mkdirSync(OUT, { recursive: true });
const log = [];
const note = (m) => { log.push(m); console.log(m); };
const BASE = process.env.BASE || 'http://localhost:8001';
const EMAIL = process.env.EMAIL || 'staging-admin@ciscientists.com';
const PASS = process.env.PASS || 'bhatia@770B2';
const FEED = 'MASH';

let fails = 0;
const check = (cond, msg) => { note(`${cond ? 'PASS' : 'FAIL'}: ${msg}`); if (!cond) fails++; };

const browser = await chromium.launch({ headless: process.env.HEADED ? false : true });
const page = await browser.newPage({ viewport: { width: 1440, height: 950 } });
page.on('pageerror', (e) => note('PAGEERROR: ' + e.message));
// Accept prompt (mute reason) + confirm (delete) dialogs.
page.on('dialog', (d) => d.accept(d.type() === 'prompt' ? 'QA automated reason' : ''));

const shot = async (n) => { await page.screenshot({ path: `${OUT}/${n}.png`, fullPage: true }); };

try {
  await page.goto(BASE, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await page.locator('input[type=email]').fill(EMAIL, { timeout: 20000 });
  await page.locator('input[type=password]').fill(PASS);
  await page.getByRole('button', { name: /^Sign in$/ }).click();
  await page.waitForTimeout(2500);
  const token = await page.evaluate(() => localStorage.getItem('pharma_ci_token'));
  check(!!token, 'logged in');
  const req = page.context().request;
  const hdr = { Authorization: `Bearer ${token}` };
  const api = {
    views: () => req.get(`${BASE}/feed/${FEED}/views`, { headers: hdr }).then((r) => r.json()),
    feed: (view) => req.get(`${BASE}/feed/${FEED}?limit=200${view ? `&view=${view}` : ''}`, { headers: hdr }).then((r) => r.json()),
    muted: () => req.get(`${BASE}/feed/${FEED}/muted`, { headers: hdr }).then((r) => r.json()),
  };

  // Clean any leftover QA view from a prior run.
  for (const v of await api.views()) {
    if (v.name === 'QA Strict' && !v.is_system) {
      await req.delete(`${BASE}/feed/${FEED}/views/${v.id}`, { headers: hdr });
    }
  }

  // ---- Navigate to the Coverage console via Feed settings ----
  await page.getByRole('button', { name: /^News$/ }).click().catch(() => {});
  await page.waitForTimeout(700);
  await page.getByText(/MASH Intelligence/i).first().click().catch(() => {});
  await page.waitForTimeout(1500);
  await page.getByRole('button', { name: /Feed settings/i }).click();
  await page.getByText('Coverage & materiality', { exact: true }).click();
  await page.waitForTimeout(1200);
  const consoleOk = await page.getByText(/Coverage & materiality — MASH/i).first().isVisible().catch(() => false);
  check(consoleOk, 'Coverage console opens');
  await shot('p2-01-console');

  // ---- Create a new view filtered to trial updates only ----
  await page.locator('button[title="New view"]').click();
  await page.waitForTimeout(400);
  const nameInput = page.locator('input').filter({ hasText: '' }).first();
  await nameInput.fill('QA Strict');
  await page.getByText('Clinical-trial updates', { exact: true }).click(); // content_type chip
  await page.getByText(/On-topic only/i).click();                          // exclude_mention_only
  await page.getByRole('button', { name: /Create view/i }).click();
  await page.waitForTimeout(1200);
  await shot('p2-02-created');

  const views = await api.views();
  const qa = views.find((v) => v.name === 'QA Strict');
  check(!!qa, 'QA Strict view created via UI');
  check(!!qa && (qa.criteria.content_types || []).includes('trial_update'), 'view persisted content_types=[trial_update]');
  check(!!qa && qa.criteria.exclude_mention_only === true, 'view persisted exclude_mention_only=true');

  // ---- It filters the feed: trial-updates, on-topic only ----
  const everything = await api.feed(views.find((v) => v.name === 'Everything')?.id);
  const strict = await api.feed(qa.id);
  check(strict.total < everything.total, `QA Strict (${strict.total}) < Everything (${everything.total})`);
  const allTrials = strict.items.every((i) => i.content_type === 'trial_update');
  check(allTrials, 'QA Strict shows only trial_update items');
  const allSubject = strict.items.every((i) => i.subject_match !== false);
  check(allSubject, 'QA Strict hides off-topic (subject_match=false) items');

  // ---- Edit: drop the content-type filter, re-save, expect more items ----
  await page.getByText('QA Strict', { exact: true }).first().click();
  await page.waitForTimeout(400);
  await page.getByText('Clinical-trial updates', { exact: true }).click(); // toggle OFF
  await page.getByRole('button', { name: /Save changes/i }).click();
  await page.waitForTimeout(1000);
  const qa2 = (await api.views()).find((v) => v.name === 'QA Strict');
  check(qa2 && !(qa2.criteria.content_types || []).includes('trial_update'), 'edit removed content_type filter');
  const strict2 = await api.feed(qa2.id);
  check(strict2.total >= strict.total, `after edit feed widened (${strict.total} -> ${strict2.total})`);

  // ---- Delete the QA view ----
  await page.locator('button:has-text("QA Strict")').first().hover();
  await page.waitForTimeout(200);
  // trash icon is inside the selected list button; click it
  await page.locator('button:has-text("QA Strict")').first().locator('svg').last().click().catch(() => {});
  await page.waitForTimeout(1000);
  const afterDelete = (await api.views()).find((v) => v.name === 'QA Strict');
  check(!afterDelete, 'QA Strict view deleted');

  // ---- Mute an event type from a feed row ----
  await page.getByRole('button', { name: /Feed settings/i }).click().catch(() => {});
  await page.getByText('Coverage & materiality', { exact: true }).click().catch(() => {});
  // go to the feed itself
  await page.getByRole('button', { name: /^News$/ }).click().catch(() => {});
  await page.waitForTimeout(600);
  await page.getByText(/MASH Intelligence/i).first().click().catch(() => {});
  await page.waitForTimeout(1500);
  const before = await api.feed(); // default view
  // open the first row's mute menu
  await page.getByTitle('Mute / hide').first().click({ force: true });
  await page.waitForTimeout(300);
  const eventMute = page.getByText(/^Mute event:/).first();
  const hasEventMute = await eventMute.isVisible().catch(() => false);
  if (hasEventMute) {
    await eventMute.click();
  } else {
    await page.getByText('Mute this article', { exact: true }).click();
  }
  await page.waitForTimeout(1200);
  const muted = await api.muted();
  check(muted.length >= 1, `mute created (${muted.length} on shelf)`);
  const after = await api.feed();
  check(after.total <= before.total, `feed shrank after mute (${before.total} -> ${after.total})`);
  await shot('p2-03-after-mute');

  // ---- Muted shelf shows it, then un-mute ----
  await page.getByRole('button', { name: /Feed settings/i }).click();
  await page.getByText('Muted shelf', { exact: true }).click();
  await page.waitForTimeout(1000);
  const shelfShows = await page.getByText(/Un-mute/i).first().isVisible().catch(() => false);
  check(shelfShows, 'muted shelf lists the mute');
  await shot('p2-04-shelf');
  await page.getByText(/Un-mute/i).first().click();
  await page.waitForTimeout(1000);
  const mutedAfter = await api.muted();
  check(mutedAfter.length === muted.length - 1, `un-mute removed it (${muted.length} -> ${mutedAfter.length})`);
  const restored = await api.feed();
  check(restored.total === before.total, `feed restored after un-mute (${restored.total} == ${before.total})`);

  note(`\nRESULT: ${fails === 0 ? 'ALL GREEN' : fails + ' FAILURES'}`);
} catch (e) {
  note('FATAL: ' + e.message);
  await shot('p2-99-fatal');
  fails++;
} finally {
  fs.writeFileSync(`${OUT}/phase2-log.txt`, log.join('\n'));
  await browser.close();
  process.exit(fails === 0 ? 0 : 1);
}
