// Phase-0 (scaling plan) bring-up acceptance — the redeploy-free API smoke.
//
// The authoritative Phase-0 proof is the clean-bring-up GATE (ci/phase0_clean_bringup.sh):
// on a FRESH volume the 39-table schema + FKs + keystone + view + seed come up clean
// and idempotent. THIS Playwright test is the running-app companion: it asserts the
// seeded registry is the 3 defaults and the landscape-sync precondition holds (3
// ENABLED areas, so the sync iterates 3 not 0 — part-0 acceptance step 6), proving
// seed_therapy_areas.py unblocked the FK parents that every later phase stands on.
//
// Runs against BASE (staging :8001 by default). Self-cleaning: read-only, mutates
// nothing.
import fs from 'fs';
import { login, BASE } from './lib/login.mjs';

const OUT = 'tests/shots';
fs.mkdirSync(OUT, { recursive: true });
const log = [];
const note = (m) => { log.push(m); console.log(m); };

let fail = false;
let browser;
try {
  const ctx = await login();
  browser = ctx.browser;
  const { auth, api } = ctx;

  // (1) The registry is seeded with exactly the 3 defaults, all is_default=true.
  const r = await api.get(`${BASE}/therapy-areas`, { headers: auth });
  const areas = r.status() === 200 ? await r.json() : [];
  const byKey = Object.fromEntries(areas.map((a) => [a.key, a]));
  const defaults = ['MASH', 'AUD', 'ALD'];
  const seeded = defaults.every((k) => byKey[k]);
  const allDefault = defaults.every((k) => byKey[k] && byKey[k].is_default === true);
  note(`defaults present (MASH/AUD/ALD): ${seeded}`);
  note(`all 3 carry is_default=true: ${allDefault}`);

  // (2) Landscape-sync precondition: the 3 defaults are ENABLED, so the sync's
  //     `where(TherapyArea.enabled.is_(True))` iterates 3, never 0.
  const enabledDefaults = defaults.filter((k) => byKey[k] && byKey[k].enabled === true).length;
  const enabledTotal = areas.filter((a) => a.enabled).length;
  note(`enabled defaults: ${enabledDefaults}/3 ; enabled total: ${enabledTotal}`);
  const syncIteratesNonZero = enabledTotal >= 3;

  fail = !(seeded && allDefault && enabledDefaults === 3 && syncIteratesNonZero);
  note(`RESULT: seeded=${seeded} allDefault=${allDefault} enabledDefaults=${enabledDefaults} ` +
       `syncIteratesNonZero=${syncIteratesNonZero} => ${fail ? 'FAIL' : 'PASS'}`);
} catch (e) {
  fail = true;
  note('FATAL: ' + (e && e.message ? e.message : String(e)));
} finally {
  fs.writeFileSync(`${OUT}/phase0-bringup-log.txt`, log.join('\n'));
  if (browser) await browser.close();
  process.exit(fail ? 1 : 0);
}
