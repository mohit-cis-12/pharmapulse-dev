// Slice 3.2 test — Unified alert rule engine + digest + preview (P039/P043).
// API: system rules seeded; preview (would-have-fired); synthetic terminal
//      trial change -> sweep fires an immediate [Rule] alert; digest flush;
//      system rules undeletable (403); own-rule CRUD.
// UI:  Admin -> Alert rules tab; preview gates Create (preview-before-enable).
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

const SYN_NCT = 'NCT99999321';
let ownRuleId = null;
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

  // ---- system rules seeded ----
  const rules = await (await req.get(`${BASE}/alert-rules`, { headers: hdr })).json();
  const systemRules = rules.filter((r) => r.owner_user_id === null);
  check(systemRules.length >= 2, `system rules seeded (${systemRules.length})`);
  const terminalRule = systemRules.find((r) => (r.conditions || {}).terminal_only);
  check(!!terminalRule, 'terminal system rule present');

  // ---- preview (unsaved rule) ----
  const prev = await (await req.post(`${BASE}/alert-rules/preview`, { headers: hdr, data: { source: 'trial_change', conditions: { min_materiality: 50 }, days: 30 } })).json();
  check(typeof prev.count === 'number' && Array.isArray(prev.sample), `preview works (${prev.count} in 30d)`);

  // ---- synthetic terminal trial change -> sweep fires immediate ----
  psql(`DELETE FROM trial_changes WHERE nct_id='${SYN_NCT}'`);
  psql(`INSERT INTO trial_changes (id, nct_id, indication, asset, field, old_value, new_value, magnitude, direction, materiality, so_what, version_from, version_to, version_from_date, version_to_date, detected_at) VALUES (gen_random_uuid(), '${SYN_NCT}', 'MASH', 's32-test-asset', 'status', 'RECRUITING', 'TERMINATED', 'flip', 'flip', 95, 'synthetic terminal flip for s32 test', 1, 2, CURRENT_DATE - 1, CURRENT_DATE, now())`);
  const sweep = await (await req.post(`${BASE}/alert-rules/sweep`, { headers: hdr })).json();
  note(`sweep: ${JSON.stringify(sweep)}`);
  check(sweep.fired_immediate >= 1, `sweep fired immediate (${sweep.fired_immediate})`);
  const alertCount = psql(`SELECT COUNT(*) FROM alerts WHERE subject LIKE '[Rule]%' AND subject LIKE '%${SYN_NCT}%'`);
  check(Number(alertCount) >= 1, `[Rule] alert row created for ${SYN_NCT} (${alertCount})`);

  // ---- digest flush ----
  const flush = await (await req.post(`${BASE}/alert-rules/flush-digest`, { headers: hdr })).json();
  check(typeof flush.digests_created === 'number', `digest flush ran (${flush.digests_created} digests, ${flush.items} items)`);

  // ---- own-rule CRUD + system-rule delete protection ----
  const own = await (await req.post(`${BASE}/alert-rules`, { headers: hdr, data: { name: 's32-own-rule', source: 'trial_change', conditions: { min_materiality: 80 }, urgency: 'digest' } })).json();
  ownRuleId = own.id;
  check(!!ownRuleId, 'own rule created');
  const patch = await req.patch(`${BASE}/alert-rules/${ownRuleId}`, { headers: hdr, data: { enabled: false } });
  check(patch.status() === 200, 'own rule disable 200');
  const delSys = await req.delete(`${BASE}/alert-rules/${terminalRule.id}`, { headers: hdr });
  check(delSys.status() === 403, `system rule delete blocked (got ${delSys.status()})`);

  // ---- UI: Admin -> Alert rules; preview gates Create ----
  await page.locator('button[class*="rounded-full"]').first().click();
  await page.waitForTimeout(600);
  await page.getByText('Team & Access').click();
  await page.waitForTimeout(1200);
  await page.getByRole('button', { name: /Alert rules/i }).click();
  await page.waitForTimeout(1500);
  const heading = await page.getByText(/Alert rules/i).first().isVisible().catch(() => false);
  check(heading, 'Alert rules panel opens');
  const sysChip = await page.getByText(/^System$/).first().isVisible().catch(() => false);
  check(sysChip, 'System rule chip visible');
  await page.getByRole('button', { name: /New rule/i }).click();
  await page.waitForTimeout(800);
  await page.locator('input[type=text]').last().fill('s32-ui-rule').catch(() => {});
  const createBtn = page.getByRole('button', { name: /^Create rule$/i });
  check(await createBtn.isDisabled().catch(() => false), 'Create disabled before preview (name filled)');
  await page.getByRole('button', { name: /^Preview$/i }).click();
  await page.waitForTimeout(2500);
  const wouldFire = await page.getByText(/Would have fired/i).first().isVisible().catch(() => false);
  check(wouldFire, 'preview verdict shown');
  check(!(await createBtn.isDisabled().catch(() => true)), 'Create enabled after preview');
  await page.screenshot({ path: `${OUT}/s32-alert-rules.png`, fullPage: true });
  note('shot s32-alert-rules');

  note(`\nRESULT: ${fails === 0 ? 'ALL GREEN' : fails + ' FAILURES'}`);
} catch (e) {
  note('FATAL: ' + e.message);
  await page.screenshot({ path: `${OUT}/s32-fatal.png`, fullPage: true }).catch(() => {});
  fails++;
} finally {
  try {
    psql(`DELETE FROM trial_changes WHERE nct_id='${SYN_NCT}'`);
    psql(`DELETE FROM alerts WHERE subject LIKE '%${SYN_NCT}%'`);
    const token2 = await page.evaluate(() => localStorage.getItem('pharma_ci_token')).catch(() => null);
    if (token2 && ownRuleId) {
      await page.context().request.delete(`${BASE}/alert-rules/${ownRuleId}`, { headers: { Authorization: `Bearer ${token2}` } }).catch(() => {});
    }
  } catch { /* best effort */ }
  fs.writeFileSync(`${OUT}/alert-rules-log.txt`, log.join('\n'));
  await browser.close();
  process.exit(fails === 0 ? 0 : 1);
}
