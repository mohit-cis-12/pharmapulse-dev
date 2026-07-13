// Brief (landing) section test: stat cards, What changed, upcoming catalysts,
// Generate brief (LLM), stat-card navigation jumps, View all links.
import { chromium } from '@playwright/test';
import fs from 'fs';
const OUT = 'tests/_auto/shots'; fs.mkdirSync(OUT, { recursive: true });
const log = []; const note = (m) => { log.push(m); console.log(m); };
const BASE = process.env.BASE || 'http://localhost:8000';
const EMAIL = process.env.EMAIL || 'dikshant.b@ciscientists.com';
const PASS = process.env.PASS || 'bhatia@770B2';

const browser = await chromium.launch({ headless: true });
const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
page.on('console', (m) => { if (m.type() === 'error') note('CONSOLE-ERROR: ' + m.text().slice(0, 300)); });
page.on('pageerror', (e) => note('PAGEERROR: ' + e.message));
page.on('response', (r) => { if (r.status() >= 400) note(`HTTP ${r.status()} ${r.request().method()} ${r.url()}`); });
const shot = async (n) => { await page.screenshot({ path: `${OUT}/${n}.png`, fullPage: true }); note('shot ' + n); };

// which top-nav tab is active (text-brand class)?
const activeTab = () => page.evaluate(() => {
  const tabs = Array.from(document.querySelectorAll('header nav button'));
  const a = tabs.find((b) => b.className.includes('text-brand') && !b.className.includes('hover:text-brand'));
  return a ? a.textContent.trim() : null;
});
const backToBrief = async () => {
  await page.getByRole('button', { name: /^Brief$/ }).click();
  await page.getByRole('heading', { name: /^The brief$/i }).waitFor({ timeout: 10000 });
  await page.waitForTimeout(400);
};

let fail = false;
try {
  // ---- login, land on Brief ----
  const briefRespP = page.waitForResponse((r) => r.url().endsWith('/me/brief') && r.request().method() === 'GET', { timeout: 30000 }).catch(() => null);
  await page.goto(BASE, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await page.locator('input[type=email]').fill(EMAIL, { timeout: 20000 });
  await page.locator('input[type=password]').fill(PASS);
  await Promise.all([
    page.waitForResponse((r) => r.url().includes('/auth/login'), { timeout: 30000 }).catch(() => null),
    page.getByRole('button', { name: /^Sign in$/ }).click(),
  ]);
  const briefResp = await briefRespP;
  note('GET /me/brief status=' + (briefResp ? briefResp.status() : 'NO RESPONSE'));
  let data = null;
  if (briefResp && briefResp.status() === 200) data = await briefResp.json();
  if (data) {
    note(`brief payload: since=${data.since} first=${data.is_first_login} pending=${data.pending_review} counts=${JSON.stringify(data.counts)} arts=${data.new_articles.length} sigs=${data.new_signals.length} cats=${data.upcoming_catalysts.length}`);
  } else { fail = true; note('FAIL: no /me/brief data'); }
  await page.waitForTimeout(1200);

  // greeting + since line
  const greeting = await page.locator('h1').first().textContent().catch(() => null);
  note('greeting: ' + greeting);
  const sinceLine = await page.getByText(/what changed since/i).first().textContent().catch(() => null);
  note('since line: ' + sinceLine);

  // ---- stat cards ----
  const cards = [
    ['High-priority news', data?.counts?.high_articles],
    ['New signals', data?.counts?.signals],
    ['Catalysts (14d)', data?.counts?.catalysts_14d],
    ['Awaiting review', data?.pending_review],
  ];
  for (const [label, expected] of cards) {
    const card = page.locator('button', { hasText: label }).first();
    const visible = await card.isVisible().catch(() => false);
    const valTxt = visible ? await card.locator('span').first().textContent().catch(() => null) : null;
    const ok = visible && Number(valTxt) === Number(expected);
    if (!ok) fail = true;
    note(`stat card "${label}": visible=${visible} ui=${valTxt} api=${expected} ${ok ? 'OK' : 'MISMATCH'}`);
  }

  // ---- sections ----
  const sectionOf = (title) => page.locator('div.bg-white.border', { has: page.getByRole('heading', { name: title }) }).first();
  for (const [title, apiList] of [
    [/^What changed$/, data?.new_signals],
    [/^Upcoming catalysts$/, data?.upcoming_catalysts],
    [/^New high-priority coverage$/, data?.new_articles],
  ]) {
    const sec = sectionOf(title);
    const visible = await sec.isVisible().catch(() => false);
    const rows = visible ? await sec.locator('div.divide-y > *').count().catch(() => 0) : 0;
    const emptyTxt = visible ? await sec.getByText(/^No /).first().isVisible().catch(() => false) : false;
    const expected = apiList ? apiList.length : -1;
    const ok = visible && (rows === expected || (expected === 0 && emptyTxt));
    if (!ok) fail = true;
    note(`section ${title}: visible=${visible} rows=${rows} apiItems=${expected} empty=${emptyTxt} ${ok ? 'OK' : 'MISMATCH'}`);
    if (visible && rows > 0) {
      const first = await sec.locator('div.divide-y > *').first().textContent();
      note(`  first row: ${first.trim().replace(/\s+/g, ' ').slice(0, 160)}`);
    }
  }
  await shot('brief-01-landing');

  // ---- Generate brief (LLM) ----
  const genBtn = page.getByRole('button', { name: /Generate brief/i });
  const genVisible = await genBtn.isVisible().catch(() => false);
  note('Generate brief button visible: ' + genVisible);
  if (genVisible) {
    const [narrResp] = await Promise.all([
      page.waitForResponse((r) => r.url().includes('/me/brief/narrative'), { timeout: 120000 }).catch(() => null),
      genBtn.click(),
    ]);
    note('GET /me/brief/narrative status=' + (narrResp ? narrResp.status() : 'NO RESPONSE'));
    let narrBody = null;
    if (narrResp && narrResp.status() === 200) narrBody = await narrResp.json().catch(() => null);
    if (narrBody) note(`narrative: model=${narrBody.model} items=${narrBody.item_count} chars=${(narrBody.narrative || '').length}`);
    await page.waitForTimeout(1000);
    const narrCard = page.locator('div', { has: page.getByRole('heading', { name: /^The brief$/i }) }).last();
    const narrText = await narrCard.locator('p.whitespace-pre-wrap').first().textContent().catch(() => null);
    const regen = await page.getByRole('button', { name: /Regenerate/i }).isVisible().catch(() => false);
    const ok = !!(narrResp && narrResp.status() === 200 && narrText && narrText.length > 40 && regen);
    if (!ok) fail = true;
    note(`narrative rendered: chars=${narrText ? narrText.length : 0} regenBtn=${regen} ${ok ? 'OK' : 'FAIL'}`);
    if (narrText) note('  narrative excerpt: ' + narrText.trim().replace(/\s+/g, ' ').slice(0, 220));
    await shot('brief-02-narrative');
  } else { fail = true; note('FAIL: Generate brief button missing'); }

  // ---- stat-card navigation jumps ----
  const navChecks = [
    ['High-priority news', 'News'],
    ['New signals', 'Intelligence'],
    ['Catalysts (14d)', 'Intelligence'],
    ['Awaiting review', null], // pipeline — no top-nav tab
  ];
  let i = 3;
  for (const [label, expectTab] of navChecks) {
    await page.locator('button', { hasText: label }).first().click();
    await page.waitForTimeout(2500);
    const tab = await activeTab();
    const briefGone = !(await page.getByRole('heading', { name: /^The brief$/i }).isVisible().catch(() => false));
    const ok = briefGone && (expectTab === null ? tab === null : tab === expectTab);
    if (!ok) fail = true;
    note(`stat-nav "${label}" -> activeTab=${tab} briefGone=${briefGone} expected=${expectTab ?? 'pipeline(no tab)'} ${ok ? 'OK' : 'FAIL'}`);
    await shot(`brief-0${i}-statnav-${label.replace(/[^a-z]/gi, '').toLowerCase()}`);
    i++;
    await backToBrief();
  }

  // ---- View all links ----
  const viewAllChecks = [
    [/^What changed$/, 'Intelligence'],
    [/^Upcoming catalysts$/, 'Intelligence'],
    [/^New high-priority coverage$/, 'News'],
  ];
  for (const [title, expectTab] of viewAllChecks) {
    const sec = sectionOf(title);
    await sec.getByRole('button', { name: /View all/i }).click();
    await page.waitForTimeout(2500);
    const tab = await activeTab();
    const ok = tab === expectTab;
    if (!ok) fail = true;
    note(`view-all ${title} -> activeTab=${tab} expected=${expectTab} ${ok ? 'OK' : 'FAIL'}`);
    await shot(`brief-0${i}-viewall-${expectTab.toLowerCase()}-${String(title).replace(/[^a-z]/gi, '').slice(0, 12).toLowerCase()}`);
    i++;
    await backToBrief();
  }

  note('RESULT: ' + (fail ? 'FAIL' : 'PASS'));
} catch (e) {
  fail = true; note('FATAL: ' + e.message);
  await shot('brief-99-fatal').catch(() => {});
} finally {
  fs.writeFileSync(`${OUT}/brief-section-log.txt`, log.join('\n'));
  await browser.close();
  process.exit(fail ? 1 : 0);
}
