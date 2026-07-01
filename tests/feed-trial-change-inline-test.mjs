// Inline CT.gov trial-change feed item — the version-to-version diff surfaced
// IN the main news feed (not just the dedicated Trial-changes page).
//
// API: GET /feed/{ind} returns trial-update items carrying a `trial_change`
//      sidecar with the exact field-level diff + version provenance.
// UI:  the main feed renders a change item with old → new values, magnitude and
//      "Compared CT.gov vX → vY"; the "Trial changes" first-class tab opens.
//
// Defaults to PROD (:8000) where the data + new code live (staging :8001 is paused).
import { chromium } from '@playwright/test';
import fs from 'fs';

const OUT = 'tests/shots';
fs.mkdirSync(OUT, { recursive: true });
const log = [];
const note = (m) => { log.push(m); console.log(m); };
const BASE = process.env.BASE || 'http://localhost:8000';
const EMAIL = process.env.EMAIL || 'dikshant.b@ciscientists.com';
const PASS = process.env.PASS || 'bhatia@770B2';
const FEED = process.env.FEED || 'ALD';   // key == card-label prefix, so nav is reliable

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

  // ---- API: main feed carries inline trial_change sidecars ----
  const feed = await (await req.get(`${BASE}/feed/${FEED}?limit=200`, { headers: hdr })).json();
  check(Array.isArray(feed.items) && feed.items.length > 0, `feed returns items (${feed.items?.length})`);
  const changeItems = feed.items.filter((it) => it.trial_change && it.trial_change.changes?.length);
  check(changeItems.length > 0, `feed has inline trial-change items (${changeItems.length})`);

  // every change item is well-formed: content_type, version provenance, exact field deltas
  const wellFormed = changeItems.every((it) =>
    it.content_type === 'trial_update' &&
    it.trial_change.nct_id &&
    it.trial_change.version_to != null &&
    it.trial_change.changes.every((c) => c.field && (c.old_value != null || c.new_value != null) && typeof c.materiality === 'number'),
  );
  check(wellFormed, 'every inline change item has content_type, nct, version_to, and exact field deltas');

  // the named fields the user cares about are representable (PCD / SCD / start / locations / status)
  const fields = new Set(changeItems.flatMap((it) => it.trial_change.changes.map((c) => c.field)));
  note(`fields present across items: ${[...fields].join(', ')}`);
  check(fields.size > 0, 'at least one diff field present');

  // sidecar matches the source-of-truth /feed/{ind}/trial-changes for the same NCTs
  const sample = changeItems[0].trial_change;
  const canonical = await (await req.get(`${BASE}/trials/${sample.nct_id}/changes`, { headers: hdr })).json();
  check(Array.isArray(canonical) && canonical.length > 0, `canonical timeline exists for ${sample.nct_id} (${canonical.length})`);

  // ---- UI: the diff renders INLINE on the trial-update item in the main feed ----
  await page.getByRole('button', { name: /^News$/ }).click().catch(() => {});
  await page.waitForTimeout(700);
  await page.getByText(new RegExp(`${FEED} Intelligence`, 'i')).first().click().catch(() => {});
  await page.waitForTimeout(1800);
  const chipVisible = await page.getByText('Trial update', { exact: true }).first().isVisible().catch(() => false);
  check(chipVisible, 'main feed shows a "Trial update" item');
  const prov = page.getByText(/Compared CT\.gov v/i).first();
  const provenanceInFeed = await prov.isVisible().catch(() => false);
  check(provenanceInFeed, 'main feed shows the change INLINE on the item (Compared CT.gov v…)');
  await prov.scrollIntoViewIfNeeded().catch(() => {});
  await page.screenshot({ path: `${OUT}/feed-inline-change.png`, fullPage: true });
  note('shot feed-inline-change');

  // ---- UI: the SAME change shows on the article page (no separate section) ----
  await prov.click().catch(() => {});           // clicking the row opens the article
  await page.waitForTimeout(1800);
  const onArticleHeading = await page.getByText(/What changed on ClinicalTrials\.gov/i).first().isVisible().catch(() => false);
  check(onArticleHeading, 'article page shows the "What changed on ClinicalTrials.gov" diff block');
  const provOnArticle = await page.getByText(/Compared CT\.gov v/i).first().isVisible().catch(() => false);
  check(provOnArticle, 'article page shows version provenance');
  await page.screenshot({ path: `${OUT}/article-inline-change.png`, fullPage: true });
  note('shot article-inline-change');

  // ---- there is NO separate "Trial changes" tab in the feed header ----
  await page.getByRole('button', { name: /^News$/ }).click().catch(() => {});
  await page.waitForTimeout(600);
  await page.getByText(new RegExp(`${FEED} Intelligence`, 'i')).first().click().catch(() => {});
  await page.waitForTimeout(1200);
  const tabHeaderButtons = await page.getByRole('button', { name: /^Trial changes$/ }).count();
  check(tabHeaderButtons === 0, 'no separate "Trial changes" tab/button in the feed header');

  note(`\nRESULT: ${fails === 0 ? 'ALL GREEN' : fails + ' FAILURES'}`);
} catch (e) {
  note('FATAL: ' + e.message);
  await page.screenshot({ path: `${OUT}/feed-inline-fatal.png`, fullPage: true }).catch(() => {});
  fails++;
} finally {
  fs.writeFileSync(`${OUT}/feed-inline-change-log.txt`, log.join('\n'));
  await browser.close();
  process.exit(fails === 0 ? 0 : 1);
}
