// Focused 2nd pass: Agent RAG answer quality, article detail, and the news
// feed "On-topic monitoring" lens (does the off-topic filter change counts?).
import { chromium } from '@playwright/test';
import fs from 'fs';
const OUT = 'tests/shots-staging'; fs.mkdirSync(OUT, { recursive: true });
const log = []; const note = (m) => { log.push(m); console.log(m); };
const BASE = process.env.BASE || 'http://localhost:8001';
const browser = await chromium.launch({ headless: true });
const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
const errs = [];
page.on('console', (m) => { if (m.type() === 'error') errs.push(m.text().slice(0, 160)); });
page.on('pageerror', (e) => errs.push('PAGEERR ' + e.message));
const shot = (n) => page.screenshot({ path: `${OUT}/${n}.png`, fullPage: true }).then(() => note('shot ' + n)).catch(() => {});
const peek = async (l) => { const t = (await page.evaluate(() => document.body.innerText || '')).replace(/\n{2,}/g, '\n').trim(); note(`--- ${l} (${t.length}c) ---\n${t.slice(0, 1100)}\n---`); };

try {
  await page.goto(BASE, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await page.locator('input[type=email]').fill('staging-admin@ciscientists.com', { timeout: 20000 });
  await page.locator('input[type=password]').fill('Staging#Admin1');
  await Promise.all([
    page.waitForResponse((r) => r.url().includes('/auth/login'), { timeout: 30000 }).catch(() => null),
    page.getByRole('button', { name: /^Sign in$/ }).click(),
  ]);
  await page.waitForTimeout(2500);

  // ---- AGENT: click a suggestion to fire a real RAG query ----
  await page.getByText(/^Agent$/).first().click({ timeout: 8000 });
  await page.waitForTimeout(1500);
  note('\n### AGENT');
  const [chatResp] = await Promise.all([
    page.waitForResponse((r) => /\/chat/.test(r.url()), { timeout: 90000 }).catch(() => null),
    page.getByText(/What has Madrigal announced in MASH recently/i).click({ timeout: 8000 }),
  ]);
  note('chat HTTP: ' + (chatResp ? chatResp.status() : 'n/a'));
  // wait for the answer to render (not the loading text)
  await page.waitForFunction(() => !/Searching the archive/.test(document.body.innerText) || /error/i.test(document.body.innerText), null, { timeout: 90000 }).catch(() => note('chat wait timeout'));
  await page.waitForTimeout(2000);
  await shot('p2-01-agent-answer');
  await peek('AGENT ANSWER');

  // ---- NEWS feed → article detail ----
  await page.getByText(/^News$/).first().click({ timeout: 8000 });
  await page.waitForTimeout(2500);
  await page.getByText(/\bMASH\b/i).first().click({ timeout: 9000 });
  await page.waitForTimeout(3000);
  note('\n### FEED LENS COUNTS');
  // Capture item counts under each lens
  for (const lens of ['Leadership brief', 'On-topic monitoring', 'Everything']) {
    await page.getByText(new RegExp('^' + lens + '$', 'i')).first().click({ timeout: 6000 }).catch(() => note('lens ' + lens + ' not clickable'));
    await page.waitForTimeout(2000);
    const cnt = await page.evaluate(() => {
      const m = document.body.innerText.match(/(\d+)\s+items/);
      return m ? m[1] : '?';
    });
    note(`lens "${lens}": ${cnt} items`);
    await shot('p2-lens-' + lens.replace(/\s+/g, '-'));
  }

  // open first article
  note('\n### ARTICLE DETAIL');
  const art = page.locator('[role="button"], article, a').filter({ hasText: /\w{30,}/ }).first();
  await art.click({ timeout: 8000 }).catch(() => note('article click failed'));
  await page.waitForTimeout(3000);
  await shot('p2-02-article');
  await peek('ARTICLE DETAIL');

} catch (e) {
  note('FATAL ' + e.message); await shot('p2-99-fatal');
} finally {
  note('\nCONSOLE/PAGE ERRORS (' + errs.length + ' uniq ' + new Set(errs).size + '):\n' + [...new Set(errs)].join('\n'));
  fs.writeFileSync(`${OUT}/pass2-log.txt`, log.join('\n'));
  await browser.close();
}
