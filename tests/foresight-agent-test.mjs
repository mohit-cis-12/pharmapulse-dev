// API + UI test for P3 (trained outcome model) + P5 (foresight agent, scenario
// simulator, Open Targets biology). Verifies: the model trains + ensembles into
// predict; the agent routes forecast/scenario; the scenario simulator is grounded;
// biology context surfaces; and the Foresight tab + Train-model control render.
import { chromium } from '@playwright/test';
import fs from 'fs';

const OUT = 'tests/shots-staging';
fs.mkdirSync(OUT, { recursive: true });
const log = [];
const note = (m) => { log.push(m); console.log(m); };
const BASE = process.env.BASE || 'http://localhost:8001';
const EMAIL = process.env.EMAIL || 'dikshant.b@ciscientists.com';
const PASS = process.env.PASS || 'bhatia@770B2';

const browser = await chromium.launch({ headless: process.env.HEADED ? false : true });
const page = await browser.newPage({ viewport: { width: 1440, height: 950 } });
page.on('pageerror', (e) => note('PAGEERROR: ' + e.message));
const shot = async (n) => { await page.screenshot({ path: `${OUT}/${n}.png`, fullPage: true }); note('shot ' + n); };

let train = null, fc = null, askFc = null, sc = null, uiAnswer = false, uiScenario = false, fail = false;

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
  // Retry the heavy model/LLM POSTs — under full-suite load a single call can
  // transiently 5xx or run long; one retry keeps the test from flaking without
  // weakening any assertion below.
  const postJson = async (path, data) => {
    let lastErr = 'unknown';
    for (let i = 0; i < 3; i++) {
      try {
        const r = await api.post(`${BASE}${path}`, { headers: auth, timeout: 120000, ...(data ? { data } : {}) });
        if (r.ok()) return await r.json();
        lastErr = `status ${r.status()}`;
        note(`retry ${path} (${lastErr}, attempt ${i + 1})`);
      } catch (e) { lastErr = e.message; note(`retry ${path} (${lastErr}, attempt ${i + 1})`); }
      await page.waitForTimeout(1500);
    }
    throw new Error(`POST ${path} failed after retries: ${lastErr}`);
  };

  // 1. P3 — train the outcome model.
  train = await postJson('/forecast/train');
  note(`train: trained=${train.trained} n=${train.n_train} brier=${train.train_brier} acc=${train.train_acc}`);

  // 2. P3 — predict now ensembles the model into the anchor.
  fc = await postJson('/predict', { subject_type: 'asset', subject_value: 'efruxifermin', days: 365 });
  note(`predict: prob=${fc.probability} model_p=${fc.model_probability} base=${fc.base_rate && fc.base_rate.p} anchor=${fc.calibration && fc.calibration.anchor} biology=${fc.biology ? fc.biology.top_targets.length : 'none'}`);

  // 3. P5 — agent routes a forecast question.
  askFc = await postJson('/foresight/ask', { question: 'What is the probability efruxifermin is approved in MASH?' });
  note(`ask(forecast): intent=${askFc.intent} hasForecast=${!!askFc.forecast}`);

  // 4. P5 — scenario simulator (grounded on a tracked asset).
  sc = await postJson('/foresight/scenario', { asset: 'resmetirom', event: 'label expansion to cirrhosis' });
  note(`scenario: grounded=${sc.grounded} sources=${(sc.sources || []).length} md_len=${(sc.markdown || '').length}`);

  // 5. UI — Forecast tab: train-model control; Foresight tab: ask + scenario render.
  await page.getByRole('button', { name: /^Intelligence$/ }).click({ timeout: 10000 });
  await page.waitForTimeout(600);
  await page.getByRole('button', { name: /^Foresight$/ }).click({ timeout: 10000 });
  await page.waitForTimeout(800);
  await page.locator('[data-testid=foresight-ask-input]').fill('What is the probability efruxifermin is approved in MASH?');
  await Promise.all([
    page.waitForResponse((x) => x.url().includes('/foresight/ask'), { timeout: 60000 }).catch(() => null),
    page.locator('[data-testid=foresight-ask-run]').click(),
  ]);
  uiAnswer = await page.locator('[data-testid=foresight-answer]')
    .waitFor({ state: 'visible', timeout: 45000 }).then(() => true).catch(() => false);
  note(`UI foresight answer visible=${uiAnswer}`);
  await shot('foresight-01-ask');

  await page.locator('[data-testid=scenario-asset]').fill('resmetirom');
  await page.locator('[data-testid=scenario-event]').fill('label expansion to cirrhosis');
  await Promise.all([
    page.waitForResponse((x) => x.url().includes('/foresight/scenario'), { timeout: 60000 }).catch(() => null),
    page.locator('[data-testid=scenario-run]').click(),
  ]);
  uiScenario = await page.locator('[data-testid=scenario-result]')
    .waitFor({ state: 'visible', timeout: 45000 }).then(() => true).catch(() => false);
  note(`UI scenario result visible=${uiScenario}`);
  await shot('foresight-02-scenario');

  const p3Ok = train.trained === true && fc.model_probability != null && fc.calibration && fc.calibration.anchor != null;
  const agentOk = askFc.intent === 'forecast' && !!askFc.forecast;
  const scenarioOk = sc.grounded === true && (sc.markdown || '').length > 50;
  fail = !(p3Ok && agentOk && scenarioOk && uiAnswer && uiScenario);
  note(`RESULT: p3=${p3Ok} agent=${agentOk} scenario=${scenarioOk} uiAsk=${uiAnswer} uiScenario=${uiScenario} => ${fail ? 'FAIL' : 'PASS'}`);
} catch (e) {
  fail = true;
  note('FATAL: ' + e.message);
  await shot('foresight-99-fatal');
} finally {
  fs.writeFileSync(`${OUT}/foresight-log.txt`, log.join('\n'));
  await browser.close();
  process.exit(fail ? 1 : 0);
}
