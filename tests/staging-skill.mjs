import { chromium } from '@playwright/test';
const BASE = process.env.BASE || 'http://localhost:8001';
const browser = await chromium.launch({ headless: true });
const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
const errs = []; const log = m => console.log(m);
page.on('console', m => { if (m.type()==='error') errs.push(m.text().slice(0,140)); });
page.on('pageerror', e => errs.push('PAGEERR '+e.message));
const SAMPLE = 'Madrigal Pharmaceuticals reported strong Q1 2026 results with Rezdiffra net sales of $311 million, up 127% year over year, driven by MASH demand and expanded prescriber adoption across the United States. Management raised full-year guidance.';
try {
  await page.goto(BASE, { waitUntil:'domcontentloaded', timeout:60000 });
  await page.locator('input[type=email]').fill('staging-admin@ciscientists.com');
  await page.locator('input[type=password]').fill('Staging#Admin1');
  await Promise.all([ page.waitForResponse(r=>r.url().includes('/auth/login')).catch(()=>null), page.getByRole('button',{name:/^Sign in$/}).click() ]);
  await page.waitForTimeout(2500);

  // Summarize tab
  await page.getByText(/^Summarize$/).first().click({ timeout: 8000 });
  await page.waitForTimeout(2000);
  // pick a skill (click the first skill option if shown)
  await page.getByText(/Earnings/i).first().click({ timeout: 6000 }).catch(()=>log('skill auto-selected?'));
  await page.waitForTimeout(400);
  // paste source into the main intake textarea
  const ta = page.locator('textarea').first();
  await ta.fill(SAMPLE, { timeout: 8000 });
  await page.waitForTimeout(400);
  // click Generate Branded Alert and wait for the skill run
  const [resp] = await Promise.all([
    page.waitForResponse(r => /\/skills\/.+\/run/.test(r.url()), { timeout: 90000 }).catch(()=>null),
    page.getByRole('button', { name: /Generate Branded Alert/i }).click({ timeout: 8000 }),
  ]);
  log('POST /skills/{id}/run → HTTP ' + (resp?resp.status():'n/a'));
  await page.waitForTimeout(4000);
  const body = (await page.evaluate(()=>document.body.innerText||'')).replace(/\n{2,}/g,'\n');
  const errShown = /could not generate|Couldn.t reach|error generating|Unsupported value|temperature/i.test(body);
  log('error message shown on screen: ' + errShown);
  log('output has Download/.docx affordance: ' + /download|\.docx/i.test(body));
  // peek the headline area
  const m = body.match(/Rezdiffra|Madrigal|Q1 2026/i);
  log('output mentions the company/topic: ' + !!m);
  await page.screenshot({ path: 'tests/shots-staging/skill-summarize.png', fullPage: true });
} catch(e){ log('FATAL '+e.message); await page.screenshot({path:'tests/shots-staging/skill-fatal.png',fullPage:true}).catch(()=>{}); }
finally { log('console errors: '+(errs.length?[...new Set(errs)].join(' | '):'none')); await browser.close(); }
