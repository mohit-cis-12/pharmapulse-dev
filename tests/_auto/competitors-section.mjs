// Competitors section audit: browse list, entity profile, battlecard (LLM),
// Insights tab (coverage quality, momentum, share-of-voice, weekly, event types),
// asset profile (trials/catalysts/rivals), watchlist + collections render,
// /landscape/compare API. Read-and-render + LLM generation only.
import { chromium } from '@playwright/test';
import fs from 'fs';

const OUT = 'tests/_auto/shots';
fs.mkdirSync(OUT, { recursive: true });
const log = [];
const note = (m) => { log.push(m); console.log(m); };
const BASE = process.env.BASE || 'http://localhost:8000';
const EMAIL = 'dikshant.b@ciscientists.com';
const PASS = 'bhatia@770B2';

const browser = await chromium.launch({ headless: true });
const page = await browser.newPage({ viewport: { width: 1440, height: 950 } });
page.on('console', (m) => { if (m.type() === 'error') note('CONSOLE-ERR: ' + m.text().slice(0, 300)); });
page.on('pageerror', (e) => note('PAGEERROR: ' + e.message));
page.on('response', (r) => { if (r.status() >= 400) note(`HTTP ${r.status()} ${r.request().method()} ${r.url()}`); });
const shot = async (n) => { await page.screenshot({ path: `${OUT}/${n}.png`, fullPage: true }); note('shot ' + n); };

try {
  // ── login ──
  await page.goto(BASE, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await page.locator('input[type=email]').fill(EMAIL, { timeout: 20000 });
  await page.locator('input[type=password]').fill(PASS);
  await Promise.all([
    page.waitForResponse((r) => r.url().includes('/auth/login'), { timeout: 30000 }).catch(() => null),
    page.getByRole('button', { name: /^Sign in$/ }).click(),
  ]);
  await page.waitForTimeout(1800);
  const token = await page.evaluate(() => localStorage.getItem('pharma_ci_token'));
  note('login token: ' + (token ? 'OK' : 'MISSING'));
  const auth = { Authorization: `Bearer ${token}` };
  const api = page.context().request;

  // ── 1. Competitors tab → Browse companies ──
  const [entResp] = await Promise.all([
    page.waitForResponse((r) => r.url().includes('/entities?') && r.request().method() === 'GET', { timeout: 20000 }).catch(() => null),
    page.getByRole('button', { name: /^Competitors$/ }).click({ timeout: 10000 }),
  ]);
  note(`GET /entities (companies) status=${entResp ? entResp.status() : 'none'}`);
  await page.waitForTimeout(1200);
  const companyCards = await page.locator('div.grid > div').count();
  note(`company cards rendered: ${companyCards}`);
  const firstCompany = await page.locator('div.grid > div button.text-left p').first().textContent().catch(() => null);
  note(`first company: ${firstCompany}`);
  await shot('comp-01-browse-companies');

  // toggle non-commercial (read-only list param)
  const [ncResp] = await Promise.all([
    page.waitForResponse((r) => r.url().includes('include_noncommercial=true'), { timeout: 15000 }).catch(() => null),
    page.getByRole('button', { name: /Companies only/ }).click({ timeout: 5000 }).catch(() => null),
  ]);
  await page.waitForTimeout(900);
  const ncCards = await page.locator('div.grid > div').count();
  note(`non-commercial toggle status=${ncResp ? ncResp.status() : 'none'} cards=${ncCards}`);
  await page.getByRole('button', { name: /Showing non-commercial/ }).click({ timeout: 5000 }).catch(() => null);
  await page.waitForTimeout(800);

  // search
  await page.getByPlaceholder('Search…').fill('novo');
  await page.waitForTimeout(1300);
  const searchCards = await page.locator('div.grid > div').count();
  const searchFirst = await page.locator('div.grid > div button.text-left p').first().textContent().catch(() => null);
  note(`search "novo": ${searchCards} cards, first=${searchFirst}`);
  await shot('comp-02-search');
  await page.getByPlaceholder('Search…').fill('');
  await page.waitForTimeout(1200);

  // products + molecules tabs
  await page.getByRole('button', { name: /^Products$/ }).click();
  await page.waitForTimeout(1300);
  const prodCards = await page.locator('div.grid > div').count();
  const firstProduct = await page.locator('div.grid > div button.text-left p').first().textContent().catch(() => null);
  note(`product cards: ${prodCards}, first=${firstProduct}`);
  await shot('comp-03-products');
  await page.getByRole('button', { name: /^Molecules$/ }).click();
  await page.waitForTimeout(1300);
  const molCards = await page.locator('div.grid > div').count();
  const firstMol = await page.locator('div.grid > div button.text-left p').first().textContent().catch(() => null);
  note(`molecule cards: ${molCards}, first=${firstMol}`);
  await shot('comp-04-molecules');

  // ── 2. Company entity profile ──
  await page.getByRole('button', { name: /^Companies$/ }).click();
  await page.waitForTimeout(1300);
  const [detResp] = await Promise.all([
    page.waitForResponse((r) => /\/entities\/company\/[^/]+$/.test(r.url().split('?')[0]), { timeout: 20000 }).catch(() => null),
    page.locator('div.grid > div button.text-left').first().click(),
  ]);
  note(`entity detail status=${detResp ? detResp.status() : 'none'} url=${detResp ? detResp.url() : ''}`);
  await page.waitForTimeout(1500);
  const detailName = await page.locator('h1').first().textContent().catch(() => null);
  const hasCoverage = await page.getByText('Recent coverage').isVisible().catch(() => false);
  const coverageRows = await page.locator('div.space-y-2 > div.bg-white.border').count();
  const hasEventBreakdown = await page.getByText('By event type').first().isVisible().catch(() => false);
  const hasLatestSignal = await page.getByText('Latest signal').isVisible().catch(() => false);
  note(`profile: name=${detailName} coverage=${hasCoverage} rows=${coverageRows} eventBreakdown=${hasEventBreakdown} latestSignal=${hasLatestSignal}`);
  await shot('comp-05-company-profile');

  // ── 3. Battlecard (LLM) ──
  const [bcResp] = await Promise.all([
    page.waitForResponse((r) => r.url().includes('/battlecard'), { timeout: 150000 }).catch(() => null),
    page.getByRole('button', { name: /Battlecard/ }).click(),
  ]);
  note(`battlecard status=${bcResp ? bcResp.status() : 'TIMEOUT'}`);
  if (bcResp && bcResp.status() === 200) {
    const body = await bcResp.json().catch(() => null);
    note(`battlecard model=${body?.model} articles=${body?.article_count} md_len=${body?.markdown?.length}`);
  } else if (bcResp) {
    note('battlecard body: ' + (await bcResp.text().catch(() => '')).slice(0, 400));
  }
  await page.waitForTimeout(1500);
  const bcVisible = await page.getByRole('heading', { name: /^Battlecard$/ }).isVisible().catch(() => false)
    || await page.getByText(/Generated from \d+ recent items/).isVisible().catch(() => false);
  note('battlecard panel rendered: ' + bcVisible);
  await shot('comp-06-battlecard');

  // ── 4. So What? (entity synthesis, LLM) ──
  const [swResp] = await Promise.all([
    page.waitForResponse((r) => r.url().includes('/synthesis'), { timeout: 150000 }).catch(() => null),
    page.getByRole('button', { name: /So What\?/ }).click(),
  ]);
  note(`so-what synthesis status=${swResp ? swResp.status() : 'TIMEOUT'}`);
  await page.waitForTimeout(1500);
  await shot('comp-07-sowhat');

  // ── 5. Insights tab ──
  await page.getByRole('button', { name: /Back to all/ }).click();
  await page.waitForTimeout(800);
  const insightUrls = {};
  const insightListener = (r) => {
    const u = r.url();
    if (u.includes('/analytics/competitive')) insightUrls.competitive = r.status();
    if (u.includes('/analytics/momentum')) insightUrls.momentum = r.status();
    if (u.includes('/analytics/coverage-quality')) insightUrls.quality = r.status();
  };
  page.on('response', insightListener);
  await page.getByRole('button', { name: /^Insights$/ }).click();
  await page.waitForTimeout(4000);
  page.off('response', insightListener);
  note('insights endpoints: ' + JSON.stringify(insightUrls));
  const pCQ = await page.getByText('Coverage quality').first().isVisible().catch(() => false);
  const pMom = await page.getByText('Competitive momentum').first().isVisible().catch(() => false);
  const pSov = await page.getByText('Share of voice — companies').isVisible().catch(() => false);
  const pWk = await page.getByText('Weekly activity').isVisible().catch(() => false);
  const pEvt = await page.getByRole('heading', { name: 'By event type' }).isVisible().catch(() => false)
    || (await page.getByText('By event type').count()) > 0;
  const pInd = (await page.getByText('By indication').count()) > 0;
  const sovBars = await page.locator('div.h-2.bg-slate-100').count();
  const weeklyBars = await page.locator('div.h-28 > div').count();
  note(`insights panels: quality=${pCQ} momentum=${pMom} sov=${pSov} (bars=${sovBars}) weekly=${pWk} (bars=${weeklyBars}) eventType=${pEvt} indication=${pInd}`);
  const weekLabel = await page.getByText(/\d+ weeks · peak \d+\/wk/).textContent().catch(() => null);
  note('weekly label: ' + weekLabel);
  await shot('comp-08-insights');

  // click first share-of-voice company -> profile
  const sovFirstBtn = page.locator('div.bg-white.border.rounded-xl', { hasText: 'Share of voice' }).locator('button').first();
  const sovName = await sovFirstBtn.locator('span').first().textContent().catch(() => null);
  await sovFirstBtn.click().catch(() => note('sov click failed'));
  await page.waitForTimeout(2000);
  const sovProfileName = await page.locator('h1').first().textContent().catch(() => null);
  note(`share-of-voice deep link: clicked=${sovName} opened=${sovProfileName}`);
  await shot('comp-09-sov-profile');
  await page.getByRole('button', { name: /Back to all/ }).click().catch(() => {});
  await page.waitForTimeout(800);

  // ── 6. Asset profile (molecule) ──
  await page.getByRole('button', { name: /^Browse all$/ }).click();
  await page.waitForTimeout(800);
  await page.getByRole('button', { name: /^Molecules$/ }).click();
  await page.waitForTimeout(1300);
  const [apResp] = await Promise.all([
    page.waitForResponse((r) => r.url().includes('/asset-profile'), { timeout: 20000 }).catch(() => null),
    page.locator('div.grid > div button.text-left').first().click(),
  ]);
  note(`asset-profile status=${apResp ? apResp.status() : 'none'} url=${apResp ? apResp.url() : ''}`);
  if (apResp && apResp.status() === 200) {
    const ap = await apResp.json().catch(() => null);
    note(`asset-profile: moa=${ap?.moa_class} trials=${ap?.trial_count} catalysts=${ap?.catalysts?.length} rivals=${ap?.competitive_set?.length}`);
  }
  await page.waitForTimeout(1800);
  const apPanel = await page.getByText('Asset profile').isVisible().catch(() => false);
  const apTrials = await page.getByText(/^Trials \(\d+\)$/).isVisible().catch(() => false);
  const apRivals = await page.getByText('Same-mechanism rivals').isVisible().catch(() => false);
  const apCatalysts = await page.getByText('Upcoming catalysts').isVisible().catch(() => false);
  note(`asset panel rendered=${apPanel} trials=${apTrials} catalysts=${apCatalysts} rivals=${apRivals}`);
  await shot('comp-10-asset-profile');
  await page.getByRole('button', { name: /Back to all/ }).click().catch(() => {});
  await page.waitForTimeout(800);

  // ── 7. Watchlist + Collections render (read-only) ──
  await page.getByRole('button', { name: /My Watchlist/ }).click();
  await page.waitForTimeout(1800);
  const wlText = await page.locator('div.max-w-5xl').textContent().catch(() => '');
  note('watchlist view text head: ' + (wlText || '').replace(/\s+/g, ' ').slice(0, 220));
  await shot('comp-11-watchlist');
  await page.getByRole('button', { name: /^Collections$/ }).click();
  await page.waitForTimeout(1800);
  const colCards = await page.locator('div.grid > div').count();
  note(`collections cards: ${colCards}`);
  await shot('comp-12-collections');

  // ── 8. Comparison API (/landscape/compare) ──
  const cmp = await api.get(`${BASE}/landscape/compare?assets=semaglutide,resmetirom,tirzepatide&indication=MASH`, { headers: auth });
  note(`landscape/compare status=${cmp.status()}`);
  if (cmp.status() === 200) {
    const b = await cmp.json();
    note('compare assets: ' + (b.assets || []).map((a) => `${a.asset}(found=${a.found},moa=${a.moa_class},phase=${a.max_phase ?? a.phase ?? '?'})`).join(' | '));
  } else {
    note('compare body: ' + (await cmp.text()).slice(0, 300));
  }

  note('DONE');
} catch (e) {
  note('FATAL: ' + e.message);
  await shot('comp-99-fatal');
} finally {
  fs.writeFileSync(`${OUT}/competitors-log.txt`, log.join('\n'));
  await browser.close();
}
