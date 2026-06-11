// DeepSeek provider integration test.
// API: /ai-settings exposes deepseek in providers; active profiles run on it;
//      PUT accepts deepseek models and rejects unknown providers.
// UI:  Admin -> AI Models shows DeepSeek as a selectable provider.
import { chromium } from '@playwright/test';
import fs from 'fs';

const OUT = 'tests/shots';
fs.mkdirSync(OUT, { recursive: true });
const log = [];
const note = (m) => { log.push(m); console.log(m); };
const BASE = process.env.BASE || 'http://localhost:8001';
const EMAIL = process.env.EMAIL || 'staging-admin@ciscientists.com';
const PASS = process.env.PASS || 'change-me-staging';

let fails = 0;
const check = (cond, msg) => { note(`${cond ? 'PASS' : 'FAIL'}: ${msg}`); if (!cond) fails++; };

const browser = await chromium.launch({ headless: process.env.HEADED ? false : true });
const page = await browser.newPage({ viewport: { width: 1440, height: 950 } });
page.on('pageerror', (e) => note('PAGEERROR: ' + e.message));

try {
  await page.goto(BASE, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await page.locator('input[type=email]').fill(EMAIL, { timeout: 20000 });
  await page.locator('input[type=password]').fill(PASS);
  await page.getByRole('button', { name: /^Sign in$/ }).click();
  let token = null;
  for (let i = 0; i < 20 && !token; i++) {
    await page.waitForTimeout(500);
    token = await page.evaluate(() => localStorage.getItem('pharma_ci_token'));
  }
  check(!!token, 'logged in');
  const req = page.context().request;
  const hdr = { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' };

  // ---- API: providers catalogue includes deepseek ----
  const settings = await (await req.get(`${BASE}/ai-settings`, { headers: hdr })).json();
  check(Array.isArray(settings.providers) && settings.providers.includes('deepseek'), `providers catalogue includes deepseek (${settings.providers})`);
  check(settings.collation.provider === 'deepseek', `collation profile on deepseek (got ${settings.collation.provider})`);
  check(settings.alert.provider === 'deepseek', `alert profile on deepseek (got ${settings.alert.provider})`);
  check(settings.collation.model === 'deepseek-chat', `collation model deepseek-chat (got ${settings.collation.model})`);

  // ---- API: PUT roundtrip with a deepseek model ----
  const putR = await req.put(`${BASE}/ai-settings/alert`, { headers: hdr, data: { provider: 'deepseek', model: 'deepseek-reasoner' } });
  check(putR.status() === 200, `PUT alert -> deepseek-reasoner accepted (${putR.status()})`);
  const back = await req.put(`${BASE}/ai-settings/alert`, { headers: hdr, data: { provider: 'deepseek', model: 'deepseek-chat' } });
  check(back.status() === 200, 'PUT alert back to deepseek-chat');

  // ---- API: unknown provider rejected ----
  const badPut = await req.put(`${BASE}/ai-settings/alert`, { headers: hdr, data: { provider: 'closedai', model: 'x' } });
  check(badPut.status() === 422, `unknown provider rejected with 422 (got ${badPut.status()})`);

  // ---- UI: avatar menu -> Team & Access (admin) -> AI Models shows DeepSeek ----
  await page.locator('button[class*="rounded-full"]').first().click();
  await page.waitForTimeout(600);
  await page.getByText('Team & Access').click();
  await page.waitForTimeout(1200);
  await page.getByRole('button', { name: /AI Models/i }).click();
  await page.waitForTimeout(1500);
  const dsVisible = await page.getByText('DeepSeek').first().isVisible().catch(() => false);
  check(dsVisible, 'DeepSeek visible in AI Models settings');
  const dsCount = await page.getByText('DeepSeek').count();
  check(dsCount >= 2, `DeepSeek appears for multiple profiles (${dsCount} occurrences)`);
  const modelOption = await page.getByText(/deepseek-chat/).first().isVisible().catch(() => false);
  check(modelOption, 'deepseek-chat model visible');
  await page.screenshot({ path: `${OUT}/deepseek-settings.png`, fullPage: true });
  note('shot deepseek-settings');

  note(`\nRESULT: ${fails === 0 ? 'ALL GREEN' : fails + ' FAILURES'}`);
} catch (e) {
  note('FATAL: ' + e.message);
  await page.screenshot({ path: `${OUT}/deepseek-fatal.png`, fullPage: true }).catch(() => {});
  fails++;
} finally {
  fs.writeFileSync(`${OUT}/deepseek-log.txt`, log.join('\n'));
  await browser.close();
  process.exit(fails === 0 ? 0 : 1);
}
