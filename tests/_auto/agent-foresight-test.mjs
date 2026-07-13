// Agent section test: Foresight tab — Position watch (read-only), Ask-AI agent
// (one LLM call), Scenario simulator (generate-only). NO alert emission.
import { chromium } from '@playwright/test';
import fs from 'fs';

const OUT = 'tests/_auto/shots';
fs.mkdirSync(OUT, { recursive: true });
const log = [];
const note = (m) => { log.push(m); console.log(m); };
const BASE = 'http://localhost:8000';
const EMAIL = 'dikshant.b@ciscientists.com';
const PASS = 'bhatia@770B2';

const browser = await chromium.launch({ headless: true });
const page = await browser.newPage({ viewport: { width: 1440, height: 950 } });

const consoleErrors = [];
const pageErrors = [];
const badResponses = [];
page.on('console', (m) => { if (m.type() === 'error') consoleErrors.push(m.text()); });
page.on('pageerror', (e) => pageErrors.push(e.message));
page.on('response', (r) => { if (r.status() >= 400) badResponses.push(`${r.status()} ${r.request().method()} ${r.url()}`); });

const shot = async (n) => { await page.screenshot({ path: `${OUT}/${n}.png`, fullPage: true }); note('shot ' + n); };
let fail = false;

try {
  // ── login ──
  await page.goto(BASE, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await page.locator('input[type=email]').fill(EMAIL, { timeout: 20000 });
  await page.locator('input[type=password]').fill(PASS);
  await Promise.all([
    page.waitForResponse((r) => r.url().includes('/auth/login'), { timeout: 30000 }).catch(() => null),
    page.getByRole('button', { name: /^Sign in$/ }).click(),
  ]);
  await page.waitForTimeout(2000);
  note('logged in, url=' + page.url());

  // ── navigate: Intelligence → Foresight ──
  await page.getByRole('button', { name: /^Intelligence$/ }).click({ timeout: 15000 });
  await page.waitForTimeout(1200);
  const threatsRespP = page.waitForResponse((r) => r.url().includes('/foresight/threats') && r.request().method() === 'GET', { timeout: 30000 }).catch(() => null);
  await page.getByRole('button', { name: /^Foresight$/ }).click({ timeout: 15000 });
  const threatsResp = await threatsRespP;
  note('GET /foresight/threats status=' + (threatsResp ? threatsResp.status() : 'NO-RESPONSE'));
  let threatsJson = null;
  if (threatsResp && threatsResp.status() === 200) {
    threatsJson = await threatsResp.json().catch(() => null);
    note('threats: my_assets=' + JSON.stringify(threatsJson?.my_assets) + ' threatKeys=' + Object.keys(threatsJson?.threats || {}).length);
  }
  // give position calls time to settle
  await page.waitForTimeout(6000);
  const posVisible = await page.locator('[data-testid=position-watch]').isVisible().catch(() => false);
  const posCards = await page.locator('[data-testid=position-watch] .bg-white.border').count().catch(() => 0);
  const posEmptyMsg = await page.getByText(/Set your programs in/).isVisible().catch(() => false);
  note(`position-watch visible=${posVisible} cards=${posCards} emptyMsg=${posEmptyMsg}`);
  await shot('agent-01-foresight-initial');

  // ── Ask the foresight agent (one LLM call) ──
  await page.locator('[data-testid=foresight-ask-input]').fill('What changed in MASH this week?');
  const askRespP = page.waitForResponse((r) => r.url().includes('/foresight/ask') && r.request().method() === 'POST', { timeout: 180000 }).catch(() => null);
  await page.locator('[data-testid=foresight-ask-run]').click();
  await shot('agent-02-ask-loading');
  const askResp = await askRespP;
  note('POST /foresight/ask status=' + (askResp ? askResp.status() : 'NO-RESPONSE-IN-180s'));
  let askJson = null;
  if (askResp && askResp.status() === 200) {
    askJson = await askResp.json().catch(() => null);
    note(`ask: intent=${askJson?.intent} answerLen=${(askJson?.answer || '').length} sources=${(askJson?.sources || []).length} model=${askJson?.model}`);
    note('ask answer head: ' + String(askJson?.answer || '').slice(0, 300).replace(/\n/g, ' | '));
  }
  await page.waitForTimeout(2500);
  const answerVisible = await page.locator('[data-testid=foresight-answer]').isVisible().catch(() => false);
  const answerText = answerVisible ? await page.locator('[data-testid=foresight-answer]').innerText().catch(() => '') : '';
  const intentBadge = answerText.split('\n')[0];
  const sourceLinks = await page.locator('[data-testid=foresight-answer] a').count().catch(() => 0);
  const citationMarkers = (answerText.match(/\[\d+\]/g) || []).length;
  note(`UI answer visible=${answerVisible} intentBadge="${intentBadge}" sourceLinks=${sourceLinks} citationMarkersInText=${citationMarkers} textLen=${answerText.length}`);
  await shot('agent-03-ask-answer');

  // ── Scenario simulator (generate-only) ──
  await page.locator('[data-testid=scenario-asset]').fill('resmetirom');
  await page.locator('[data-testid=scenario-event]').fill('label expansion to cirrhosis');
  const scRespP = page.waitForResponse((r) => r.url().includes('/foresight/scenario') && r.request().method() === 'POST', { timeout: 180000 }).catch(() => null);
  await page.locator('[data-testid=scenario-run]').click();
  const scResp = await scRespP;
  note('POST /foresight/scenario status=' + (scResp ? scResp.status() : 'NO-RESPONSE-IN-180s'));
  let scJson = null;
  if (scResp && scResp.status() === 200) {
    scJson = await scResp.json().catch(() => null);
    note(`scenario: grounded=${scJson?.grounded} mdLen=${(scJson?.markdown || '').length} sources=${(scJson?.sources || []).length} competitors=${(scJson?.competitors || []).length}`);
    note('scenario md head: ' + String(scJson?.markdown || '').slice(0, 250).replace(/\n/g, ' | '));
  }
  await page.waitForTimeout(2500);
  const scVisible = await page.locator('[data-testid=scenario-result]').isVisible().catch(() => false);
  const scText = scVisible ? await page.locator('[data-testid=scenario-result]').innerText().catch(() => '') : '';
  const scSourceLinks = await page.locator('[data-testid=scenario-result] a').count().catch(() => 0);
  const scHasSections = /If this happens/i.test(scText) && /Read-through/i.test(scText);
  note(`UI scenario visible=${scVisible} sections=${scHasSections} sourceLinks=${scSourceLinks} textLen=${scText.length}`);
  await shot('agent-04-scenario');

  // verify NOT clicking "Emit threat alerts" — just check the button exists for admin
  const emitBtn = await page.locator('[data-testid=position-scan]').count().catch(() => 0);
  note('emit-threat-alerts button present (NOT clicked)=' + emitBtn);

  fail = !(answerVisible && scVisible);
} catch (e) {
  fail = true;
  note('FATAL: ' + e.message);
  await shot('agent-99-fatal').catch(() => {});
} finally {
  note('--- console errors: ' + (consoleErrors.length ? '\n' + consoleErrors.join('\n') : 'none'));
  note('--- page errors: ' + (pageErrors.length ? '\n' + pageErrors.join('\n') : 'none'));
  note('--- responses >=400: ' + (badResponses.length ? '\n' + badResponses.join('\n') : 'none'));
  fs.writeFileSync(`${OUT}/agent-foresight-log.txt`, log.join('\n'));
  await browser.close();
  process.exit(fail ? 1 : 0);
}
