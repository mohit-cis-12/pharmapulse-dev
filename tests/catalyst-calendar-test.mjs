// Slice 1.3 test — Catalyst calendar + readout window model (P032/P033-S010).
// API: catalysts carry window_start/end + status + precision-consistent windows;
//      status/date filters work; slip lifecycle fires on a moved readout date.
// UI:  Intelligence -> Catalysts shows Month|Agenda toggle, type chips, badges.
import { chromium } from '@playwright/test';
import { execSync } from 'child_process';
import fs from 'fs';

const OUT = 'tests/shots';
fs.mkdirSync(OUT, { recursive: true });
const log = [];
const note = (m) => { log.push(m); console.log(m); };
const BASE = process.env.BASE || 'http://localhost:8001';
const EMAIL = process.env.EMAIL || 'staging-admin@ciscientists.com';
const PASS = process.env.PASS || 'change-me-staging';
const DOCKER = process.env.DOCKER || 'C:\\Program Files\\Docker\\Docker\\resources\\bin\\docker.exe';
const PG = 'pharmaci_staging-postgres-1';

const psql = (sql) =>
  execSync(`"${DOCKER}" exec ${PG} psql -U postgres -d pharma_ci -t -A -c "${sql.replace(/"/g, '\\"')}"`, { encoding: 'utf8' }).trim();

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
  const hdr = { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' };

  // ---- API: items carry windows + status ----
  const list = await (await req.get(`${BASE}/catalysts?indication=MASH&days_ahead=800`, { headers: hdr })).json();
  const items = Array.isArray(list) ? list : (list.catalysts || list.items || []);
  check(items.length > 0, `catalysts returned (${items.length})`);
  check(items.every((c) => 'window_start' in c && 'window_end' in c && 'status' in c), 'every item has window_start/window_end/status');
  const withWindows = items.filter((c) => c.window_start && c.window_end);
  check(withWindows.length === items.length, `all items have non-null windows (${withWindows.length}/${items.length})`);
  // precision-window consistency
  const monthOk = items.filter((c) => c.date_precision === 'month').every((c) => {
    const s = new Date(c.window_start); const e = new Date(c.window_end);
    return s.getUTCDate() === 1 && new Date(e.getTime() + 86400000).getUTCDate() === 1;
  });
  check(monthOk, 'month-precision windows span the full month');
  const dayOk = items.filter((c) => c.date_precision === 'day').every((c) => c.window_start === c.window_end);
  check(dayOk, 'day-precision windows collapse to a single day');

  // ---- API: status + date filters ----
  const sched = await (await req.get(`${BASE}/catalysts?indication=MASH&status=scheduled&days_ahead=800`, { headers: hdr })).json();
  const schedItems = Array.isArray(sched) ? sched : (sched.catalysts || sched.items || []);
  check(schedItems.every((c) => c.status === 'scheduled'), 'status=scheduled filter honored');

  // ---- Slip lifecycle: shift one stored readout date 45d earlier, resync ----
  const target = psql("SELECT dedup_key FROM catalysts WHERE catalyst_type='trial_readout' AND status='scheduled' AND event_date > CURRENT_DATE + 60 ORDER BY event_date LIMIT 1");
  if (target) {
    psql(`UPDATE catalysts SET event_date = event_date - INTERVAL '45 days', window_start = NULL, prev_event_date = NULL, status='scheduled' WHERE dedup_key='${target}'`);
    note(`shifted ${target} back 45 days; resyncing...`);
    const sync = await req.post(`${BASE}/landscape/sync`, { headers: hdr, timeout: 480000 });
    check(sync.status() === 200, `landscape resync ok (${sync.status()})`);
    const row = psql(`SELECT status || '|' || COALESCE(prev_event_date::text,'') FROM catalysts WHERE dedup_key='${target}'`);
    const [st, prev] = row.split('|');
    check(st === 'slipped', `moved readout marked slipped (got '${st}')`);
    check(!!prev, `prev_event_date recorded (${prev})`);
  } else {
    note('NOTE: no future scheduled readout found to slip-test (skipping)');
  }

  // ---- UI: Catalysts tab ----
  await page.getByRole('button', { name: /^Intelligence$/ }).click();
  await page.waitForTimeout(1000);
  await page.getByRole('button', { name: /^Catalysts$/ }).click();
  await page.waitForTimeout(2000);
  const viewToggle = page.getByTestId('catalyst-view');
  const agendaBtn = await viewToggle.getByRole('button', { name: /agenda/i }).isVisible().catch(() => false);
  const monthBtn = await viewToggle.getByRole('button', { name: /month/i }).isVisible().catch(() => false);
  check(agendaBtn && monthBtn, 'Month|Agenda toggle visible');
  const chips = await page.getByTestId('catalyst-type-chips').isVisible().catch(() => false);
  check(chips, 'type filter chips visible');
  const anyRow = await page.getByText(/Q\d '\d\d|\b\w{3} \d{4}\b|\b\w{3} \d{1,2}\b/).first().isVisible().catch(() => false);
  check(anyRow, 'agenda rows render with precision labels');
  await page.screenshot({ path: `${OUT}/s13-agenda.png`, fullPage: true });
  await viewToggle.getByRole('button', { name: /month/i }).click();
  await page.waitForTimeout(1200);
  const weekdays = await page.getByText(/^Mon$/).first().isVisible().catch(() => false);
  check(weekdays, 'month grid renders');
  await page.screenshot({ path: `${OUT}/s13-month.png`, fullPage: true });
  note('shots s13-agenda + s13-month');

  note(`\nRESULT: ${fails === 0 ? 'ALL GREEN' : fails + ' FAILURES'}`);
} catch (e) {
  note('FATAL: ' + e.message);
  await page.screenshot({ path: `${OUT}/s13-fatal.png`, fullPage: true }).catch(() => {});
  fails++;
} finally {
  fs.writeFileSync(`${OUT}/catalyst-calendar-log.txt`, log.join('\n'));
  await browser.close();
  process.exit(fails === 0 ? 0 : 1);
}
