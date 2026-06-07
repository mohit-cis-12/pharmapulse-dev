// CI-director robustness audit of the STAGING app (:8001). Drives every surface
// like a user, but the point is fault-finding, not a happy path: it records
// EVERY HTTP >=400, slow (>3s) calls, console errors and page errors, plus an
// innerText peek + screenshot per surface so we can judge data quality.
//
// Run:  BASE=http://localhost:8001 node tests/staging-ci-audit.mjs
import { chromium } from '@playwright/test';
import fs from 'fs';

const OUT = 'tests/shots-staging';
fs.mkdirSync(OUT, { recursive: true });
const log = [];
const note = (m) => { log.push(m); console.log(m); };

const BASE = process.env.BASE || 'http://localhost:8001';
const EMAIL = process.env.EMAIL || 'staging-admin@ciscientists.com';
const PASS = process.env.PASS || 'Staging#Admin1';

const browser = await chromium.launch({ headless: true });
const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });

const httpErrors = [];   // >=400
const slowCalls = [];    // >3s
const consoleErrs = [];
const pageErrs = [];
const reqStart = new Map();

page.on('pageerror', (e) => { pageErrs.push(e.message); note('PAGEERROR: ' + e.message); });
page.on('console', (m) => { if (m.type() === 'error') { const t = m.text().slice(0, 240); consoleErrs.push(t); note('CONSOLE.ERR: ' + t); } });
page.on('request', (r) => reqStart.set(r, Date.now()));
page.on('requestfinished', (r) => {
  const ms = Date.now() - (reqStart.get(r) || Date.now());
  reqStart.delete(r);
  const u = r.url();
  if (ms > 3000 && /\/(me|feed|articles|entities|chat|workflows|analytics|landscape|catalysts|signals|deals|brief|watchlist|sources|notifications|search|generate)\b/.test(u)) {
    slowCalls.push(`${ms}ms ${r.method()} ${u.replace(BASE, '')}`);
  }
});
page.on('response', async (r) => {
  const u = r.url();
  if (r.status() >= 400 && !u.endsWith('.png') && !u.endsWith('.ico')) {
    let body = '';
    try { body = (await r.text()).slice(0, 160).replace(/\s+/g, ' '); } catch { /* ignore */ }
    httpErrors.push(`${r.status()} ${r.request().method()} ${u.replace(BASE, '')}  ${body}`);
    note(`HTTP ${r.status()} ${r.request().method()} ${u.replace(BASE, '')} :: ${body}`);
  }
});

const shot = async (n) => { try { await page.screenshot({ path: `${OUT}/${n}.png`, fullPage: true }); note('shot ' + n); } catch (e) { note('shot ' + n + ' FAILED ' + e.message); } };
const peek = async (label) => {
  const t = (await page.evaluate(() => document.body.innerText || '')).replace(/\n{2,}/g, '\n').trim();
  note(`--- ${label} (innerText ${t.length} chars, first 900) ---\n${t.slice(0, 900)}\n---`);
};
const step = async (name, fn) => { try { note(`\n### STEP: ${name}`); await fn(); } catch (e) { note(`STEP ${name} ERR: ${e.message}`); await shot('err-' + name); } };
const clickText = async (re, to = 8000) => { await page.getByText(re).first().click({ timeout: to }); };
const clickBtn = async (re, to = 8000) => { await page.getByRole('button', { name: re }).first().click({ timeout: to }); };

try {
  // ---- LOGIN ----
  await page.goto(BASE, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await page.locator('input[type=email]').fill(EMAIL, { timeout: 20000 });
  await page.locator('input[type=password]').fill(PASS);
  const [loginResp] = await Promise.all([
    page.waitForResponse((r) => r.url().includes('/auth/login'), { timeout: 30000 }).catch(() => null),
    clickBtn(/^Sign in$/),
  ]);
  note('login status: ' + (loginResp ? loginResp.status() : 'n/a'));
  await page.waitForTimeout(3000);
  await shot('01-landing-brief');
  await peek('LANDING (BRIEF)');

  // ---- BRIEF tab (default) ----
  await step('brief', async () => {
    await clickText(/^Brief$/).catch(() => {});
    await page.waitForTimeout(2500);
    await shot('02-brief');
    await peek('BRIEF');
  });

  // ---- NEWS tab + feed + article ----
  await step('news', async () => {
    await clickText(/^News$/);
    await page.waitForTimeout(3000);
    await shot('03-news-home');
    await peek('NEWS HOME');
  });
  await step('news-feed', async () => {
    await page.getByText(/\bMASH\b/i).first().click({ timeout: 9000 });
    await page.waitForTimeout(3500);
    await shot('04-news-feed');
    await peek('NEWS FEED');
  });
  await step('news-article', async () => {
    const art = page.locator('article, [class*="card"], [role="button"]').filter({ hasText: /\w{25,}/ }).first();
    await art.click({ timeout: 8000 });
    await page.waitForTimeout(3000);
    await shot('05-article');
    await peek('ARTICLE');
  });

  // ---- COMPETITORS (entities) ----
  await step('competitors', async () => {
    await clickText(/^Competitors$/);
    await page.waitForResponse((r) => r.url().includes('/entities'), { timeout: 20000 }).catch(() => null);
    await page.waitForTimeout(3000);
    await shot('06-competitors');
    await peek('COMPETITORS');
  });
  await step('entity-detail', async () => {
    await page.locator('.grid button.text-left, button.text-left').first().click({ timeout: 8000 });
    await page.waitForTimeout(3000);
    await shot('07-entity-detail');
    await peek('ENTITY DETAIL');
    const bc = page.getByRole('button', { name: /battlecard/i }).first();
    if (await bc.isVisible().catch(() => false)) {
      await bc.click().catch(() => {});
      await page.waitForTimeout(5000);
      await shot('08-battlecard');
      await peek('BATTLECARD');
    } else { note('no battlecard button visible'); }
  });

  // ---- INTELLIGENCE: each sub-view x indication ----
  await step('intelligence', async () => {
    await clickText(/^Intelligence$/);
    await page.waitForTimeout(3500);
    await shot('09-intel-landscape');
    await peek('INTEL LANDSCAPE (MASH)');
  });
  for (const [label, name] of [['Catalysts', '10-intel-catalysts'], ['Signals', '11-intel-signals'], ['Deals', '12-intel-deals'], ['So What', '13-intel-sowhat']]) {
    await step('intel-' + label, async () => {
      await clickBtn(new RegExp('^' + label, 'i'));
      await page.waitForTimeout(3500);
      await shot(name);
      await peek('INTEL ' + label.toUpperCase());
    });
  }
  // indication switches on landscape (catch empty-state / errors per indication)
  await step('intel-landscape-indications', async () => {
    await clickBtn(/^Landscape/i).catch(() => {});
    await page.waitForTimeout(1500);
    for (const ind of ['AUD', 'ALD', 'ALL']) {
      await page.getByRole('button', { name: new RegExp('^' + ind + '$') }).first().click({ timeout: 6000 }).catch(() => note('no indication ' + ind));
      await page.waitForTimeout(3000);
      await shot('14-intel-landscape-' + ind);
      await peek('INTEL LANDSCAPE ' + ind);
    }
  });

  // ---- AGENT (RAG chat) ----
  await step('agent', async () => {
    await clickText(/^Agent$/);
    await page.waitForTimeout(2000);
    await shot('15-agent-empty');
    const box = page.locator('textarea, input[type=text]').last();
    await box.fill('Which companies lead the MASH competitive landscape and what are the next catalysts?', { timeout: 8000 });
    await Promise.all([
      page.waitForResponse((r) => r.url().includes('/chat'), { timeout: 60000 }).catch(() => null),
      page.keyboard.press('Enter'),
    ]);
    await page.waitForTimeout(9000);
    await shot('16-agent-answer');
    await peek('AGENT ANSWER');
  });

  // ---- WORKFLOW ----
  await step('workflow', async () => {
    await clickText(/^Workflow$/);
    await page.waitForTimeout(3000);
    await shot('17-workflow');
    await peek('WORKFLOW');
  });

  // ---- PIPELINE CONSOLE via account menu ----
  await step('pipeline', async () => {
    await page.locator('header button.rounded-full').last().click({ timeout: 8000 });
    await page.waitForTimeout(500);
    await clickText(/Pipeline Console/i);
    await page.waitForTimeout(3500);
    await shot('18-pipeline-dashboard');
    await peek('PIPELINE DASHBOARD');
  });
  for (const [label, name] of [['Analytics', '19-analytics'], ['Review', '20-review'], ['Sources', '21-sources'], ['Search', '22-search'], ['Alerts', '23-alerts'], ['Articles', '24-articles'], ['Costs', '25-costs'], ['Duplicates', '26-duplicates']]) {
    await step('pipeline-' + label, async () => {
      await page.getByRole('button', { name: new RegExp('^' + label, 'i') }).first().click({ timeout: 7000 });
      await page.waitForTimeout(3000);
      await shot(name);
      await peek('PIPELINE ' + label.toUpperCase());
    });
  }

  // ---- ADMIN ----
  await step('admin', async () => {
    await page.locator('header button.rounded-full').last().click({ timeout: 8000 });
    await page.waitForTimeout(500);
    await clickText(/Team & Access/i);
    await page.waitForTimeout(2500);
    await shot('27-admin');
    await peek('ADMIN');
  });

} catch (e) {
  note('FATAL: ' + e.message);
  await shot('99-fatal');
} finally {
  note('\n\n========== SUMMARY ==========');
  note(`HTTP >=400 (${httpErrors.length}):\n` + (httpErrors.join('\n') || '  none'));
  note(`\nSLOW >3s (${slowCalls.length}):\n` + (slowCalls.join('\n') || '  none'));
  note(`\nPAGE ERRORS (${pageErrs.length}):\n` + ([...new Set(pageErrs)].join('\n') || '  none'));
  note(`\nCONSOLE ERRORS (${consoleErrs.length} unique ${new Set(consoleErrs).size}):\n` + ([...new Set(consoleErrs)].join('\n') || '  none'));
  fs.writeFileSync(`${OUT}/audit-log.txt`, log.join('\n'));
  await browser.close();
}
