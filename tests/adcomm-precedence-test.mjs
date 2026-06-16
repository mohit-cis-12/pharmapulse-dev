// Slice 4.2 test — Authoritative AdComm/PDUFA catalysts + precedence (P076-S006/P035).
// API: manual authoritative PDUFA supersedes a lower-rank corpus guess (±120d,
//      same asset); superseded rows hidden by default, visible on request;
//      FDA AdComm sync endpoint degrades gracefully (never 500).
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

const browser = await chromium.launch({ headless: true });
const page = await browser.newPage();
page.on('pageerror', (e) => note('PAGEERROR: ' + e.message));

const ASSET = 's42-test-asset';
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

  // ---- seed a lower-rank corpus guess, then land the authoritative date ----
  psql(`DELETE FROM catalysts WHERE asset='${ASSET}'`);
  psql(`INSERT INTO catalysts (id, event_date, date_precision, catalyst_type, title, company, asset, indication, source, confidence, dedup_key, status, window_start, window_end) VALUES (gen_random_uuid(), CURRENT_DATE + 65, 'quarter', 'pdufa', 'corpus guess: s42 PDUFA in Q', 's42 Pharma', '${ASSET}', 'MASH', 'corpus_llm', 0.5, 'corpusllm:s42-test', 'scheduled', CURRENT_DATE + 1, CURRENT_DATE + 90)`);
  const auth = await (await req.post(`${BASE}/catalysts/authoritative`, { headers: hdr, data: { catalyst_type: 'pdufa', company: 's42 Pharma', asset: ASSET, event_date: new Date(Date.now() + 60 * 86400000).toISOString().slice(0, 10), title: 'FDA PDUFA action date for s42-test-asset', indication: 'MASH' } })).json();
  check(auth.ok === true, `authoritative entry accepted (${JSON.stringify(auth).slice(0, 120)})`);
  check(auth.superseded >= 1, `lower-rank guess superseded (${auth.superseded})`);
  check(auth.catalyst && auth.catalyst.source === 'fda' && auth.catalyst.date_precision === 'day', 'authoritative row is fda/day-precision');

  // ---- default list hides superseded; flag reveals ----
  const def = await (await req.get(`${BASE}/catalysts?indication=MASH&days_ahead=200`, { headers: hdr })).json();
  const defItems = Array.isArray(def) ? def : (def.catalysts || def.items || []);
  const hidden = defItems.find((c) => c.dedup_key === 'corpusllm:s42-test' || (c.title || '').startsWith('corpus guess: s42'));
  check(!hidden, 'superseded corpus guess hidden by default');
  const withSup = await (await req.get(`${BASE}/catalysts?indication=MASH&days_ahead=200&include_superseded=true`, { headers: hdr })).json();
  const supItems = Array.isArray(withSup) ? withSup : (withSup.catalysts || withSup.items || []);
  const revealed = supItems.find((c) => (c.title || '').startsWith('corpus guess: s42'));
  check(!!revealed && !!revealed.superseded_by, `include_superseded reveals row with superseded_by (${revealed && revealed.superseded_by})`);

  // ---- idempotent re-post (same dedup identity) ----
  const again = await (await req.post(`${BASE}/catalysts/authoritative`, { headers: hdr, data: { catalyst_type: 'pdufa', company: 's42 Pharma', asset: ASSET, event_date: new Date(Date.now() + 60 * 86400000).toISOString().slice(0, 10), title: 'FDA PDUFA action date for s42-test-asset' } })).json();
  const fdaRows = psql(`SELECT COUNT(*) FROM catalysts WHERE asset='${ASSET}' AND source='fda'`);
  check(Number(fdaRows) === 1, `authoritative upsert idempotent (${fdaRows} fda row)`);

  // ---- validation ----
  const bad = await req.post(`${BASE}/catalysts/authoritative`, { headers: hdr, data: { catalyst_type: 'pdufa', company: 'X', event_date: 'not-a-date', title: 't' } });
  check([400, 422].includes(bad.status()), `bad date rejected (${bad.status()})`);

  // ---- live FDA AdComm sync: degrades gracefully, never 500 ----
  const sync = await req.post(`${BASE}/catalysts/sync-adcomm`, { headers: hdr, timeout: 180000 });
  check(sync.status() === 200, `sync-adcomm returns 200 (${sync.status()})`);
  const syncBody = await sync.json();
  note(`adcomm sync: ${JSON.stringify(syncBody)}`);
  check(typeof syncBody.ok === 'boolean', 'sync reports ok boolean (graceful degradation contract)');

  note(`\nRESULT: ${fails === 0 ? 'ALL GREEN' : fails + ' FAILURES'}`);
} catch (e) {
  note('FATAL: ' + e.message);
  fails++;
} finally {
  try { psql(`DELETE FROM catalysts WHERE asset='${ASSET}'`); } catch { /* */ }
  fs.writeFileSync(`${OUT}/adcomm-precedence-test-log.txt`, log.join('\n'));
  await browser.close();
  process.exit(fails === 0 ? 0 : 1);
}
