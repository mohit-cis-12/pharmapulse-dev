// Senior-CI-director feature review walkthrough. READ-MOSTLY: navigates every
// surface, screenshots + peeks innerText, records HTTP>=400 / slow / console
// errors. Avoids destructive actions (no deletes, no AI-settings/sync/detection
// writes, no sends). Light triggers only (one agent question) to judge output.
//
// Run:  BASE=http://localhost:8001 node tests/review-walkthrough.mjs
import { chromium } from '@playwright/test';
import fs from 'fs';
const OUT = 'tests/shots-review'; fs.mkdirSync(OUT, { recursive: true });
const log = []; const note = (m) => { log.push(m); console.log(m); };
const BASE = process.env.BASE || 'http://localhost:8001';
const EMAIL = process.env.EMAIL || 'dikshant.b@ciscientists.com', PASS = process.env.PASS || 'bhatia@770B2';

const browser = await chromium.launch({ headless: true });
const page = await browser.newPage({ viewport: { width: 1440, height: 950 } });
const httpErr = [], slow = [], cerr = [], perr = [], reqT = new Map();
page.on('pageerror', (e) => { perr.push(e.message); note('PAGEERROR: ' + e.message); });
page.on('console', (m) => { if (m.type() === 'error') { const t = m.text().slice(0, 200); cerr.push(t); } });
page.on('request', (r) => reqT.set(r, Date.now()));
page.on('requestfinished', (r) => { const ms = Date.now() - (reqT.get(r) || Date.now()); reqT.delete(r);
  if (ms > 4000 && /\/(me|feed|articles|entities|chat|workflows|analytics|landscape|catalysts|signals|deals|brief|watchlist|sources|notifications|search|dashboard|skills|ai-settings|costs)\b/.test(r.url())) slow.push(`${ms}ms ${r.method()} ${r.url().replace(BASE,'')}`); });
page.on('response', async (r) => { if (r.status() >= 400 && !/\.(png|ico|jpg|css|js)$/.test(r.url())) {
  let b = ''; try { b = (await r.text()).slice(0, 120).replace(/\s+/g, ' '); } catch {}
  httpErr.push(`${r.status()} ${r.request().method()} ${r.url().replace(BASE,'')} :: ${b}`); } });

const shot = async (n) => { try { await page.screenshot({ path: `${OUT}/${n}.png`, fullPage: true }); note('shot ' + n); } catch (e) { note('shot ' + n + ' FAIL ' + e.message); } };
const peek = async (l, n = 900) => { const t = (await page.evaluate(() => document.body.innerText || '')).replace(/\n{2,}/g, '\n').trim(); note(`--- ${l} (${t.length}c) ---\n${t.slice(0, n)}\n---`); };
const step = async (name, fn) => { try { note(`\n### ${name}`); await fn(); } catch (e) { note(`STEP ${name} ERR: ${e.message}`); await shot('err-' + name); } };
const tab = async (re) => { await page.getByText(re).first().click({ timeout: 8000 }); await page.waitForTimeout(2500); };
const btn = async (re, t = 7000) => { await page.getByRole('button', { name: re }).first().click({ timeout: t }); };

try {
  await page.goto(BASE, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await page.locator('input[type=email]').fill(EMAIL, { timeout: 20000 });
  await page.locator('input[type=password]').fill(PASS);
  await Promise.all([ page.waitForResponse((r) => r.url().includes('/auth/login'), { timeout: 30000 }).catch(() => null), btn(/^Sign in$/) ]);
  await page.waitForTimeout(3000);

  await step('01 BRIEF', async () => { await tab(/^Brief$/); await page.waitForTimeout(3500); await shot('01-brief'); await peek('BRIEF', 1200); });

  await step('02 NEWS home', async () => { await tab(/^News$/); await shot('02-news-home'); await peek('NEWS HOME'); });
  await step('03 NEWS feed + lenses', async () => {
    await page.getByText(/\bMASH\b/i).first().click({ timeout: 9000 }); await page.waitForTimeout(3000);
    for (const lens of ['Leadership brief', 'On-topic monitoring', 'Everything']) {
      await page.getByText(new RegExp('^' + lens + '$', 'i')).first().click({ timeout: 6000 }).catch(() => {});
      await page.waitForTimeout(1800);
      const cnt = await page.evaluate(() => (document.body.innerText.match(/(\d+)\s+items/) || [])[1] || '?');
      note(`lens "${lens}": ${cnt} items`);
    }
    await shot('03-news-feed'); await peek('NEWS FEED', 1100);
  });
  await step('04 ARTICLE detail', async () => {
    await page.locator('button.w-full.text-left').first().click({ timeout: 8000 }); await page.waitForTimeout(3000);
    await shot('04-article'); await peek('ARTICLE', 1400);
  });
  await step('05 FEED settings menu', async () => {
    await page.getByRole('button', { name: /Feed settings/i }).click({ timeout: 8000 }).catch(() => {});
    await page.waitForTimeout(800); await shot('05-feed-settings-menu'); await peek('FEED SETTINGS MENU');
  });
  for (const [label, name] of [['Manage sources','06-sources'],['Coverage & materiality','07-coverage'],['News filter','08-filter'],['Trusted sources','09-allowlist'],['Manage keywords','10-keywords'],['Set alert criteria','11-criteria'],['Manage alert recipients','12-recipients'],['Trial changes','13-trialchanges'],['Muted shelf','14-muted']]) {
    await step('FEED ' + label, async () => {
      await page.getByText(/\bMASH\b/i).first().click({ timeout: 6000 }).catch(() => {}); await page.waitForTimeout(1500);
      await page.getByRole('button', { name: /Feed settings/i }).click({ timeout: 7000 }); await page.waitForTimeout(500);
      await page.getByText(new RegExp(label, 'i')).first().click({ timeout: 6000 }); await page.waitForTimeout(2500);
      await shot(name); await peek('FEED ' + label.toUpperCase(), 700);
    });
  }

  await step('15 SUMMARIZE desk', async () => { await tab(/^Summarize$/); await shot('15-summarize-desk'); await peek('SUMMARIZE DESK'); });
  for (const [label, name] of [['Categories & Templates','16-templates'],['Background Intel','17-backgrounds'],['Alert Debrief','18-debrief']]) {
    await step('SUMMARIZE ' + label, async () => { await page.getByText(new RegExp(label, 'i')).first().click({ timeout: 7000 }); await page.waitForTimeout(2500); await shot(name); await peek(label.toUpperCase(), 700); });
  }

  await step('19 COMPETITORS browse', async () => {
    await tab(/^Competitors$/); await page.waitForTimeout(2500); await shot('19-competitors'); await peek('COMPETITORS', 900);
    // toggle non-commercial
    await page.getByRole('button', { name: /Companies only|Showing non-commercial/i }).click({ timeout: 5000 }).catch(() => {});
    await page.waitForTimeout(1800); await shot('19b-competitors-noncommercial'); await peek('COMPETITORS (non-commercial shown)', 700);
  });
  for (const [label, name] of [['Products','20-products'],['Molecules','21-molecules']]) {
    await step('COMPETITORS ' + label, async () => { await btn(new RegExp('^' + label + '$')); await page.waitForTimeout(2000); await shot(name); await peek(label.toUpperCase(), 500); });
  }
  for (const [label, name] of [['My Watchlist','22-watchlist'],['Insights','23-insights'],['Collections','24-collections']]) {
    await step('COMPETITORS ' + label, async () => { await page.getByRole('button', { name: new RegExp(label, 'i') }).first().click({ timeout: 6000 }); await page.waitForTimeout(2500); await shot(name); await peek(label.toUpperCase(), 700); });
  }
  await step('25 ENTITY detail + battlecard', async () => {
    await page.getByRole('button', { name: /^Browse all$/ }).click({ timeout: 6000 }).catch(() => {}); await page.waitForTimeout(1500);
    await page.locator('button.text-left').filter({ hasText: /\w{4,}/ }).first().click({ timeout: 7000 }); await page.waitForTimeout(3000);
    await shot('25-entity'); await peek('ENTITY DETAIL', 1200);
    const bc = page.getByRole('button', { name: /Battlecard/i }).first();
    if (await bc.isVisible().catch(() => false)) { await bc.click().catch(() => {}); await page.waitForTimeout(6000); await shot('26-battlecard'); await peek('BATTLECARD', 1400); }
    const sw = page.getByRole('button', { name: /So What/i }).first();
    if (await sw.isVisible().catch(() => false)) { await sw.click().catch(() => {}); await page.waitForTimeout(3000); await shot('27-entity-sowhat'); await peek('ENTITY SO-WHAT', 800); }
  });

  await step('28 INTELLIGENCE landscape', async () => { await tab(/^Intelligence$/); await page.waitForTimeout(3500); await shot('28-intel-landscape'); await peek('INTEL LANDSCAPE (MASH)', 1400); });
  for (const ind of ['AUD','ALD','ALL']) {
    await step('INTEL landscape ' + ind, async () => { await page.getByRole('button', { name: new RegExp('^' + ind + '$') }).first().click({ timeout: 6000 }); await page.waitForTimeout(3000); await shot('28-landscape-' + ind); await peek('LANDSCAPE ' + ind, 700); });
  }
  for (const [label, name] of [['Catalysts','29-catalysts'],['Signals','30-signals'],['Deals','31-deals'],['So What','32-sowhat']]) {
    await step('INTEL ' + label, async () => { await page.getByRole('button', { name: new RegExp('^' + label, 'i') }).first().click({ timeout: 7000 }); await page.waitForTimeout(3000); await shot(name); await peek('INTEL ' + label.toUpperCase(), 900); });
  }

  await step('33 AGENT chat', async () => {
    await tab(/^Agent$/); await page.waitForTimeout(1500);
    const [resp] = await Promise.all([ page.waitForResponse((r) => /\/chat/.test(r.url()), { timeout: 90000 }).catch(() => null),
      page.getByText(/Which competitors had Phase 3 readouts/i).click({ timeout: 8000 }).catch(() => {}) ]);
    note('chat HTTP: ' + (resp ? resp.status() : 'n/a'));
    await page.waitForFunction(() => !/Searching the archive/.test(document.body.innerText), null, { timeout: 90000 }).catch(() => {});
    await page.waitForTimeout(2000); await shot('33-agent'); await peek('AGENT ANSWER', 1400);
  });

  await step('34 WORKFLOW', async () => {
    await tab(/^Workflow$/); await page.waitForTimeout(2500); await shot('34-workflow'); await peek('WORKFLOW', 700);
    await page.getByRole('button', { name: /New workflow/i }).click({ timeout: 6000 }).catch(() => {}); await page.waitForTimeout(1500);
    await shot('34b-workflow-new'); await peek('WORKFLOW NEW FORM', 900);
  });

  await step('35 PIPELINE console', async () => {
    await page.locator('header button.rounded-full').last().click({ timeout: 8000 }); await page.waitForTimeout(500);
    await page.getByText(/Pipeline Console/i).click({ timeout: 8000 }); await page.waitForTimeout(3500);
    await shot('35-pipeline-overview'); await peek('PIPELINE OVERVIEW', 1200);
  });
  for (const [label, name] of [['Analytics','36-analytics'],['Review Queue','37-review'],['Sources','38-sources'],['Search Archive','39-search'],['Alerts','40-alerts'],['Articles','41-articles'],['LLM Costs','42-costs'],['Duplicates','43-duplicates']]) {
    await step('PIPELINE ' + label, async () => { await page.getByRole('button', { name: new RegExp('^' + label, 'i') }).first().click({ timeout: 7000 }); await page.waitForTimeout(3000); await shot(name); await peek('PIPELINE ' + label.toUpperCase(), 1100); });
  }

  await step('44 ADMIN team', async () => {
    await page.locator('header button.rounded-full').last().click({ timeout: 8000 }); await page.waitForTimeout(500);
    await page.getByText(/Team & Access/i).click({ timeout: 8000 }); await page.waitForTimeout(2500);
    await shot('44-admin-team'); await peek('ADMIN TEAM', 900);
    await btn(/^AI Models$/); await page.waitForTimeout(2500); await shot('45-admin-aimodels'); await peek('ADMIN AI MODELS', 900);
  });

  await step('46 NOTIFICATIONS bell', async () => {
    await page.locator('header button[aria-label="Notifications"]').click({ timeout: 6000 }).catch(() => {});
    await page.waitForTimeout(1500); await shot('46-notifications'); await peek('NOTIFICATIONS', 600);
  });

} catch (e) { note('FATAL: ' + e.message); await shot('99-fatal'); }
finally {
  note('\n\n========== SUMMARY ==========');
  note(`HTTP>=400 (${httpErr.length}):\n` + (httpErr.join('\n') || '  none'));
  note(`\nSLOW>4s (${slow.length}):\n` + (slow.join('\n') || '  none'));
  note(`\nPAGE ERRORS (${perr.length}):\n` + ([...new Set(perr)].join('\n') || '  none'));
  note(`\nCONSOLE ERRORS (${cerr.length} uniq ${new Set(cerr).size}):\n` + ([...new Set(cerr)].join('\n') || '  none'));
  fs.writeFileSync(`${OUT}/walkthrough-log.txt`, log.join('\n'));
  await browser.close();
}
