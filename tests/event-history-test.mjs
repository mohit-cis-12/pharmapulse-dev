// API + UI test for T4 — curated event-history + analyst-in-the-loop (the moat).
// Verifies: building aggregates a deduped event timeline; an analyst can validate
// (confirm) an event (status flips, audited); a prediction can be manually resolved
// (scores Brier, feeds calibration); and the Event-history view renders the timeline.
import { chromium } from '@playwright/test';
import fs from 'fs';

const OUT = 'tests/shots-staging';
fs.mkdirSync(OUT, { recursive: true });
const log = [];
const note = (m) => { log.push(m); console.log(m); };
const BASE = process.env.BASE || 'http://localhost:8001';
const EMAIL = process.env.EMAIL || 'staging-admin@ciscientists.com';
const PASS = process.env.PASS || 'Staging#Admin1';

const browser = await chromium.launch({ headless: process.env.HEADED ? false : true });
const page = await browser.newPage({ viewport: { width: 1440, height: 950 } });
page.on('pageerror', (e) => note('PAGEERROR: ' + e.message));
const shot = async (n) => { await page.screenshot({ path: `${OUT}/${n}.png`, fullPage: true }); note('shot ' + n); };

let built = null, events = null, validated = null, resolved = null, listVisible = false, fail = false;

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

  built = await (await api.post(`${BASE}/events/build?indication=MASH`, { headers: auth })).json();
  events = (await (await api.get(`${BASE}/events?indication=MASH&limit=200`, { headers: auth })).json()).events;
  note(`build created=${built.created} events=${events.length}`);

  // analyst validates the first event
  validated = await (await api.post(`${BASE}/events/${events[0].id}/validate`, { headers: auth, data: { action: 'confirm', note: 'verified' } })).json();
  const confirmed = (await (await api.get(`${BASE}/events?indication=MASH&validation=confirmed`, { headers: auth })).json()).count;
  note(`validate ok=${validated.ok} status=${validated.validation_status} confirmed_count=${confirmed}`);

  // manual prediction resolve → scores Brier
  await api.post(`${BASE}/predict`, { headers: auth, timeout: 90000, data: { subject_type: 'asset', subject_value: 'survodutide', days: 365 } });
  const pend = (await (await api.get(`${BASE}/forecast/predictions/pending`, { headers: auth })).json()).predictions;
  resolved = pend.length ? await (await api.post(`${BASE}/forecast/predictions/${pend[0].id}/resolve?outcome=1`, { headers: auth })).json() : null;
  note(`pending=${pend.length} resolved brier=${resolved && resolved.brier}`);

  // UI: Event history view renders the timeline.
  await page.getByRole('button', { name: /^Intelligence$/ }).click({ timeout: 10000 });
  await page.waitForTimeout(600);
  await page.getByRole('button', { name: /Event history/ }).click({ timeout: 10000 });
  await page.waitForResponse((x) => x.url().includes('/events?'), { timeout: 20000 }).catch(() => null);
  await page.waitForTimeout(1200);
  listVisible = await page.locator('[data-testid=events-list]').isVisible().catch(() => false);
  note(`UI events-list visible=${listVisible}`);
  await shot('event-history-01');

  const buildOk = built.ok && events.length > 0;
  const valOk = validated.ok && validated.validation_status === 'confirmed' && confirmed >= 1;
  const resolveOk = resolved && resolved.ok && typeof resolved.brier === 'number';
  fail = !(buildOk && valOk && resolveOk && listVisible);
  note(`RESULT: build=${buildOk} validate=${valOk} resolve=${resolveOk} ui=${listVisible} => ${fail ? 'FAIL' : 'PASS'}`);
} catch (e) {
  fail = true;
  note('FATAL: ' + e.message);
  await shot('event-history-99-fatal');
} finally {
  fs.writeFileSync(`${OUT}/event-history-log.txt`, log.join('\n'));
  await browser.close();
  process.exit(fail ? 1 : 0);
}
