// Full-platform walkthrough for a CI-director review. Logs in to the served
// prod app (:8000) and visits every surface, screenshotting each and capturing
// API responses + console errors so we can SEE and judge the whole product.
//
// Run:  node tests/director-review.mjs
import { chromium } from '@playwright/test';
import fs from 'fs';

const OUT = 'tests/shots';
fs.mkdirSync(OUT, { recursive: true });
const log = [];
const note = (m) => { log.push(m); console.log(m); };

const BASE = process.env.BASE || 'http://localhost:8000';
const EMAIL = process.env.EMAIL || 'dikshant.b@ciscientists.com';
const PASS = process.env.PASS || 'PharmaPulse#Admin1';

const browser = await chromium.launch({ headless: true });
const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
const apiCalls = [];
page.on('pageerror', (e) => note('PAGEERROR: ' + e.message));
page.on('console', (m) => { if (m.type() === 'error') note('CONSOLE.ERR: ' + m.text().slice(0, 200)); });
page.on('response', (r) => {
  const u = r.url();
  if (u.includes('/auth/') || /\/(feed|articles|entities|chat|workflows|analytics|dashboard|review|sources|source-health|alerts|generate|skills|me)\b/.test(u)) {
    apiCalls.push(`${r.status()} ${r.request().method()} ${u.replace(BASE, '')}`);
  }
});
const shot = async (n) => { await page.screenshot({ path: `${OUT}/${n}.png`, fullPage: true }); note('shot ' + n); };
const peek = async (label) => {
  const t = (await page.evaluate(() => document.body.innerText || '')).replace(/\n{2,}/g, '\n').trim();
  note(`--- ${label} (innerText 700) ---\n${t.slice(0, 700)}\n---`);
};
const step = async (name, fn) => { try { note(`\n### STEP: ${name}`); await fn(); } catch (e) { note(`STEP ${name} ERR: ${e.message}`); await shot('rv-err-' + name); } };

try {
  // ---- LOGIN ----
  await page.goto(BASE, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await page.locator('input[type=email]').fill(EMAIL, { timeout: 20000 });
  await page.locator('input[type=password]').fill(PASS);
  const [loginResp] = await Promise.all([
    page.waitForResponse((r) => r.url().includes('/auth/login'), { timeout: 30000 }).catch(() => null),
    page.getByRole('button', { name: /^Sign in$/ }).click(),
  ]);
  note('login status: ' + (loginResp ? loginResp.status() : 'n/a'));
  await page.waitForTimeout(2500);
  await shot('rv-01-news-home');
  await peek('NEWS HOME');

  // ---- NEWS: open MASH feed ----
  await step('news-feed', async () => {
    await page.getByText(/\bMASH\b/i).first().click({ timeout: 9000 });
    await page.waitForResponse((r) => /\/feed\//.test(r.url()), { timeout: 15000 }).catch(() => null);
    await page.waitForTimeout(3500);
    await shot('rv-02-news-mash-feed');
    await peek('MASH FEED');
  });

  // ---- NEWS: open first article (shows skill/alert controls) ----
  await step('article', async () => {
    const art = page.locator('article, [class*="card"], [role="button"]').filter({ hasText: /\w{25,}/ }).first();
    await art.click({ timeout: 8000 });
    await page.waitForTimeout(3000);
    await shot('rv-03-article');
    await peek('ARTICLE');
  });

  // ---- SUMMARIZE tab ----
  await step('summarize', async () => {
    await page.getByRole('button', { name: /^Summarize$/ }).click({ timeout: 9000 });
    await page.waitForTimeout(2500);
    await shot('rv-04-summarize');
    await peek('SUMMARIZE');
  });

  // ---- COMPETITORS tab ----
  await step('competitors', async () => {
    await page.getByRole('button', { name: /^Competitors$/ }).click({ timeout: 9000 });
    await page.waitForResponse((r) => r.url().includes('/entities?'), { timeout: 20000 }).catch(() => null);
    await page.waitForTimeout(2500);
    await shot('rv-05-competitors');
    await peek('COMPETITORS');
  });

  // ---- COMPETITORS: open an entity (battlecard surface) ----
  await step('entity-detail', async () => {
    await page.locator('.grid button.text-left').first().click({ timeout: 8000 });
    await page.waitForResponse((r) => /\/entities\/[^?]+/.test(r.url()), { timeout: 15000 }).catch(() => null);
    await page.waitForTimeout(2500);
    await shot('rv-06-entity-detail');
    await peek('ENTITY DETAIL');
    // try a battlecard button if present
    const bc = page.getByRole('button', { name: /battlecard/i }).first();
    if (await bc.isVisible().catch(() => false)) {
      await bc.click().catch(() => {});
      await page.waitForTimeout(4000);
      await shot('rv-07-battlecard');
      await peek('BATTLECARD');
    } else { note('no battlecard button visible'); }
  });

  // ---- AGENT tab (RAG chat) ----
  await step('agent', async () => {
    await page.getByRole('button', { name: /^Agent$/ }).click({ timeout: 9000 });
    await page.waitForTimeout(2000);
    await shot('rv-08-agent-empty');
    const box = page.locator('textarea, input[type=text]').last();
    await box.fill('What are the latest MASH clinical readouts and which companies lead share of voice?', { timeout: 8000 });
    await Promise.all([
      page.waitForResponse((r) => r.url().includes('/chat'), { timeout: 60000 }).catch(() => null),
      page.keyboard.press('Enter'),
    ]);
    await page.waitForTimeout(8000);
    await shot('rv-09-agent-answer');
    await peek('AGENT ANSWER');
  });

  // ---- WORKFLOW tab ----
  await step('workflow', async () => {
    await page.getByRole('button', { name: /^Workflow$/ }).click({ timeout: 9000 });
    await page.waitForResponse((r) => r.url().includes('/workflows'), { timeout: 15000 }).catch(() => null);
    await page.waitForTimeout(2500);
    await shot('rv-10-workflow');
    await peek('WORKFLOW');
  });

  // ---- PIPELINE CONSOLE (via account menu) ----
  await step('pipeline', async () => {
    await page.locator('header button.rounded-full').last().click({ timeout: 8000 });
    await page.waitForTimeout(500);
    await page.getByText(/Pipeline Console/i).click({ timeout: 8000 });
    await page.waitForTimeout(3500);
    await shot('rv-11-pipeline-dashboard');
    await peek('PIPELINE DASHBOARD');
  });

  // ---- PIPELINE sub-views ----
  for (const [label, name] of [['Analytics','rv-12-analytics'], ['Review','rv-13-review-queue'], ['Sources','rv-14-sources'], ['Search','rv-15-search'], ['Alerts','rv-16-alerts'], ['Articles','rv-17-articles']]) {
    await step('pipeline-' + label, async () => {
      await page.getByRole('button', { name: new RegExp('^' + label, 'i') }).first().click({ timeout: 7000 });
      await page.waitForTimeout(3000);
      await shot(name);
      await peek('PIPELINE ' + label.toUpperCase());
    });
  }

  // ---- ADMIN (Team & Access) ----
  await step('admin', async () => {
    await page.locator('header button.rounded-full').last().click({ timeout: 8000 });
    await page.waitForTimeout(500);
    await page.getByText(/Team & Access/i).click({ timeout: 8000 });
    await page.waitForTimeout(2500);
    await shot('rv-18-admin');
    await peek('ADMIN');
  });

} catch (e) {
  note('FATAL: ' + e.message);
  await shot('rv-99-fatal');
} finally {
  note('\n===== API CALLS (last 60) =====\n' + apiCalls.slice(-60).join('\n'));
  fs.writeFileSync(`${OUT}/director-review-log.txt`, log.join('\n'));
  await browser.close();
}
