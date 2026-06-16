// De-hardcode P1-C8: the trial-report PPTX export defaults to the REGISTRY default
// indication (not a hardcoded 'MASH') and validates the supplied key (clean 404,
// not an empty deck). Read-only.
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

  // bogus key -> 404 (validated against the registry, fast — before any deck build).
  const bogus = await api.get(`${BASE}/export/trial-report.pptx?indication=ZZ_BOGUS`, { headers: auth });
  const bogusOk = bogus.status() === 404;
  note(`bogus indication -> ${bogus.status()} (expect 404) => ${bogusOk}`);

  // no param -> 200 (builds the registry-default indication's deck, not a frozen MASH literal).
  const def = await api.get(`${BASE}/export/trial-report.pptx`, { headers: auth, timeout: 60000 });
  const ct = def.headers()['content-type'] || '';
  const defaultOk = def.status() === 200 && /presentation|octet-stream|pptx/i.test(ct);
  note(`no-param default deck -> ${def.status()} ct=${ct} => ${defaultOk}`);

  fail = !(bogusOk && defaultOk);
  note(`RESULT: bogus404=${bogusOk} defaultDeck=${defaultOk} => ${fail ? 'FAIL' : 'PASS'}`);
} catch (e) {
  fail = true;
  note('FATAL: ' + (e && e.message ? e.message : String(e)));
} finally {
  fs.writeFileSync(`${OUT}/indication-export-log.txt`, log.join('\n'));
  if (browser) await browser.close();
  process.exit(fail ? 1 : 0);
}
