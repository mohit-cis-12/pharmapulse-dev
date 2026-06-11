// Slice 2.5 test — Explainable PoS on the trial page (P045-S002/P046-S005/P051).
// API: /trials/{nct}/forecast contract (probability + uncertainty + reference
//      class + attributions + track record, never a bare point); 404 unknown;
//      as_of point-in-time replay never 500s; resolve-outcomes admin endpoint.
// UI:  trial page shows the Probability-of-success card with reference class.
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

  // ---- pick a phase>=2 trial for a meatier forecast ----
  const screen = await (await req.post(`${BASE}/screen`, { headers: hdr, data: { entity_type: 'trial', filter: { op: 'and', children: [{ field: 'phase', op: 'gte', value: 2 }] }, sort: [], limit: 5, offset: 0, facets: [] } })).json();
  const nct = screen.rows[0].nct_id;
  note(`using ${nct} (${screen.rows[0].asset} / ${screen.rows[0].phase})`);

  // ---- contract ----
  const f = await (await req.get(`${BASE}/trials/${nct}/forecast`, { headers: hdr })).json();
  note(`forecast: p=${f.probability} method=${f.method} ref=${f.reference_class && f.reference_class.label}`);
  check(typeof f.probability === 'number' && f.probability >= 0 && f.probability <= 1, `probability in [0,1] (${f.probability})`);
  check(f.uncertainty && typeof f.uncertainty.low === 'number' && typeof f.uncertainty.high === 'number' && f.uncertainty.low <= f.uncertainty.high, `uncertainty band sane (${f.uncertainty && f.uncertainty.low}-${f.uncertainty && f.uncertainty.high})`);
  check(f.uncertainty.high > f.uncertainty.low, 'never a bare point estimate (band has width)');
  const rc = f.reference_class;
  check(rc && typeof rc.n === 'number' && typeof rc.rate === 'number' && rc.ci_low <= rc.rate && rc.rate <= rc.ci_high, `reference class well-formed (${rc && rc.label}, n=${rc && rc.n})`);
  check(Array.isArray(f.feature_attributions), `attributions array (${(f.feature_attributions || []).length})`);
  check(typeof f.model_version === 'string' && f.model_version.length > 0, `model_version present (${f.model_version})`);
  check(f.track_record === null || typeof f.track_record.brier === 'number', 'track_record null or well-formed');

  // ---- 404 unknown ----
  const miss = await req.get(`${BASE}/trials/NCT00000000/forecast`, { headers: hdr });
  check(miss.status() === 404, `unknown trial forecast 404 (${miss.status()})`);

  // ---- as_of point-in-time replay: never a 500 ----
  const old = await req.get(`${BASE}/trials/${nct}/forecast?as_of=2015-01-01`, { headers: hdr });
  check([200, 422].includes(old.status()), `as_of replay handled (200/422, got ${old.status()})`);

  // ---- resolve-outcomes (admin) ----
  const ro = await req.post(`${BASE}/forecast/resolve-outcomes`, { headers: hdr });
  check(ro.status() === 200, `resolve-outcomes 200 (${ro.status()})`);
  const roBody = await ro.json();
  check(typeof roBody.resolved === 'number' || typeof roBody.checked === 'number', `resolve-outcomes reports counts (${JSON.stringify(roBody)})`);

  // ---- UI: trial page shows the PoS card ----
  await page.getByRole('button', { name: /^Intelligence$/ }).click();
  await page.waitForTimeout(1200);
  await page.getByRole('button', { name: /^Trials$/ }).click();
  await page.waitForTimeout(2500);
  await page.locator('tbody tr').first().click();
  await page.waitForTimeout(2500);
  const posCard = await page.getByText(/Probability of success/i).first().isVisible().catch(() => false);
  check(posCard, 'Probability-of-success card visible');
  const pct = await page.getByText(/\d+%/).first().isVisible().catch(() => false);
  check(pct, 'percentage rendered');
  await page.screenshot({ path: `${OUT}/s25-trial-forecast.png`, fullPage: true });
  note('shot s25-trial-forecast');

  note(`\nRESULT: ${fails === 0 ? 'ALL GREEN' : fails + ' FAILURES'}`);
} catch (e) {
  note('FATAL: ' + e.message);
  await page.screenshot({ path: `${OUT}/s25-fatal.png`, fullPage: true }).catch(() => {});
  fails++;
} finally {
  fs.writeFileSync(`${OUT}/trial-forecast-log.txt`, log.join('\n'));
  await browser.close();
  process.exit(fails === 0 ? 0 : 1);
}
