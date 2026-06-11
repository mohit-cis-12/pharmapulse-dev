// Slice 2.2 test — Trial->entity graph edges + competes_with inference (P075-S012/P073-S007).
// API: rebuild populates trial/asset/company/person nodes; NCT searchable;
//      trial neighborhood has sponsored_by/studies edges; competes_with edges
//      carry inferred=true + rationale; rebuild is idempotent (stable counts).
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

  // ---- rebuild (includes the trial pass) ----
  const r1 = await req.post(`${BASE}/graph/rebuild`, { headers: hdr, timeout: 300000 });
  check(r1.status() === 200, `graph rebuild 200 (${r1.status()})`);
  const stats1 = await (await req.get(`${BASE}/graph/stats`, { headers: hdr })).json();
  note(`stats after rebuild: ${JSON.stringify(stats1).slice(0, 300)}`);
  const nodeTypes = stats1.nodes_by_type || stats1.nodes || {};
  const flat = JSON.stringify(stats1);
  check(/trial/.test(flat), 'stats mention trial nodes');

  // ---- NCT search ----
  const screen = await (await req.post(`${BASE}/screen`, { headers: hdr, data: { entity_type: 'trial', filter: null, sort: [], limit: 1, offset: 0, facets: [] } })).json();
  const nct = screen.rows[0].nct_id;
  const search = await (await req.get(`${BASE}/graph/search?q=${nct}`, { headers: hdr })).json();
  const found = (search.results || search.nodes || []).some((n) => (n.key || '').toUpperCase().includes(nct) || (n.label || '').toUpperCase().includes(nct));
  check(found, `graph search finds ${nct}`);

  // ---- trial neighborhood: sponsored_by / studies edges ----
  const ent = await (await req.get(`${BASE}/graph/entity?type=trial&key=${nct.toLowerCase()}&hops=1`, { headers: hdr })).json();
  const entFlat = JSON.stringify(ent);
  check(/sponsored_by/.test(entFlat), 'trial neighborhood has sponsored_by edge');
  check(/studies/.test(entFlat), 'trial neighborhood has studies edge');

  // ---- competes_with: INFERRED edges (the old builder's plain competes_with
  //      edges coexist and are exempt from the inference cap/rationale) ----
  const sem = await (await req.get(`${BASE}/graph/entity?type=asset&label=semaglutide&hops=1`, { headers: hdr })).json();
  const allCw = (sem.edges || []).filter((e) => (e.rel_type || e.rel) === 'competes_with');
  const inferred = allCw.filter((e) => {
    const meta = e.meta || e.props || {};
    return meta.inferred === true || meta.inferred === 'true';
  });
  note(`semaglutide competes_with: ${allCw.length} total, ${inferred.length} inferred`);
  check(inferred.every((e) => !!(e.meta || e.props || {}).rationale), 'every inferred competes_with edge carries a rationale');
  check(inferred.length <= 12, `inferred fan-out capped (<=12, got ${inferred.length})`);

  // ---- idempotency at steady state: rebuild again twice, totals stable ----
  const r2 = await req.post(`${BASE}/graph/rebuild`, { headers: hdr, timeout: 300000 });
  check(r2.status() === 200, 'second rebuild 200');
  const stats2 = await (await req.get(`${BASE}/graph/stats`, { headers: hdr })).json();
  const r3 = await req.post(`${BASE}/graph/rebuild`, { headers: hdr, timeout: 300000 });
  check(r3.status() === 200, 'third rebuild 200');
  const stats3 = await (await req.get(`${BASE}/graph/stats`, { headers: hdr })).json();
  const countsOf = (s) => JSON.stringify({ n: s.node_count, e: s.edge_count, nt: s.nodes_by_type, et: s.edges_by_type });
  check(countsOf(stats2) === countsOf(stats3), 'rebuild idempotent at steady state (node/edge counts stable)');

  note(`\nRESULT: ${fails === 0 ? 'ALL GREEN' : fails + ' FAILURES'}`);
} catch (e) {
  note('FATAL: ' + e.message);
  fails++;
} finally {
  fs.writeFileSync(`${OUT}/trial-graph-log.txt`, log.join('\n'));
  await browser.close();
  process.exit(fails === 0 ? 0 : 1);
}
