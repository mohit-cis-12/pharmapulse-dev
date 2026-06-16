// API + UI test for the AACT historical corpus + logistic-default flip.
// Verifies: the broad CT.gov historical corpus is loaded; the training set is now
// representative (n far larger than the ~110 tracked); logistic is the active
// backend (default); predict still works grounded; and the model-info line renders.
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

let hist = null, train = null, model = null, fc = null, modelInfoVisible = false, fail = false;

try {
  await page.goto(BASE, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await page.locator('input[type=email]').fill(EMAIL, { timeout: 20000 });
  await page.locator('input[type=password]').fill(PASS);
  await Promise.all([
    page.waitForResponse((r) => r.url().includes('/auth/login'), { timeout: 30000 }).catch(() => null),
    page.getByRole('button', { name: /^Sign in$/ }).click(),
  ]);
  // Poll for the token rather than a fixed wait — under machine load the login
  // round-trip can take >1.5s, and a null token would 401 every call below.
  let token = null;
  for (let i = 0; i < 20 && !token; i++) {
    await page.waitForTimeout(500);
    token = await page.evaluate(() => localStorage.getItem('pharma_ci_token'));
  }
  const auth = { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' };
  const api = page.context().request;

  // 1. Historical corpus loaded (sync only if empty — keeps the test fast).
  hist = await (await api.get(`${BASE}/forecast/historical/stats`, { headers: auth })).json();
  if ((hist.total || 0) < 100) {
    note('historical empty — syncing…');
    await api.post(`${BASE}/forecast/historical/sync?max_trials=2000`, { headers: auth, timeout: 240000 });
    hist = await (await api.get(`${BASE}/forecast/historical/stats`, { headers: auth })).json();
  }
  note(`historical corpus total=${hist.total} phases=${JSON.stringify(hist.by_phase)}`);

  // 2. Retrain logistic on the unioned (representative) set → n far above ~110.
  train = await (await api.post(`${BASE}/forecast/train?backend=logistic`, { headers: auth, timeout: 90000 })).json();
  note(`train: backend=${train.backend} n_train=${train.n_train} acc=${train.train_acc}`);

  // 3. Logistic is the active (default) backend.
  model = await (await api.get(`${BASE}/forecast/model`, { headers: auth })).json();
  note(`model: active_backend=${model.active_backend} n_train=${model.n_train}`);

  // 4. Predict still works, grounded + calibrated.
  fc = await (await api.post(`${BASE}/predict`, { headers: auth, timeout: 90000, data: { subject_type: 'asset', subject_value: 'efruxifermin', days: 365 } })).json();
  note(`predict: prob=${fc.probability} model_p=${fc.model_probability} insufficient=${fc.insufficient_signal}`);

  // 5. UI: Forecast tab shows the trained-model info line.
  await page.getByRole('button', { name: /^Intelligence$/ }).click({ timeout: 10000 });
  await page.waitForTimeout(600);
  await page.getByRole('button', { name: /^Forecast$/ }).click({ timeout: 10000 });
  await page.waitForTimeout(1500);
  await page.locator('[data-testid=track-record]').scrollIntoViewIfNeeded().catch(() => {});
  modelInfoVisible = await page.locator('[data-testid=model-info]').isVisible().catch(() => false);
  note(`UI model-info visible=${modelInfoVisible}`);
  await shot('aact-01');

  const histOk = hist && hist.total > 100;
  const trainOk = train && train.trained && train.n_train > 200;        // representative, >> 110
  const activeOk = model && model.active_backend === 'logistic';
  const predOk = fc && !fc.insufficient_signal && fc.probability > 0 && fc.probability < 1;
  fail = !(histOk && trainOk && activeOk && predOk && modelInfoVisible);
  note(`RESULT: hist=${histOk}(${hist.total}) train=${trainOk}(n=${train.n_train}) active=${activeOk} pred=${predOk} ui=${modelInfoVisible} => ${fail ? 'FAIL' : 'PASS'}`);
} catch (e) {
  fail = true;
  note('FATAL: ' + e.message);
  await shot('aact-99-fatal');
} finally {
  fs.writeFileSync(`${OUT}/aact-log.txt`, log.join('\n'));
  await browser.close();
  process.exit(fail ? 1 : 0);
}
