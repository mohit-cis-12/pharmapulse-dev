// API + UI test for collections / decks + shareable links (Plan.txt D59).
import { chromium } from '@playwright/test';
import fs from 'fs';
const OUT = 'tests/shots'; fs.mkdirSync(OUT, { recursive: true });
const log = []; const note = (m) => { log.push(m); console.log(m); };
const BASE = process.env.BASE || 'http://localhost:8001';
const EMAIL = process.env.EMAIL || 'staging-admin@ciscientists.com';
const PASS = process.env.PASS || 'Staging#Admin1';
const NAME = 'TEST deck ' + Date.now();
const browser = await chromium.launch({ headless: process.env.HEADED ? false : true });
const page = await browser.newPage({ viewport: { width: 1440, height: 950 } });
page.on('pageerror', (e) => note('PAGEERROR: ' + e.message));
const shot = async (n) => { await page.screenshot({ path: `${OUT}/${n}.png`, fullPage: true }); note('shot ' + n); };
let created = null, added = null, sharedNoAuth = null, sharedHasItem = false, uiShows = false, fail = false, cid = '';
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

  const f = await api.get(`${BASE}/feed/MASH?limit=1`, { headers: auth });
  const articleId = (f.status() === 200 ? (await f.json()).items : [])[0]?.article_id;

  const c = await api.post(`${BASE}/collections`, { headers: auth, data: { name: NAME } });
  created = c.status();
  const cb = created === 201 ? await c.json() : {};
  cid = cb.id; const token2 = cb.share_token;
  note(`create=${created} id=${cid} share_token=${token2?.slice(0, 8)}…`);

  if (cid && articleId) {
    const a = await api.post(`${BASE}/collections/${cid}/items`, { headers: auth, data: { article_id: articleId, title: 'test item' } });
    added = a.status();
  }
  note('add item status: ' + added);

  // Public read-only share — NO auth header.
  const sh = await api.get(`${BASE}/collections/shared/${token2}`, { headers: {} });
  sharedNoAuth = sh.status();
  const shb = sharedNoAuth === 200 ? await sh.json() : { items: [] };
  sharedHasItem = (shb.items || []).length > 0;
  note(`shared(no-auth)=${sharedNoAuth} items=${(shb.items || []).length}`);

  // UI: Competitors -> Collections.
  await page.getByRole('button', { name: /^Competitors$/ }).click({ timeout: 10000 });
  await page.waitForTimeout(1000);
  await page.getByRole('button', { name: /^Collections$/ }).click({ timeout: 8000 }).catch(() => {});
  await page.waitForResponse((x) => x.url().endsWith('/collections'), { timeout: 15000 }).catch(() => null);
  await page.waitForTimeout(1200);
  uiShows = await page.getByText(NAME).first().isVisible().catch(() => false);
  note('collection visible in UI: ' + uiShows);
  await shot('collections-01');

  if (cid) await api.delete(`${BASE}/collections/${cid}`, { headers: auth }).catch(() => {});

  fail = !(created === 201 && added === 201 && sharedNoAuth === 200 && sharedHasItem && uiShows);
  note(`RESULT: create=${created} add=${added} shared=${sharedNoAuth} item=${sharedHasItem} ui=${uiShows} => ${fail ? 'FAIL' : 'PASS'}`);
} catch (e) { fail = true; note('FATAL: ' + e.message); await shot('collections-99-fatal'); }
finally { fs.writeFileSync(`${OUT}/collections-log.txt`, log.join('\n')); await browser.close(); process.exit(fail ? 1 : 0); }
