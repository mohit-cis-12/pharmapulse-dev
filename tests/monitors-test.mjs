// Slice 3.1 test — Saved screens + monitors with identity diffing (P022/P038).
// API: save/list/delete screens; create monitor from screen; baseline run;
//      a real status flip produces field_change(terminal) + a monitor_hit
//      Signal; pause/resume; cleanup.
// UI:  Save-screen popover, Monitor modal (preview-before-enable), Monitors
//      tab card with events.
import { chromium } from '@playwright/test';
import { execSync } from 'child_process';
import fs from 'fs';

const OUT = 'tests/shots';
fs.mkdirSync(OUT, { recursive: true });
const log = [];
const note = (m) => { log.push(m); console.log(m); };
const BASE = process.env.BASE || 'http://localhost:8001';
const EMAIL = process.env.EMAIL || 'dikshant.b@ciscientists.com';
const PASS = process.env.PASS || 'bhatia@770B2';
const DOCKER = process.env.DOCKER || 'C:\\Program Files\\Docker\\Docker\\resources\\bin\\docker.exe';
const PG = 'pharmaci_staging-postgres-1';
const psql = (sql) => execSync(`"${DOCKER}" exec ${PG} psql -U postgres -d pharma_ci -t -A -c "${sql.replace(/"/g, '\\"')}"`, { encoding: 'utf8' }).trim();

let fails = 0;
const check = (cond, msg) => { note(`${cond ? 'PASS' : 'FAIL'}: ${msg}`); if (!cond) fails++; };

const browser = await chromium.launch({ headless: process.env.HEADED ? false : true });
const page = await browser.newPage({ viewport: { width: 1440, height: 950 } });
page.on('pageerror', (e) => note('PAGEERROR: ' + e.message));

let screenId = null, monitorId = null, flippedNct = null, originalStatus = null;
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

  // ---- save a screen ----
  const filter = { op: 'and', children: [{ field: 'indication', op: 'eq', value: 'MASH' }, { field: 'phase', op: 'gte', value: 2 }] };
  const sc = await (await req.post(`${BASE}/screens`, { headers: hdr, data: { name: 's31-test-screen', entity_type: 'trial', filter } })).json();
  screenId = sc.id;
  check(!!screenId, `screen saved (${screenId})`);
  const screens = await (await req.get(`${BASE}/screens?entity_type=trial`, { headers: hdr })).json();
  check(screens.some((s) => s.id === screenId), 'screen listed');

  // ---- create monitor from screen + baseline ----
  const mon = await (await req.post(`${BASE}/monitors`, { headers: hdr, data: { name: 's31-test-monitor', screen_id: screenId, cadence: '6h', channels: [] } })).json();
  monitorId = mon.id;
  check(!!monitorId, `monitor created (${monitorId})`);
  const base = await (await req.post(`${BASE}/monitors/${monitorId}/run-now`, { headers: hdr })).json();
  check(base.baseline === true && base.total > 0, `baseline run (watching ${base.total})`);

  // ---- flip a watched trial to TERMINATED -> field_change + signal ----
  const screenRows = await (await req.post(`${BASE}/screen`, { headers: hdr, data: { entity_type: 'trial', filter, sort: [], limit: 1, offset: 0, facets: [] } })).json();
  flippedNct = screenRows.rows[0].nct_id;
  originalStatus = screenRows.rows[0].status;
  psql(`UPDATE landscape_trials SET status='TERMINATED' WHERE nct_id='${flippedNct}'`);
  note(`flipped ${flippedNct} ${originalStatus} -> TERMINATED`);
  const run2 = await (await req.post(`${BASE}/monitors/${monitorId}/run-now`, { headers: hdr })).json();
  const fc = (run2.field_changes || []).find((c) => c.key === flippedNct && c.field === 'status');
  check(!!fc && fc.new === 'TERMINATED', `field_change detected (${JSON.stringify(fc)})`);
  check(fc && fc.terminal === true, 'flip flagged terminal');
  const sig = psql(`SELECT COUNT(*) FROM signals WHERE dedup_key LIKE 'monitor:${monitorId}%'`);
  check(Number(sig) >= 1, `monitor_hit signal emitted (${sig})`);

  // ---- events listed on GET /monitors ----
  const list = await (await req.get(`${BASE}/monitors`, { headers: hdr })).json();
  const mine = list.find((m) => m.id === monitorId);
  check(!!mine && (mine.recent_events || []).length >= 1, `recent_events present (${mine && mine.recent_events.length})`);

  // ---- pause / resume ----
  await req.post(`${BASE}/monitors/${monitorId}/pause`, { headers: hdr });
  const paused = (await (await req.get(`${BASE}/monitors`, { headers: hdr })).json()).find((m) => m.id === monitorId);
  check(paused.status === 'paused', 'pause works');
  await req.post(`${BASE}/monitors/${monitorId}/resume`, { headers: hdr });

  // ---- UI: Monitors tab shows the card ----
  await page.getByRole('button', { name: /^Intelligence$/ }).click();
  await page.waitForTimeout(1200);
  await page.getByRole('button', { name: /^Monitors$/ }).click();
  await page.waitForTimeout(1500);
  const card = await page.getByText('s31-test-monitor').first().isVisible().catch(() => false);
  check(card, 'monitor card visible in Monitors tab');
  await page.screenshot({ path: `${OUT}/s31-monitors.png`, fullPage: true });

  // ---- UI: screener save/monitor buttons exist ----
  await page.getByRole('button', { name: /^Trials$/ }).click();
  await page.waitForTimeout(2000);
  const saveBtn = await page.getByRole('button', { name: /Save screen/i }).isVisible().catch(() => false);
  const monBtn = await page.getByRole('button', { name: /^Monitor$/i }).isVisible().catch(() => false);
  check(saveBtn && monBtn, 'Save screen + Monitor buttons visible on screener');
  note('shot s31-monitors');

  note(`\nRESULT: ${fails === 0 ? 'ALL GREEN' : fails + ' FAILURES'}`);
} catch (e) {
  note('FATAL: ' + e.message);
  await page.screenshot({ path: `${OUT}/s31-fatal.png`, fullPage: true }).catch(() => {});
  fails++;
} finally {
  // cleanup: restore status, delete monitor + screen
  try {
    if (flippedNct && originalStatus) psql(`UPDATE landscape_trials SET status='${originalStatus}' WHERE nct_id='${flippedNct}'`);
    const req2 = page.context().request;
    const token2 = await page.evaluate(() => localStorage.getItem('pharma_ci_token')).catch(() => null);
    if (token2) {
      const h2 = { Authorization: `Bearer ${token2}` };
      if (monitorId) await req2.delete(`${BASE}/monitors/${monitorId}`, { headers: h2 }).catch(() => {});
      if (screenId) await req2.delete(`${BASE}/screens/${screenId}`, { headers: h2 }).catch(() => {});
    }
  } catch { /* best effort */ }
  fs.writeFileSync(`${OUT}/monitors-log.txt`, log.join('\n'));
  await browser.close();
  process.exit(fails === 0 ? 0 : 1);
}
