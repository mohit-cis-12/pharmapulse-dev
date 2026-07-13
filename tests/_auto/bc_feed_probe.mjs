// Drive the live BC feed as the admin, screenshot it, and probe for UI errors.
import { chromium } from 'playwright';

const BASE = process.env.BASE || 'http://localhost:8000';
const EMAIL = process.env.EMAIL || 'dikshant.b@ciscientists.com';
const PASS = process.env.PASS || 'bhatia@770B2';
const SHOTS = 'C:/Users/Admin/AppData/Local/Temp/claude/c--Dikshant-Platform-pharmapulse-ci-v5/3796a560-54fa-4df2-b02d-99d198183d12/scratchpad/shots';

const log = (...a) => console.log(...a);
const consoleErrors = [];
const failedRequests = [];

const browser = await chromium.launch();
const ctx = await browser.newContext({ viewport: { width: 1440, height: 2400 } });
const page = await ctx.newPage();
page.on('console', (m) => { if (m.type() === 'error') consoleErrors.push(m.text().slice(0, 200)); });
page.on('requestfailed', (r) => failedRequests.push(`${r.method()} ${r.url().slice(0,90)} :: ${r.failure()?.errorText}`));
page.on('response', (r) => { if (r.status() >= 500) failedRequests.push(`HTTP ${r.status()} ${r.url().slice(0,90)}`); });

// ---- login ----
await page.goto(BASE, { waitUntil: 'domcontentloaded' });
await page.locator('input[type=email]').fill(EMAIL, { timeout: 20000 });
await page.locator('input[type=password]').fill(PASS);
await Promise.all([
  page.waitForResponse((r) => r.url().includes('/auth/login'), { timeout: 30000 }).catch(() => null),
  page.locator('button[type=submit], button:has-text("Sign in"), button:has-text("Log in")').first().click(),
]);
await page.waitForTimeout(2500);

// ---- click "News" nav, then the Breast Cancer feed card ----
await page.locator('nav a, header a, button, a').filter({ hasText: /^\s*news\s*$/i }).first().click().catch(() => {});
await page.waitForTimeout(2000);
await page.screenshot({ path: `${SHOTS}/news_home.png` });
const card = page.locator('text=/breast cancer/i').first();
if (await card.count()) { await card.click().catch(() => {}); log('clicked BC card'); }
await page.waitForTimeout(3500);
await page.screenshot({ path: `${SHOTS}/bc_feed_top.png` });
await page.screenshot({ path: `${SHOTS}/bc_feed_full.png`, fullPage: true });

// ---- capture the feed API payload directly for ground truth ----
const feedJson = await page.evaluate(async () => {
  try {
    const r = await fetch('/feed/BC_HRP?limit=30', { credentials: 'include' });
    if (!r.ok) return { error: r.status };
    const d = await r.json();
    return (d.items || []).map((it) => ({
      d: it.event_date || it.published_at || it.scraped_at,
      cat: it.feed_category, title: (it.title || '').slice(0, 70),
    }));
  } catch (e) { return { error: String(e) }; }
});

const bodyText = await page.locator('body').innerText().catch(() => '');
const years = [...bodyText.matchAll(/\b\d{4}\b/g)].map((m) => +m[0]);
const badYears = [...new Set(years.filter((y) => y < 2015 || y > 2027))];

log('\n===== UI PROBE RESULTS =====');
log('final URL:', page.url());
log('console errors:', consoleErrors.length);
consoleErrors.slice(0, 8).forEach((e) => log('  ERR', e));
log('failed/5xx requests:', failedRequests.length);
failedRequests.slice(0, 8).forEach((e) => log('  REQ', e));
log('suspicious year tokens rendered:', badYears.slice(0, 10));
log('\n----- feed API top 30 (date | cat | title) -----');
if (Array.isArray(feedJson)) {
  feedJson.forEach((it, i) => log(`  ${String(i + 1).padStart(2)}. ${String(it.d).slice(0,10)}  ${(it.cat||'').padEnd(13)} ${it.title}`));
} else log('  feed fetch error:', JSON.stringify(feedJson));

await browser.close();
