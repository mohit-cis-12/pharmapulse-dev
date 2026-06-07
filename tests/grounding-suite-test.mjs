// Grounding regression suite across generators (Plan.txt C48).
// Asserts: (1) the Novo battlecard never lists Akero's efruxifermin/SYNCHRONY;
// (2) the Novo entity "So What?" synthesis is equally clean; (3) the grounded-or-
// silent contract — synthesis for a scope with no coverage returns "Insufficient
// signal" rather than fabricating.
import { chromium } from '@playwright/test';
import fs from 'fs';

const OUT = 'tests/shots';
fs.mkdirSync(OUT, { recursive: true });
const log = [];
const note = (m) => { log.push(m); console.log(m); };
const BASE = process.env.BASE || 'http://localhost:8001';
const EMAIL = process.env.EMAIL || 'staging-admin@ciscientists.com';
const PASS = process.env.PASS || 'Staging#Admin1';
const FORBIDDEN = ['efruxifermin', 'synchrony'];

const browser = await chromium.launch({ headless: process.env.HEADED ? false : true });
const page = await browser.newPage();
page.on('pageerror', (e) => note('PAGEERROR: ' + e.message));

let bcClean = false, synClean = false, silent = false, fail = false;

const clean = (md) => FORBIDDEN.every((w) => !(md || '').toLowerCase().includes(w));

try {
  await page.goto(BASE, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await page.locator('input[type=email]').fill(EMAIL, { timeout: 20000 });
  await page.locator('input[type=password]').fill(PASS);
  await Promise.all([
    page.waitForResponse((r) => r.url().includes('/auth/login'), { timeout: 30000 }).catch(() => null),
    page.getByRole('button', { name: /^Sign in$/ }).click(),
  ]);
  await page.waitForTimeout(1500);
  const token = await page.evaluate(() => localStorage.getItem('pharma_ci_token'));
  const auth = { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' };
  const api = page.context().request;

  // (1) Battlecard grounding.
  const bc = await api.post(`${BASE}/entities/company/${encodeURIComponent('Novo Nordisk')}/battlecard`, { headers: auth, timeout: 90000 });
  const bcMd = bc.status() === 200 ? (await bc.json()).markdown : '';
  bcClean = bc.status() === 200 && clean(bcMd);
  note('battlecard clean: ' + bcClean);

  // (2) Entity synthesis grounding.
  const sy = await api.post(`${BASE}/synthesis`, { headers: auth, timeout: 90000, data: { scope_type: 'entity', scope_value: 'Novo Nordisk', entity_type: 'company', days: 180 } });
  const syMd = sy.status() === 200 ? (await sy.json()).markdown : '';
  synClean = sy.status() === 200 && clean(syMd);
  note('entity synthesis clean: ' + synClean);

  // (3) Grounded-or-silent: a scope with no coverage must say "insufficient signal".
  const empty = await api.post(`${BASE}/synthesis`, { headers: auth, timeout: 90000, data: { scope_type: 'indication', scope_value: 'ZZZ_NO_SUCH_INDICATION', days: 14 } });
  const emptyBody = empty.status() === 200 ? await empty.json() : {};
  silent = (emptyBody.markdown || '').toLowerCase().includes('insufficient signal') && (emptyBody.article_count === 0);
  note(`grounded-or-silent on empty scope: ${silent} (article_count=${emptyBody.article_count})`);

  fail = !(bcClean && synClean && silent);
  note(`RESULT: battlecard=${bcClean} synthesis=${synClean} silent=${silent} => ${fail ? 'FAIL' : 'PASS'}`);
} catch (e) {
  fail = true;
  note('FATAL: ' + e.message);
} finally {
  fs.writeFileSync(`${OUT}/grounding-suite-log.txt`, log.join('\n'));
  await browser.close();
  process.exit(fail ? 1 : 0);
}
