// UX slice D2 — junk-entity suppression. Obvious non-entities (US states as
// companies, 'placebo'/'N/A') are hidden from the Competitors browser by
// default; a "Show unreviewed (N)" toggle reveals them. Seeds a junk
// 'Colorado' company mention, asserts default hides it + the X-Unreviewed-Count
// header counts it, include_unreviewed=true reveals it, and the UI toggle shows.
import { chromium } from '@playwright/test';
import { execSync } from 'child_process';
import fs from 'fs';

const OUT = 'tests/shots';
fs.mkdirSync(OUT, { recursive: true });
const log = [];
const note = (m) => { log.push(m); console.log(m); };
const BASE = process.env.BASE || 'http://localhost:8001';
const EMAIL = process.env.EMAIL || 'dikshant.b@ciscientists.com';
const PASS = process.env.PASS || 'bhatia@770B2';
const DOCKER = process.env.DOCKER || 'C:\\Program Files\\Docker\\Docker\\resources\\bin\\docker.exe';
const PG = 'pharmaci_staging-postgres-1';
const psql = (sql) => execSync(`"${DOCKER}" exec ${PG} psql -U postgres -d pharma_ci -t -A -c "${sql.replace(/"/g, '\\"')}"`, { encoding: 'utf8' }).trim();

let fails = 0;
const check = (cond, msg) => { note(`${cond ? 'PASS' : 'FAIL'}: ${msg}`); if (!cond) fails++; };

const browser = await chromium.launch({ headless: process.env.HEADED ? false : true });
const page = await browser.newPage({ viewport: { width: 1440, height: 950 } });
page.on('pageerror', (e) => note('PAGEERROR: ' + e.message));

let seededArticle = null;
try {
  // ---- seed: a real article + a 'Colorado' company entity mention on it ----
  // article_entities.normalized_value drives the /entities browse aggregation.
  seededArticle = psql("SELECT id FROM articles WHERE status='processed' ORDER BY created_at DESC LIMIT 1");
  check(!!seededArticle, `found a host article to attach the junk mention (${seededArticle})`);
  psql(`DELETE FROM article_entities WHERE normalized_value='Colorado'`);
  psql(`INSERT INTO article_entities (id, article_id, entity_type, entity_value, normalized_value, confidence) VALUES (gen_random_uuid(), '${seededArticle}', 'company', 'Colorado', 'Colorado', 0.9)`);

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
  const hdr = { Authorization: `Bearer ${token}` };

  // ---- default browse hides Colorado + counts it in the header ----
  const def = await req.get(`${BASE}/entities?type=company&limit=200`, { headers: hdr });
  const defItems = await def.json();
  const defHasColorado = defItems.some((e) => e.name === 'Colorado');
  check(!defHasColorado, 'default company browse hides the junk "Colorado"');
  const unreviewed = Number(def.headers()['x-unreviewed-count'] || '0');
  check(unreviewed >= 1, `X-Unreviewed-Count header reports hidden junk (${unreviewed})`);

  // ---- include_unreviewed=true reveals it ----
  const all = await (await req.get(`${BASE}/entities?type=company&limit=200&include_unreviewed=true`, { headers: hdr })).json();
  check(all.some((e) => e.name === 'Colorado'), 'include_unreviewed=true reveals "Colorado"');

  // ---- 'placebo' as a product is also junk ----
  psql(`DELETE FROM article_entities WHERE normalized_value='Placebo' AND entity_type='product'`);
  psql(`INSERT INTO article_entities (id, article_id, entity_type, entity_value, normalized_value, confidence) VALUES (gen_random_uuid(), '${seededArticle}', 'product', 'Placebo', 'Placebo', 0.9)`);
  const prods = await (await req.get(`${BASE}/entities?type=product&limit=200`, { headers: hdr })).json();
  check(!prods.some((e) => e.name === 'Placebo'), 'default product browse hides "Placebo"');

  // ---- UI: Competitors browse shows the "Show unreviewed (N)" toggle ----
  await page.getByRole('button', { name: /^Competitors$/ }).click();
  await page.waitForTimeout(2500);
  const toggle = page.getByTestId('show-unreviewed');
  const toggleVisible = await toggle.isVisible().catch(() => false);
  check(toggleVisible, 'Show-unreviewed toggle visible in Competitors browse');
  if (toggleVisible) {
    const noColoradoBefore = !(await page.getByText('Colorado', { exact: true }).first().isVisible().catch(() => false));
    check(noColoradoBefore, 'Colorado not shown in the UI list by default');
    await toggle.click();
    await page.waitForTimeout(2000);
    const coloradoNow = await page.getByText('Colorado', { exact: true }).first().isVisible().catch(() => false);
    check(coloradoNow, 'toggling reveals Colorado in the UI list');
  }
  await page.screenshot({ path: `${OUT}/d2-junk.png` });
  note('shot d2-junk');

  note(`\nRESULT: ${fails === 0 ? 'ALL GREEN' : fails + ' FAILURES'}`);
} catch (e) {
  note('FATAL: ' + e.message);
  await page.screenshot({ path: `${OUT}/d2-fatal.png`, fullPage: true }).catch(() => {});
  fails++;
} finally {
  try {
    psql(`DELETE FROM article_entities WHERE normalized_value='Colorado'`);
    psql(`DELETE FROM article_entities WHERE normalized_value='Placebo' AND entity_type='product'`);
  } catch { /* best effort */ }
  fs.writeFileSync(`${OUT}/junk-suppression-log.txt`, log.join('\n'));
  await browser.close();
  process.exit(fails === 0 ? 0 : 1);
}
