// De-hardcode P1-C4/C7: the dashboard review-queue breakdown and the trial-screener
// `indication` facet vocab follow the registry. Disabling an indication makes it drop
// from BOTH read surfaces with no deploy; re-enabling restores it. Self-cleaning.
import fs from 'fs';
import { login, BASE } from './lib/login.mjs';

const OUT = 'tests/shots';
fs.mkdirSync(OUT, { recursive: true });
const log = [];
const note = (m) => { log.push(m); console.log(m); };

const schemaIndicationValues = async (api, auth) => {
  const r = await api.get(`${BASE}/screen/schema/trial`, { headers: auth });
  const j = r.status() === 200 ? await r.json() : {};
  const fields = Array.isArray(j) ? j : (j.fields || j.schema || []);
  const ind = fields.find((f) => f.name === 'indication');
  return (ind && ind.values) || [];
};
const dashboardIndicationKeys = async (api, auth) => {
  const r = await api.get(`${BASE}/dashboard/stats`, { headers: auth });
  const j = r.status() === 200 ? await r.json() : {};
  return Object.keys(j.review_queue_by_indication || {});
};

let fail = false;
let browser, auth, api;
const setEnabled = async (k, v) => api.patch(`${BASE}/therapy-areas/${k}`, { headers: auth, data: { enabled: v } });

try {
  const ctx = await login();
  browser = ctx.browser; auth = ctx.auth; api = ctx.api;

  // before: AUD present on both surfaces
  const sBefore = await schemaIndicationValues(api, auth);
  const dBefore = await dashboardIndicationKeys(api, auth);
  const presentBefore = sBefore.includes('AUD') && dBefore.includes('AUD');
  note(`before disable: screener.values=${JSON.stringify(sBefore)} dashboard.keys=${JSON.stringify(dBefore)} => AUD present=${presentBefore}`);

  // disable AUD -> drops from both
  await setEnabled('AUD', false);
  const sAfter = await schemaIndicationValues(api, auth);
  const dAfter = await dashboardIndicationKeys(api, auth);
  const goneAfter = !sAfter.includes('AUD') && !dAfter.includes('AUD');
  note(`after disable AUD: screener=${JSON.stringify(sAfter)} dashboard=${JSON.stringify(dAfter)} => AUD gone=${goneAfter}`);

  // re-enable -> returns
  await setEnabled('AUD', true);
  const sBack = await schemaIndicationValues(api, auth);
  const dBack = await dashboardIndicationKeys(api, auth);
  const backOk = sBack.includes('AUD') && dBack.includes('AUD');
  note(`after re-enable: AUD back=${backOk}`);

  fail = !(presentBefore && goneAfter && backOk);
  note(`RESULT: present=${presentBefore} disabledDrops=${goneAfter} reenableRestores=${backOk} => ${fail ? 'FAIL' : 'PASS'}`);
} catch (e) {
  fail = true;
  note('FATAL: ' + (e && e.message ? e.message : String(e)));
} finally {
  try { await setEnabled('AUD', true); } catch {}  // never leave AUD disabled
  fs.writeFileSync(`${OUT}/indication-readsurface-log.txt`, log.join('\n'));
  if (browser) await browser.close();
  process.exit(fail ? 1 : 0);
}
