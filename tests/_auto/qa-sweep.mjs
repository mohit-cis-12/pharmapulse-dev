// Full-app QA sweep: login via the real form, walk every nav section,
// capture console errors + failed API calls + screenshots per section.
// Run: node tests/_auto/qa-sweep.mjs   (BASE/EMAIL/PASS env-overridable)
import { chromium } from '@playwright/test';
import fs from 'fs';

const BASE = process.env.BASE || 'http://localhost:8000';
const EMAIL = process.env.EMAIL || 'dikshant.b@ciscientists.com';
const PASS = process.env.PASS || 'bhatia@770B2';
const OUT = 'tests/_auto/shots';
fs.mkdirSync(OUT, { recursive: true });

const report = { consoleErrors: [], failedRequests: [], sections: {} };
const browser = await chromium.launch({ headless: true });
const page = await browser.newPage({ viewport: { width: 1500, height: 950 } });

page.on('pageerror', (e) => report.consoleErrors.push({ where: current, msg: 'PAGEERROR ' + e.message.slice(0, 300) }));
page.on('console', (m) => { if (m.type() === 'error') report.consoleErrors.push({ where: current, msg: m.text().slice(0, 300) }); });
page.on('response', (r) => {
  if (r.status() >= 400 && !r.url().includes('favicon'))
    report.failedRequests.push({ where: current, status: r.status(), url: r.url().slice(0, 160) });
});

let current = 'login';
const shot = (n) => page.screenshot({ path: `${OUT}/${n}.png`, fullPage: false });
const peek = async () => (await page.evaluate(() => document.body.innerText || '')).replace(/\n{2,}/g, '\n').trim();
const note = (sec, data) => { report.sections[sec] = { ...(report.sections[sec] || {}), ...data }; };

try {
  // ---- Login via the real form ----
  await page.goto(BASE, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await page.waitForTimeout(2500);
  await shot('00-landing');
  const emailBox = page.locator('input[type="email"], input[name="email"], input[placeholder*="mail" i]').first();
  if (await emailBox.isVisible({ timeout: 5000 }).catch(() => false)) {
    await emailBox.fill(EMAIL);
    await page.locator('input[type="password"]').first().fill(PASS);
    await page.locator('button[type="submit"], button:has-text("log in"), button:has-text("sign in")').first().click();
    await page.waitForTimeout(4000);
  }
  await shot('01-after-login');
  note('login', { ok: !(await peek()).match(/incorrect|invalid|sign in/i) || undefined, text: (await peek()).slice(0, 200) });

  // ---- Walk each top-nav section ----
  const sections = ['Brief', 'News', 'Summarize', 'Competitors', 'Intelligence', 'Agent', 'Workflow'];
  for (const sec of sections) {
    current = sec;
    try {
      await page.getByRole('button', { name: new RegExp(`^${sec}$`, 'i') }).or(page.getByRole('link', { name: new RegExp(`^${sec}$`, 'i') })).or(page.getByText(new RegExp(`^${sec}$`), { exact: true })).first().click({ timeout: 8000 });
      await page.waitForTimeout(3500);
      await shot(`10-${sec.toLowerCase()}`);
      note(sec, { opened: true, text: (await peek()).slice(0, 500) });
    } catch (e) {
      note(sec, { opened: false, error: e.message.slice(0, 150) });
    }
  }

  // ---- News: capture visible dates ----
  current = 'News-dates';
  try {
    await page.getByText(/^News$/).first().click({ timeout: 6000 });
    await page.waitForTimeout(3500);
    const txt = await peek();
    const dates = [...txt.matchAll(/\b(\d{1,2} (Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*|(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]* \d{1,2})\b/gi)].map(m => m[0]).slice(0, 30);
    note('News-dates', { visibleDates: dates });
    await shot('20-news-dates');
  } catch (e) { note('News-dates', { error: e.message.slice(0, 150) }); }

  // ---- Summarize: real flow ----
  current = 'Summarize-flow';
  try {
    await page.getByText(/^Summarize$/).first().click({ timeout: 6000 });
    await page.waitForTimeout(2500);
    const ta = page.locator('textarea').first();
    await ta.fill('Akero Therapeutics announced topline results from its Phase 3 SYNCHRONY Histology study of efruxifermin (EFX) in patients with pre-cirrhotic MASH (F2-F3 fibrosis). The trial met its primary endpoint: 39% of patients on 50mg EFX achieved at least one-stage fibrosis improvement without worsening of MASH at week 52, versus 15% for placebo (p<0.001). MASH resolution without worsening of fibrosis was achieved by 63% of patients. The company plans to submit a BLA to the FDA in the first half of 2027.');
    await page.waitForTimeout(800);
    await shot('30-summarize-filled');
    const goBtn = page.locator('button:has-text("Summarize"), button:has-text("Generate")').last();
    await goBtn.click({ timeout: 6000 });
    await page.waitForTimeout(20000);
    await shot('31-summarize-result');
    note('Summarize-flow', { resultText: (await peek()).slice(0, 800) });
  } catch (e) { note('Summarize-flow', { error: e.message.slice(0, 200) }); await shot('31-summarize-error'); }

  // ---- Chrome: notifications + dark mode ----
  current = 'chrome';
  try {
    const bell = page.locator('button:has(svg)').filter({ has: page.locator('svg') }).first();
    await page.keyboard.press('Escape');
    await shot('40-chrome');
  } catch {}
} catch (e) {
  report.fatal = e.message;
} finally {
  fs.writeFileSync('tests/_auto/qa-report.json', JSON.stringify(report, null, 1));
  await browser.close();
  console.log(JSON.stringify({ consoleErrors: report.consoleErrors.length, failedRequests: report.failedRequests, fatal: report.fatal || null }, null, 1));
}
