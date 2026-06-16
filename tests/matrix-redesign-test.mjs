// UX slice C1 — Phase×Mechanism matrix redesign. The 62-asset "Other /
// undisclosed" bucket is collapsed by default and excluded from the heat
// normalization, so real mechanism cells regain contrast (>=3 distinct cell
// background shades among visible cells). The drill-down still works.
import { chromium } from '@playwright/test';
import fs from 'fs';

const OUT = 'tests/shots';
fs.mkdirSync(OUT, { recursive: true });
const log = [];
const note = (m) => { log.push(m); console.log(m); };
const BASE = process.env.BASE || 'http://localhost:8001';
const EMAIL = process.env.EMAIL || 'dikshant.b@ciscientists.com';
const PASS = process.env.PASS || 'bhatia@770B2';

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
  await page.waitForTimeout(2500);

  await page.getByRole('button', { name: /^Intelligence$/ }).click();
  await page.waitForTimeout(2500);
  // Landscape is the default Intelligence view; the matrix renders there.
  const matrixHeading = await page.getByText(/Phase × Mechanism/i).first().isVisible().catch(() => false);
  check(matrixHeading, 'matrix renders');

  // ---- Other/undisclosed collapsed by default + toggle present ----
  const otherToggle = page.getByTestId('matrix-other-toggle');
  const hasToggle = await otherToggle.isVisible().catch(() => false);
  check(hasToggle, 'Other/undisclosed collapse toggle present');
  if (hasToggle) {
    const toggleText = await otherToggle.innerText();
    check(/show/i.test(toggleText), `Other bucket collapsed by default ("${toggleText.trim()}")`);
  }

  // ---- heat contrast: >=3 distinct cell background colors among visible cells ----
  const cells = page.locator('[data-testid="matrix-cell"]');
  const cellCount = await cells.count();
  check(cellCount > 0, `matrix has cells (${cellCount})`);
  const bgs = new Set();
  for (let i = 0; i < Math.min(cellCount, 30); i++) {
    const bg = await cells.nth(i).evaluate((el) => getComputedStyle(el).backgroundColor).catch(() => null);
    if (bg) bgs.add(bg);
  }
  note(`distinct visible cell backgrounds: ${bgs.size} (${[...bgs].join(' | ')})`);
  check(bgs.size >= 3, `>=3 distinct heat shades among real cells (got ${bgs.size})`);

  await page.screenshot({ path: `${OUT}/c1-matrix.png` });

  // ---- expanding Other reveals the muted bucket row ----
  if (hasToggle) {
    await otherToggle.click();
    await page.waitForTimeout(500);
    const expandedText = await otherToggle.innerText();
    check(/hide/i.test(expandedText), 'Other toggle expands to "hide"');
  }

  // ---- drill-down still works (a real cell opens the panel) ----
  await cells.first().click();
  await page.waitForTimeout(1500);
  const panel = await page.getByTestId('matrix-cell-panel').isVisible().catch(() => false);
  check(panel, 'cell drill-down panel opens');
  await page.screenshot({ path: `${OUT}/c1-matrix-drill.png` });
  note('shots c1-matrix*');

  note(`\nRESULT: ${fails === 0 ? 'ALL GREEN' : fails + ' FAILURES'}`);
} catch (e) {
  note('FATAL: ' + e.message);
  await page.screenshot({ path: `${OUT}/c1-fatal.png`, fullPage: true }).catch(() => {});
  fails++;
} finally {
  fs.writeFileSync(`${OUT}/matrix-redesign-log.txt`, log.join('\n'));
  await browser.close();
  process.exit(fails === 0 ? 0 : 1);
}
