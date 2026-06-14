// Registry admin API acceptance (scaling P1 Group A: A4 list/filter + single-fetch,
// A6 key validation, A8 disable-vs-delete). Self-cleaning: removes its throwaway TA.
import fs from 'fs';
import { login, BASE } from './lib/login.mjs';

const OUT = 'tests/shots';
fs.mkdirSync(OUT, { recursive: true });
const log = [];
const note = (m) => { log.push(m); console.log(m); };
const KEY = 'ZZTEST_GA';

let fail = false;
let browser, auth, api;

async function cleanup() {
  try { await api.delete(`${BASE}/therapy-areas/${KEY}`, { headers: auth }); } catch {}
}

try {
  const ctx = await login();
  browser = ctx.browser; auth = ctx.auth; api = ctx.api;
  await cleanup(); // in case a prior run left it

  // ── A6: key validation ──
  const bad1 = await api.post(`${BASE}/therapy-areas`, { headers: auth, data: { key: 'ALL' } });
  const bad2 = await api.post(`${BASE}/therapy-areas`, { headers: auth, data: { key: 'breast cancer' } });
  const good = await api.post(`${BASE}/therapy-areas`, { headers: auth, data: { key: KEY, label: 'GA Test', ct_gov_query: 'obesity' } });
  const a6 = bad1.status() === 422 && bad2.status() === 422 && good.status() === 201;
  note(`A6 key-validation: reserved 'ALL'=${bad1.status()} space=${bad2.status()} valid=${good.status()} => ${a6}`);

  // POST creates a DRAFT (A8)
  const created = good.status() === 201 ? await good.json() : {};
  const isDraft = created.onboarding_status === 'draft';
  note(`A8 new TA is a draft: ${isDraft} (onboarding_status=${created.onboarding_status})`);

  // ── A4: single fetch + filters + pagination ──
  const single = await api.get(`${BASE}/therapy-areas/${KEY}`, { headers: auth });
  const singleOk = single.status() === 200 && (await single.json()).key === KEY;
  const qRes = await api.get(`${BASE}/therapy-areas?q=zztest`, { headers: auth });
  const qOk = (qRes.status() === 200 ? await qRes.json() : []).some((a) => a.key === KEY);
  const limRes = await api.get(`${BASE}/therapy-areas?limit=1`, { headers: auth });
  const limOk = (limRes.status() === 200 ? await limRes.json() : []).length <= 1;
  const tierRes = await api.get(`${BASE}/therapy-areas?tier=standard`, { headers: auth });
  const tierOk = (tierRes.status() === 200 ? await tierRes.json() : []).every((a) => a.activity_tier === 'standard');
  const a4 = singleOk && qOk && limOk && tierOk;
  note(`A4 list/filter: single=${singleOk} q=${qOk} limit=${limOk} tier=${tierOk} => ${a4}`);

  // ── A8: disable-vs-delete ──
  // draft + no deps -> deletable
  const del1 = await api.delete(`${BASE}/therapy-areas/${KEY}`, { headers: auth });
  const delDraftOk = del1.status() === 200;
  // recreate, activate -> NOT deletable (409)
  await api.post(`${BASE}/therapy-areas`, { headers: auth, data: { key: KEY, label: 'GA Test' } });
  await api.patch(`${BASE}/therapy-areas/${KEY}`, { headers: auth, data: { onboarding_status: 'active' } });
  const del2 = await api.delete(`${BASE}/therapy-areas/${KEY}`, { headers: auth });
  const activeBlocked = del2.status() === 409;
  // back to draft -> deletable again (cleanup)
  await api.patch(`${BASE}/therapy-areas/${KEY}`, { headers: auth, data: { onboarding_status: 'draft' } });
  const del3 = await api.delete(`${BASE}/therapy-areas/${KEY}`, { headers: auth });
  const draftDeletableAgain = del3.status() === 200;
  const a8 = delDraftOk && activeBlocked && draftDeletableAgain;
  note(`A8 disable-vs-delete: draft-del=${del1.status()} active-blocked=${del2.status()} redraft-del=${del3.status()} => ${a8}`);

  fail = !(a6 && isDraft && a4 && a8);
  note(`RESULT: A6=${a6} draft=${isDraft} A4=${a4} A8=${a8} => ${fail ? 'FAIL' : 'PASS'}`);
} catch (e) {
  fail = true;
  note('FATAL: ' + (e && e.message ? e.message : String(e)));
} finally {
  try { await cleanup(); } catch {}
  fs.writeFileSync(`${OUT}/registry-admin-log.txt`, log.join('\n'));
  if (browser) await browser.close();
  process.exit(fail ? 1 : 0);
}
