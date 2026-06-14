// Registry rename/merge acceptance (scaling P1-A7': non-destructive, alias-based).
// Rename flips the key + records the old key as an alias (no corpus rewrite); merge
// repoints src at dst and disables src. Self-cleaning.
import fs from 'fs';
import { login, BASE } from './lib/login.mjs';

const OUT = 'tests/shots';
fs.mkdirSync(OUT, { recursive: true });
const log = [];
const note = (m) => { log.push(m); console.log(m); };
const OLD = 'ZZREN_OLD', NEW = 'ZZREN_NEW', SRC = 'ZZREN_SRC', DUP = 'ZZREN_DUP';

let fail = false;
let browser, auth, api;
const del = async (k) => { try { await api.delete(`${BASE}/therapy-areas/${k}`, { headers: auth }); } catch {} };
const mk = async (k) => api.post(`${BASE}/therapy-areas`, { headers: auth, data: { key: k, label: k } });

async function cleanup() { for (const k of [SRC, DUP, NEW, OLD]) await del(k); }

try {
  const ctx = await login();
  browser = ctx.browser; auth = ctx.auth; api = ctx.api;
  await cleanup();

  // ── rename OLD -> NEW (alias + label flip; no corpus rewrite) ──
  await mk(OLD);
  const ren = await api.post(`${BASE}/therapy-areas/${OLD}/rename`, { headers: auth, data: { new_key: NEW } });
  const getNew = await api.get(`${BASE}/therapy-areas/${NEW}`, { headers: auth });
  const getOld = await api.get(`${BASE}/therapy-areas/${OLD}`, { headers: auth });
  const renameOk = ren.status() === 200 && getNew.status() === 200 && getOld.status() === 404;
  note(`A7' rename: rename=${ren.status()} new=${getNew.status()} old=${getOld.status()} => ${renameOk}`);

  // ── rename collision -> 409 ──
  await mk(DUP);
  const coll = await api.post(`${BASE}/therapy-areas/${DUP}/rename`, { headers: auth, data: { new_key: NEW } });
  const collisionOk = coll.status() === 409;
  note(`A7' rename collision: ${coll.status()} => ${collisionOk}`);

  // ── merge SRC into NEW (disable-not-delete src) ──
  await mk(SRC);
  const mrg = await api.post(`${BASE}/therapy-areas/${SRC}/merge`, { headers: auth, data: { into: NEW } });
  const getSrc = await api.get(`${BASE}/therapy-areas/${SRC}`, { headers: auth });
  const src = getSrc.status() === 200 ? await getSrc.json() : {};
  const mergeOk = mrg.status() === 200 && src.enabled === false && src.status === 'deprecated';
  note(`A7' merge: merge=${mrg.status()} src.enabled=${src.enabled} src.status=${src.status} => ${mergeOk}`);

  // ── merge-into-self -> 422 ──
  const self = await api.post(`${BASE}/therapy-areas/${NEW}/merge`, { headers: auth, data: { into: NEW } });
  const selfOk = self.status() === 422;
  note(`A7' merge-self rejected: ${self.status()} => ${selfOk}`);

  fail = !(renameOk && collisionOk && mergeOk && selfOk);
  note(`RESULT: rename=${renameOk} collision=${collisionOk} merge=${mergeOk} self=${selfOk} => ${fail ? 'FAIL' : 'PASS'}`);
} catch (e) {
  fail = true;
  note('FATAL: ' + (e && e.message ? e.message : String(e)));
} finally {
  try { await cleanup(); } catch {}
  fs.writeFileSync(`${OUT}/registry-rename-log.txt`, log.join('\n'));
  if (browser) await browser.close();
  process.exit(fail ? 1 : 0);
}
