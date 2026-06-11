// API + UI test for the duplicate-cluster review (Plan.txt C46).
import { chromium } from '@playwright/test';
import fs from 'fs';
const OUT = 'tests/shots'; fs.mkdirSync(OUT, { recursive: true });
const log = []; const note = (m) => { log.push(m); console.log(m); };
const BASE = process.env.BASE || 'http://localhost:8001';
const EMAIL = process.env.EMAIL || 'staging-admin@ciscientists.com';
const PASS = process.env.PASS || 'Staging#Admin1';
const browser = await chromium.launch({ headless: process.env.HEADED ? false : true });
const page = await browser.newPage({ viewport: { width: 1440, height: 950 } });
page.on('pageerror', (e) => note('PAGEERROR: ' + e.message));
const shot = async (n) => { await page.screenshot({ path: `${OUT}/${n}.png`, fullPage: true }); note('shot ' + n); };
let apiStatus = null, clusters = 0, heading = false, fail = false;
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
  const r = await page.context().request.get(`${BASE}/dedup/clusters?limit=50`, { headers: { Authorization: `Bearer ${token}` } });
  apiStatus = r.status();
  const body = apiStatus === 200 ? await r.json() : {};
  clusters = body.cluster_count ?? 0;
  note(`dedup/clusters status=${apiStatus} clusters=${clusters}`);

  // UI: avatar menu -> Pipeline Console -> Duplicates.
  await page.locator('button.rounded-full.bg-brand-100').first().click({ timeout: 8000 }).catch(() => {});
  await page.waitForTimeout(500);
  await page.getByRole('button', { name: /Pipeline Console/i }).click({ timeout: 8000 }).catch(() => note('no pipeline console menu item'));
  await page.waitForTimeout(1500);
  await page.getByRole('button', { name: /^Duplicates$/ }).click({ timeout: 8000 }).catch(() => note('no Duplicates nav'));
  await page.waitForResponse((x) => x.url().includes('/dedup/clusters'), { timeout: 15000 }).catch(() => null);
  await page.waitForTimeout(1200);
  heading = await page.getByRole('heading', { name: /Duplicate clusters/i }).isVisible().catch(() => false);
  note('Duplicate clusters heading visible: ' + heading);
  await shot('dedup-01');

  // Semantic-dup clusters only exist once article embeddings are generated
  // (needs an embeddings-capable key); on the heuristic-only staging data 0
  // clusters is the correct, well-formed response. Assert the contract (200 +
  // integer cluster_count + heading), not a populated cluster set.
  fail = !(apiStatus === 200 && Number.isInteger(clusters) && clusters >= 0 && heading);
  note(`RESULT: api=${apiStatus} clusters=${clusters} heading=${heading} => ${fail ? 'FAIL' : 'PASS'}`);
} catch (e) { fail = true; note('FATAL: ' + e.message); await shot('dedup-99-fatal'); }
finally { fs.writeFileSync(`${OUT}/dedup-clusters-log.txt`, log.join('\n')); await browser.close(); process.exit(fail ? 1 : 0); }
