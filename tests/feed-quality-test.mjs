// Scrutiny + regression test for the feed redesign (Phase 0 + Phase 1).
// P0: feed ordered by event_date (no out-of-order date prints), no {{template}}
//     titles, priority/content_type/so_what present.
// P1: three lens views per feed filter correctly — "Everything" keeps off-topic
//     trials, "On-topic monitoring" (default) hides them, "Leadership brief" is
//     band-gated (high|medium).
// Read-only against staging — no production file or data touched.
import { chromium } from '@playwright/test';
import fs from 'fs';

const OUT = 'tests/shots';
fs.mkdirSync(OUT, { recursive: true });
const log = [];
const note = (m) => { log.push(m); console.log(m); };
const BASE = process.env.BASE || 'http://localhost:8001';
const EMAIL = process.env.EMAIL || 'dikshant.b@ciscientists.com';
const PASS = process.env.PASS || 'bhatia@770B2';
const FEEDS = ['MASH', 'AUD', 'ALD'];
const OFFTOPIC = /myelo|psoriat|dermatolog|transplant|allogeneic|movement disorder|sucralose/i;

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
  const token = await page.evaluate(() => localStorage.getItem('pharma_ci_token'));
  check(!!token, 'logged in to staging');

  const req = page.context().request;
  const hdr = { Authorization: `Bearer ${token}` };
  const getFeed = async (f, view) => {
    const q = view ? `?view=${view}&limit=200` : '?limit=200';
    const r = await req.get(`${BASE}/feed/${f}${q}`, { headers: hdr });
    return r.json();
  };

  for (const f of FEEDS) {
    note(`\n========== ${f} ==========`);
    // views catalogue
    const views = await (await req.get(`${BASE}/feed/${f}/views`, { headers: hdr })).json();
    const byName = Object.fromEntries(views.map((v) => [v.name, v]));
    check(views.length === 3, `${f}: 3 system views (${views.map((v) => v.name).join(', ')})`);

    const everything = await getFeed(f, byName['Everything']?.id);
    const ontopic = await getFeed(f, byName['On-topic monitoring']?.id);
    const brief = await getFeed(f, byName['Leadership brief']?.id);
    const def = await getFeed(f); // no view -> should equal default (On-topic)

    // ---- P0: ordering monotonic by event_date on the full firehose ----
    const dates = everything.items.map((i) => i.event_date || i.published_at || i.scraped_at);
    let regress = 0;
    for (let k = 1; k < dates.length; k++) if (new Date(dates[k]) > new Date(dates[k - 1])) regress++;
    check(regress === 0, `${f}: feed ordered by event_date, 0 out-of-order prints (was 14 on MASH)`);

    // ---- P0: no leaked template titles, fields populated ----
    const broken = everything.items.filter((i) => /\{\{|\}\}/.test(i.title || '') || /\{\{|\}\}/.test(i.headline || ''));
    check(broken.length === 0, `${f}: no {{template}} titles`);
    const haveEventDate = everything.items.every((i) => i.event_date);
    check(haveEventDate, `${f}: every item has event_date`);
    // Every item carries a band. This replaced the 0-100 materiality score, and it must be
    // TOTAL: post-removal a null band renders no chip at all, i.e. a blank status row.
    const banded = everything.items.filter((i) => ['high', 'medium', 'low'].includes(i.priority)).length;
    check(banded === everything.items.length, `${f}: every item has a priority band (${banded}/${everything.items.length})`);
    check(everything.items.every((i) => i.materiality === undefined), `${f}: no materiality score on the wire`);

    // ---- P1: lens filtering ----
    check(ontopic.total <= everything.total, `${f}: On-topic (${ontopic.total}) <= Everything (${everything.total})`);
    check(def.total === ontopic.total, `${f}: default view == On-topic monitoring (${def.total})`);
    const offEverywhere = everything.items.filter((i) => OFFTOPIC.test(i.title || i.headline || '')).length;
    const offOnTopic = ontopic.items.filter((i) => OFFTOPIC.test(i.title || i.headline || '')).length;
    note(`  off-topic rows: Everything=${offEverywhere}  On-topic=${offOnTopic}`);
    check(offOnTopic === 0, `${f}: On-topic view hides off-topic trials`);
    // The lens definition comes from the system view's own criteria, not a hardcoded copy.
    // It is a band filter now — the materiality floor went with the score.
    const briefBands = byName['Leadership brief']?.criteria?.priority ?? ['high', 'medium'];
    const briefOk = brief.items.every((i) => briefBands.includes(i.priority));
    check(briefOk, `${f}: Leadership brief items all in [${briefBands}] (${brief.total} items)`);

    note(`  totals  Everything=${everything.total}  On-topic=${ontopic.total}  Brief=${brief.total}`);
    everything.items.slice(0, 3).forEach((i, n) =>
      note(`   ${n + 1}. [${(i.event_date || '').slice(0, 10)}] ${i.priority} ${(i.headline || i.title || '').slice(0, 58)}`));
  }

  // ---- UI screenshot: lens selector on the MASH feed ----
  await page.getByRole('button', { name: /^News$/ }).click().catch(() => {});
  await page.waitForTimeout(800);
  await page.getByText(/MASH Intelligence/i).first().click().catch(() => {});
  await page.waitForTimeout(1800);
  await page.screenshot({ path: `${OUT}/fq-redesign-mash.png`, fullPage: true });
  note('shot fq-redesign-mash');
  const lensVisible = await page.getByText('On-topic monitoring').first().isVisible().catch(() => false);
  check(lensVisible, 'lens selector renders in the feed UI');

  note(`\nRESULT: ${fails === 0 ? 'ALL GREEN' : fails + ' FAILURES'}`);
} catch (e) {
  note('FATAL: ' + e.message);
  await page.screenshot({ path: `${OUT}/fq-redesign-fatal.png`, fullPage: true }).catch(() => {});
  fails++;
} finally {
  fs.writeFileSync(`${OUT}/feed-quality-log.txt`, log.join('\n'));
  await browser.close();
  process.exit(fails === 0 ? 0 : 1);
}
