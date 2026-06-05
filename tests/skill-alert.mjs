// Headed-style UI test of the CI Skill pipeline. Drives the real React app at
// :3000 like a user: open MASH feed -> open an article -> use the new
// "Run CI Skill" control to generate a branded .docx, then verify the
// "Download .docx" button appears. Screenshots each step to tests/shots.
//
// Run:  node tests/skill-alert.mjs            (headless)
//       HEADED=1 node tests/skill-alert.mjs   (visible browser)
import { chromium } from '@playwright/test';
import fs from 'fs';

const OUT = 'tests/shots';
fs.mkdirSync(OUT, { recursive: true });
const log = [];
const note = (m) => { log.push(m); console.log(m); };

const browser = await chromium.launch({ headless: process.env.HEADED ? false : true });
const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
page.on('pageerror', (e) => note('PAGEERROR: ' + e.message));
page.on('console', (m) => { if (m.type() === 'error') note('CONSOLE.ERR: ' + m.text().slice(0, 160)); });

const shot = async (name) => {
  await page.screenshot({ path: `${OUT}/${name}.png`, fullPage: true });
  note('shot ' + name);
};

try {
  await page.goto('http://localhost:3000', { waitUntil: 'domcontentloaded', timeout: 60000 });
  await page.waitForTimeout(3000);
  note('TITLE: ' + (await page.title()));

  // 1) Open the MASH feed (most articles).
  await page.getByText(/\bMASH\b/i).first().click({ timeout: 10000 });
  await page.waitForTimeout(4000);
  await shot('skill-01-feed');

  // 2) Open the first real article card (NewsRow renders a full-width button).
  const article = page.locator('button.w-full.text-left').first();
  await article.click({ timeout: 8000 });
  await page.waitForTimeout(3500);
  await shot('skill-02-article');

  // 3) The "Run CI Skill" control must render (scroll it into view).
  const skillHeading = page.getByText(/Run CI Skill/i).first();
  await skillHeading.scrollIntoViewIfNeeded({ timeout: 8000 });
  const skillVisible = await skillHeading.isVisible().catch(() => false);
  note('Run CI Skill control visible: ' + skillVisible);

  // The skill dropdown lists the loaded skills (labels end in "Alert"),
  // distinct from the template-category dropdown ("Earnings Call", etc.).
  const selects = page.locator('select');
  const nSel = await selects.count();
  let skillOption = false, skillCount = 0;
  for (let i = 0; i < nSel; i++) {
    const opts = await selects.nth(i).locator('option').allInnerTexts().catch(() => []);
    if (opts.length && opts.every((o) => /Alert\s*$/i.test(o.trim()))) {
      skillOption = true;
      skillCount = opts.length;
      note('skill dropdown options (' + skillCount + '): ' + JSON.stringify(opts));
      break;
    }
  }
  note('skill dropdown lists ' + skillCount + ' skills');
  await shot('skill-03-control');

  // 4) Click "Run Skill" — real LLM call + branded .docx render (~15-40s).
  // Wait on the actual API response so we read has_docx definitively.
  const runBtn = page.getByRole('button', { name: /Run Skill/i });
  note('clicking Run Skill — waiting for /alert/skill response…');
  let done = false, hasDocx = false;
  try {
    const [resp] = await Promise.all([
      page.waitForResponse(
        (r) => r.url().includes('/alert/skill') && r.request().method() === 'POST',
        { timeout: 90000 },
      ),
      runBtn.click({ timeout: 8000 }),
    ]);
    note('skill response status: ' + resp.status());
    const json = await resp.json().catch(() => ({}));
    done = resp.ok();
    hasDocx = !!json.has_docx;
    note('response: skill_id=' + json.skill_id + ' has_docx=' + json.has_docx
      + ' matched_company=' + json.matched_company);
  } catch (e) {
    note('no /alert/skill response captured: ' + e.message);
  }
  await page.waitForTimeout(2000);
  await shot('skill-04-output-modal');

  // 5) Close any modal, then verify the Download .docx button appears.
  await page.getByRole('button', { name: /^Close$|×|✕/ }).first().click({ timeout: 3000 }).catch(() => {});
  await page.keyboard.press('Escape').catch(() => {});
  await page.waitForTimeout(1200);
  const dl = page.getByRole('link', { name: /Download \.docx/i }).first();
  const dlVisible = await dl.isVisible().catch(() => false);
  note('Download .docx button visible: ' + dlVisible);
  if (dlVisible) {
    await dl.scrollIntoViewIfNeeded().catch(() => {});
    const href = await dl.getAttribute('href');
    note('download href: ' + href);
  }
  await shot('skill-05-download-button');

  note(`RESULT: skillControl=${skillVisible} dropdown=${skillOption} generated=${done} apiHasDocx=${hasDocx} downloadBtn=${dlVisible}`);
} catch (e) {
  note('FATAL: ' + e.message);
  await shot('skill-99-fatal');
} finally {
  fs.writeFileSync(`${OUT}/skill-log.txt`, log.join('\n'));
  await browser.close();
}
