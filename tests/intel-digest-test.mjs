// API + UI test for the "what changed / what's coming" intel digest (Plan.txt A12).
import { chromium } from '@playwright/test';
import fs from 'fs';

const OUT = 'tests/shots';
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

let createStatus = null, runStatus = null, itemCount = -1, runState = '', radioVisible = false, wfId = '', fail = false;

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

  // Create an intel_digest workflow (wide window to capture signals).
  const c = await api.post(`${BASE}/workflows`, {
    headers: auth,
    data: {
      name: 'TEST intel digest (auto)', enabled: true, trigger_type: 'schedule',
      frequency: 'weekly', day_of_week: 0, hour: 7, minute: 0, action: 'intel_digest',
      scope: { indications: [], min_priority: 'any', event_types: [], window_hours: 1000, watchlist: false },
      delivery: { email_recipients: [], slack: false, mode: 'review' },
    },
  });
  createStatus = c.status();
  const cb = createStatus < 300 ? await c.json() : {};
  wfId = cb.id || '';
  note(`create status=${createStatus} id=${wfId} action=${cb.action}`);

  // Run it now.
  if (wfId) {
    const r = await api.post(`${BASE}/workflows/${wfId}/run`, { headers: auth });
    runStatus = r.status();
    const rb = runStatus === 200 ? await r.json() : {};
    itemCount = rb.item_count ?? -1;
    runState = rb.status || '';
    note(`run status=${runStatus} runState=${runState} item_count=${itemCount}`);
  }

  // UI: Workflow tab -> New workflow -> the Intelligence digest radio exists.
  await page.getByRole('button', { name: /^Workflow$/ }).first().click({ timeout: 10000 }).catch(() => note('no Workflow tab'));
  await page.waitForTimeout(1000);
  await page.getByRole('button', { name: /New workflow/i }).first().click({ timeout: 8000 }).catch(() => {});
  await page.waitForTimeout(800);
  radioVisible = await page.getByText(/Intelligence digest \(what changed/i).isVisible().catch(() => false);
  note('intel digest radio visible: ' + radioVisible);
  await shot('intel-digest-01');

  // Cleanup the test workflow.
  if (wfId) { await api.delete(`${BASE}/workflows/${wfId}`, { headers: auth }).catch(() => {}); }

  fail = !(createStatus === 201 && runStatus === 200 && itemCount > 0 && runState === 'ok' && radioVisible);
  note(`RESULT: create=${createStatus} run=${runStatus} items=${itemCount} state=${runState} radio=${radioVisible} => ${fail ? 'FAIL' : 'PASS'}`);
} catch (e) {
  fail = true;
  note('FATAL: ' + e.message);
  await shot('intel-digest-99-fatal');
} finally {
  fs.writeFileSync(`${OUT}/intel-digest-log.txt`, log.join('\n'));
  await browser.close();
  process.exit(fail ? 1 : 0);
}
