// P1 gate: a brand-new indication added via the API is accepted EVERYWHERE within
// the cache window — config (C1/C2/C3), the screener facet (C7), the dashboard
// breakdown (C4), the registry — with no code change and no deploy. Self-cleaning.
import fs from 'fs';
import { login, BASE } from './lib/login.mjs';

const OUT = 'tests/shots';
fs.mkdirSync(OUT, { recursive: true });
const log = [];
const note = (m) => { log.push(m); console.log(m); };
const KEY = 'ZZONBOARD';

let fail = false;
let browser, auth, api;
const status = async (url) => (await api.get(url, { headers: auth })).status();
const del = async () => { try { await api.delete(`${BASE}/therapy-areas/${KEY}`, { headers: auth }); } catch {} };

try {
  const ctx = await login();
  browser = ctx.browser; auth = ctx.auth; api = ctx.api;
  await del();

  // Onboard a brand-new indication via the API (registry only — no code, no deploy).
  const created = await api.post(`${BASE}/therapy-areas`, {
    headers: auth,
    data: { key: KEY, label: 'Onboard Test', enabled: true, ct_gov_query: 'psoriasis', keyword_terms: ['psoriasis'] },
  });
  note(`create status: ${created.status()}`);

  // It is accepted everywhere de-hardcoded, within the cache window (the POST bumps
  // the registry version, so propagation is effectively immediate).
  const inRegistry = (await api.get(`${BASE}/therapy-areas`, { headers: auth }).then((r) => r.json()))
    .some((a) => a.key === KEY);
  const cfgCodes = await Promise.all([
    status(`${BASE}/feeds/${KEY}/recipients`),
    status(`${BASE}/feeds/${KEY}/filter`),
    status(`${BASE}/feed/${KEY}/views`),
  ]);
  const cfgOk = cfgCodes.every((c) => c === 200);
  const schema = await api.get(`${BASE}/screen/schema/trial`, { headers: auth }).then((r) => r.json());
  const fields = Array.isArray(schema) ? schema : (schema.fields || []);
  const facetOk = ((fields.find((f) => f.name === 'indication') || {}).values || []).includes(KEY);
  const dash = await api.get(`${BASE}/dashboard/stats`, { headers: auth }).then((r) => r.json());
  const dashOk = Object.keys(dash.review_queue_by_indication || {}).includes(KEY);

  // The Home screen feed set is registry-driven — the new indication must get a card.
  const home = await api.get(`${BASE}/feed/home`, { headers: auth }).then((r) => r.json());
  const feedOk = (home.feeds || []).some((f) => f.indication === KEY);

  note(`registry=${inRegistry} config(recip/filter/views)=${cfgCodes.join('/')} facet=${facetOk} dashboard=${dashOk} feedHome=${feedOk}`);

  fail = !(created.status() === 201 && inRegistry && cfgOk && facetOk && dashOk && feedOk);
  note(`RESULT: created=${created.status() === 201} registry=${inRegistry} config=${cfgOk} ` +
       `facet=${facetOk} dashboard=${dashOk} feedHome=${feedOk} => ${fail ? 'FAIL' : 'PASS'}`);
} catch (e) {
  fail = true;
  note('FATAL: ' + (e && e.message ? e.message : String(e)));
} finally {
  try { await del(); } catch {}
  fs.writeFileSync(`${OUT}/indication-onboard-log.txt`, log.join('\n'));
  if (browser) await browser.close();
  process.exit(fail ? 1 : 0);
}
