// Slice 4.3 test — Export engine: XLSX screens + PPTX trial report (P092-S001).
// API: /export/screen.xlsx streams a real workbook (PK zip magic, sane size);
//      /export/trial-report.pptx streams a real deck; invalid entity 422.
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

const browser = await chromium.launch({ headless: true });
const page = await browser.newPage();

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

  // ---- XLSX screen export ----
  const x = await req.post(`${BASE}/export/screen.xlsx`, { headers: hdr, data: { entity_type: 'trial', filter: { op: 'and', children: [{ field: 'indication', op: 'eq', value: 'MASH' }] }, sort: [{ field: 'primary_completion_date', dir: 'asc' }] }, timeout: 120000 });
  check(x.status() === 200, `screen.xlsx 200 (${x.status()})`);
  check((x.headers()['content-type'] || '').includes('spreadsheetml'), 'xlsx content type');
  check((x.headers()['content-disposition'] || '').includes('.xlsx'), 'attachment filename');
  const xbuf = await x.body();
  check(xbuf.length > 4000 && xbuf[0] === 0x50 && xbuf[1] === 0x4b, `xlsx is a real zip (PK, ${xbuf.length} bytes)`);
  fs.writeFileSync(`${OUT}/s43-screen.xlsx`, xbuf);

  // ---- investigator export too (second registered entity) ----
  const xi = await req.post(`${BASE}/export/screen.xlsx`, { headers: hdr, data: { entity_type: 'investigator', filter: null, sort: [] }, timeout: 120000 });
  check(xi.status() === 200, `investigator screen.xlsx 200 (${xi.status()})`);

  // ---- PPTX trial report ----
  const p = await req.get(`${BASE}/export/trial-report.pptx?indication=MASH`, { headers: hdr, timeout: 180000 });
  check(p.status() === 200, `trial-report.pptx 200 (${p.status()})`);
  check((p.headers()['content-type'] || '').includes('presentationml'), 'pptx content type');
  const pbuf = await p.body();
  check(pbuf.length > 10000 && pbuf[0] === 0x50 && pbuf[1] === 0x4b, `pptx is a real zip (PK, ${pbuf.length} bytes)`);
  fs.writeFileSync(`${OUT}/s43-trial-report.pptx`, pbuf);

  // ---- validation ----
  const bad = await req.post(`${BASE}/export/screen.xlsx`, { headers: hdr, data: { entity_type: 'no_such_entity', filter: null } });
  check([404, 422].includes(bad.status()), `bad entity rejected (${bad.status()})`);

  note(`\nRESULT: ${fails === 0 ? 'ALL GREEN' : fails + ' FAILURES'}`);
} catch (e) {
  note('FATAL: ' + e.message);
  fails++;
} finally {
  fs.writeFileSync(`${OUT}/export-engine-log.txt`, log.join('\n'));
  await browser.close();
  process.exit(fails === 0 ? 0 : 1);
}
