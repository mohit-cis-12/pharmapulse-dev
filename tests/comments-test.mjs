// API + UI test for article comments (Plan.txt D58).
import { chromium } from '@playwright/test';
import fs from 'fs';

const OUT = 'tests/shots';
fs.mkdirSync(OUT, { recursive: true });
const log = [];
const note = (m) => { log.push(m); console.log(m); };
const BASE = process.env.BASE || 'http://localhost:8001';
const EMAIL = process.env.EMAIL || 'staging-admin@ciscientists.com';
const PASS = process.env.PASS || 'Staging#Admin1';
const TEXT = 'Automated test note ' + Date.now();

const browser = await chromium.launch({ headless: process.env.HEADED ? false : true });
const page = await browser.newPage({ viewport: { width: 1440, height: 950 } });
page.on('pageerror', (e) => note('PAGEERROR: ' + e.message));
const shot = async (n) => { await page.screenshot({ path: `${OUT}/${n}.png`, fullPage: true }); note('shot ' + n); };

let postStatus = null, isMine = false, listed = false, emptyStatus = null, uiHeading = false, fail = false;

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

  // A real article id from the MASH feed.
  const f = await api.get(`${BASE}/feed/MASH?limit=1`, { headers: auth });
  const items = f.status() === 200 ? (await f.json()).items || [] : [];
  const articleId = items[0]?.article_id;
  note('article id: ' + articleId);
  if (!articleId) throw new Error('no article in MASH feed to comment on');

  // Post a comment.
  const p = await api.post(`${BASE}/articles/${articleId}/comments`, { headers: auth, data: { body: TEXT } });
  postStatus = p.status();
  const pb = postStatus === 201 ? await p.json() : {};
  isMine = !!pb.is_mine;
  note(`post status=${postStatus} is_mine=${isMine} author=${pb.author_name}`);

  // List — the new comment must be present.
  const l = await api.get(`${BASE}/articles/${articleId}/comments`, { headers: auth });
  const list = l.status() === 200 ? await l.json() : [];
  listed = list.some((c) => c.body === TEXT);
  note(`list count=${list.length} contains_new=${listed}`);

  // Empty body rejected.
  const e = await api.post(`${BASE}/articles/${articleId}/comments`, { headers: auth, data: { body: '   ' } });
  emptyStatus = e.status();
  note('empty body status (expect 422): ' + emptyStatus);

  // UI best-effort: open the News tab, open an article, see the Comments section.
  try {
    await page.getByRole('button', { name: /^News$/ }).click({ timeout: 8000 });
    await page.waitForTimeout(1500);
    await page.getByText(/MASH/i).first().click({ timeout: 6000 }).catch(() => {});
    await page.waitForTimeout(1500);
    // Click the first article headline in the feed rail / list.
    await page.locator('p.line-clamp-2, h1, h2, a').filter({ hasText: /./ }).first().click({ timeout: 5000 }).catch(() => {});
    await page.waitForTimeout(1500);
    uiHeading = await page.getByRole('heading', { name: /^Comments/i }).isVisible().catch(() => false);
  } catch { /* best-effort */ }
  note('UI comments heading visible: ' + uiHeading);
  await shot('comments-01');

  fail = !(postStatus === 201 && isMine && listed && emptyStatus === 422);
  note(`RESULT: post=${postStatus} mine=${isMine} listed=${listed} empty=${emptyStatus} ui=${uiHeading} => ${fail ? 'FAIL' : 'PASS'}`);
} catch (e) {
  fail = true;
  note('FATAL: ' + e.message);
  await shot('comments-99-fatal');
} finally {
  fs.writeFileSync(`${OUT}/comments-log.txt`, log.join('\n'));
  await browser.close();
  process.exit(fail ? 1 : 0);
}
