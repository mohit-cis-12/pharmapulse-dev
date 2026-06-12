// Slice 2.1 test — Entity resolution engine + NCT symbology (P068/P069).
// API: resolve() idempotency + suffix-variant auto-attach + false-merge guard;
//      symbology NCT fast path; review queue list + decide (skip + merge).
// UI:  Admin -> Resolution tab renders the queue + Test resolve tool works.
import { chromium } from '@playwright/test';
import fs from 'fs';

const OUT = 'tests/shots';
fs.mkdirSync(OUT, { recursive: true });
const log = [];
const note = (m) => { log.push(m); console.log(m); };
const BASE = process.env.BASE || 'http://localhost:8001';
const EMAIL = process.env.EMAIL || 'dikshant.b@ciscientists.com';
const PASS = process.env.PASS || 'bhatia@770B2';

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
  const resolve = async (mention, entity_type) =>
    (await req.post(`${BASE}/resolution/resolve`, { headers: hdr, data: { mention, entity_type } })).json();

  // ---- idempotency: same mention -> same entity ----
  const a1 = await resolve('Madrigal Pharmaceuticals', 'company');
  const a2 = await resolve('Madrigal Pharmaceuticals', 'company');
  check(!!a1.entity_id && a1.entity_id === a2.entity_id, `idempotent resolve (${a1.entity_id})`);

  // ---- legal-suffix variant auto-attaches to the same canonical ----
  const a3 = await resolve('Madrigal Pharmaceuticals, Inc.', 'company');
  check(a3.entity_id === a1.entity_id, `suffix variant resolves to same canonical (conf ${a3.confidence}, ${a3.method})`);

  // ---- FALSE-MERGE GUARD: distinct companies & assets stay distinct ----
  const akero = await resolve('Akero Therapeutics', 'company');
  check(akero.entity_id !== a1.entity_id, 'Akero != Madrigal (no false merge)');
  const sema = await resolve('semaglutide', 'asset');
  const tirz = await resolve('tirzepatide', 'asset');
  check(sema.entity_id !== tirz.entity_id, 'semaglutide != tirzepatide (no false merge)');
  const resme = await resolve('resmetirom', 'asset');
  const renco = await resolve('rencofilstat', 'asset');
  check(resme.entity_id !== renco.entity_id, 'resmetirom != rencofilstat (no false merge)');

  // ---- symbology NCT fast path (sync created trial entities) ----
  const screen = await (await req.post(`${BASE}/screen`, { headers: hdr, data: { entity_type: 'trial', filter: null, sort: [], limit: 1, offset: 0, facets: [] } })).json();
  const nct = screen.rows[0].nct_id;
  const sym = await req.get(`${BASE}/symbology/NCT/${nct}`, { headers: hdr });
  check(sym.status() === 200, `symbology NCT lookup 200 for ${nct}`);
  const symBody = await sym.json();
  check(symBody.entity_type === 'trial' && !!symBody.canonical_id, 'symbology returns canonical trial');
  const symMiss = await req.get(`${BASE}/symbology/NCT/NCT00000000`, { headers: hdr });
  check(symMiss.status() === 404, 'unknown NCT symbology 404');

  // ---- review queue: list + decide (skip one; merge one into top candidate) ----
  const queue = await (await req.get(`${BASE}/resolution/queue?status=pending&limit=100`, { headers: hdr })).json();
  note(`pending queue items: ${queue.length}`);
  check(Array.isArray(queue), 'queue lists');
  if (queue.length >= 2) {
    const skipItem = queue[0];
    const skipR = await req.post(`${BASE}/resolution/queue/${skipItem.id}/decide`, { headers: hdr, data: { action: 'skip' } });
    check(skipR.status() === 200, `decide skip 200 (${skipR.status()})`);
    const mergeItem = queue.find((q) => q.id !== skipItem.id && (q.candidates || []).length > 0);
    if (mergeItem) {
      const top = mergeItem.candidates[0];
      const mergeR = await req.post(`${BASE}/resolution/queue/${mergeItem.id}/decide`, { headers: hdr, data: { action: 'merge', canonical_id: top.canonical_id } });
      check(mergeR.status() === 200, `decide merge 200 (${mergeR.status()})`);
      // The merged mention and the survivor's own name must resolve to the SAME
      // canonical cluster. (Asserting equality to top.canonical_id directly is
      // fragile across repeated runs: if that survivor was itself merged away by
      // an earlier run, both now forward further down the merged_into chain — so
      // compare clusters, which is the real invariant.)
      const after = await resolve(mergeItem.mention, mergeItem.entity_type);
      const survivorNow = await resolve(top.name, mergeItem.entity_type);
      check(!!after.entity_id && after.entity_id === survivorNow.entity_id,
        `merged mention + survivor name resolve to one cluster (${after.entity_id})`);
    } else note('NOTE: no candidate-bearing item to merge-test');
    const remaining = await (await req.get(`${BASE}/resolution/queue?status=pending&limit=200`, { headers: hdr })).json();
    check(remaining.every((q) => q.id !== skipItem.id), 'skipped item left the pending queue');
  } else note('NOTE: queue has <2 pending items; decide flow partially skipped');

  // ---- UI: Admin -> Resolution tab ----
  await page.locator('button[class*="rounded-full"]').first().click();
  await page.waitForTimeout(600);
  await page.getByText('Team & Access').click();
  await page.waitForTimeout(1200);
  await page.getByRole('button', { name: /Resolution/i }).click();
  await page.waitForTimeout(1500);
  const heading = await page.getByText(/Entity resolution queue/i).first().isVisible().catch(() => false);
  check(heading, 'Resolution queue panel opens');
  const testTool = await page.getByText(/Test resolve/i).first().isVisible().catch(() => false);
  check(testTool, 'Test resolve tool visible');
  await page.screenshot({ path: `${OUT}/s21-resolution.png`, fullPage: true });
  note('shot s21-resolution');

  note(`\nRESULT: ${fails === 0 ? 'ALL GREEN' : fails + ' FAILURES'}`);
} catch (e) {
  note('FATAL: ' + e.message);
  await page.screenshot({ path: `${OUT}/s21-fatal.png`, fullPage: true }).catch(() => {});
  fails++;
} finally {
  fs.writeFileSync(`${OUT}/resolution-log.txt`, log.join('\n'));
  await browser.close();
  process.exit(fails === 0 ? 0 : 1);
}
