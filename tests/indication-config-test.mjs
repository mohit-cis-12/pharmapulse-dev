// De-hardcode P1-C1/C2/C3: the per-feed config gates (recipients / filter / views)
// now follow the registry, not a literal {MASH,AUD,ALD} set. An ENABLED indication's
// config pages return 200; DISABLING it makes them 404 — with no deploy. Self-cleaning.
import fs from 'fs';
import { login, BASE } from './lib/login.mjs';

const OUT = 'tests/shots';
fs.mkdirSync(OUT, { recursive: true });
const log = [];
const note = (m) => { log.push(m); console.log(m); };
const KEY = 'ZZCFG';

// (label, path-template) for the three gated config surfaces.
const surfaces = (k) => [
  ['recipients', `${BASE}/feeds/${k}/recipients`],
  ['filter', `${BASE}/feeds/${k}/filter`],
  ['views', `${BASE}/feed/${k}/views`],
];

let fail = false;
let browser, auth, api;
const status = async (url) => (await api.get(url, { headers: auth })).status();
const del = async () => { try { await api.delete(`${BASE}/therapy-areas/${KEY}`, { headers: auth }); } catch {} };

try {
  const ctx = await login();
  browser = ctx.browser; auth = ctx.auth; api = ctx.api;
  await del();

  // (1) enabled default (MASH): all three config surfaces reachable.
  const mashCodes = await Promise.all(surfaces('MASH').map(([, u]) => status(u)));
  const mashOk = mashCodes.every((c) => c === 200);
  note(`enabled MASH config surfaces: ${mashCodes.join('/')} => ${mashOk}`);

  // (2) a freshly-enabled new indication's config pages are reachable (was 404 before).
  await api.post(`${BASE}/therapy-areas`, { headers: auth, data: { key: KEY, label: 'Cfg Test', enabled: true } });
  const enCodes = await Promise.all(surfaces(KEY).map(([, u]) => status(u)));
  const enabledOk = enCodes.every((c) => c === 200);
  note(`enabled ${KEY} config surfaces: ${enCodes.join('/')} => ${enabledOk}`);

  // (3) disable it -> the same surfaces 404 (propagates via the registry cache, no deploy).
  await api.patch(`${BASE}/therapy-areas/${KEY}`, { headers: auth, data: { enabled: false } });
  const disCodes = await Promise.all(surfaces(KEY).map(([, u]) => status(u)));
  const disabledOk = disCodes.every((c) => c === 404);
  note(`disabled ${KEY} config surfaces: ${disCodes.join('/')} => ${disabledOk}`);

  fail = !(mashOk && enabledOk && disabledOk);
  note(`RESULT: enabledMASH=${mashOk} enabledNew=${enabledOk} disabled404=${disabledOk} => ${fail ? 'FAIL' : 'PASS'}`);
} catch (e) {
  fail = true;
  note('FATAL: ' + (e && e.message ? e.message : String(e)));
} finally {
  try { await del(); } catch {}
  fs.writeFileSync(`${OUT}/indication-config-log.txt`, log.join('\n'));
  if (browser) await browser.close();
  process.exit(fail ? 1 : 0);
}
