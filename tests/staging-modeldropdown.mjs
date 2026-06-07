import { chromium } from '@playwright/test';
const BASE = process.env.BASE || 'http://localhost:8001';
const browser = await chromium.launch({ headless: true });
const page = await browser.newPage({ viewport: { width: 1440, height: 1100 } });
const errs = []; page.on('console', m => { if (m.type()==='error') errs.push(m.text().slice(0,140)); });
page.on('pageerror', e => errs.push('PAGEERR '+e.message));
const log = m => console.log(m);
try {
  await page.goto(BASE, { waitUntil:'domcontentloaded', timeout:60000 });
  await page.locator('input[type=email]').fill('staging-admin@ciscientists.com');
  await page.locator('input[type=password]').fill('Staging#Admin1');
  await Promise.all([ page.waitForResponse(r=>r.url().includes('/auth/login')).catch(()=>null), page.getByRole('button',{name:/^Sign in$/}).click() ]);
  await page.waitForTimeout(2500);
  await page.locator('header button.rounded-full').last().click();
  await page.waitForTimeout(400);
  await page.getByText(/Team & Access/i).click();
  await page.waitForTimeout(800);
  await Promise.all([ page.waitForResponse(r=>r.url().includes('/ai-settings')).catch(()=>null), page.getByRole('button',{name:/^AI Models$/}).click() ]);
  await page.waitForTimeout(1800);

  // Robust card locator: the card that contains the "Alert Generation" heading.
  const card = page.locator('div.rounded-xl').filter({ has: page.getByRole('heading', { name: 'Alert Generation' }) }).first();
  // Ensure provider is OpenAI for this check.
  await card.getByText(/^OpenAI$/).click().catch(()=>{});
  await page.waitForTimeout(300);
  // If showing the free-text input (saved model was custom), reveal the dropdown.
  const reveal = card.getByRole('button', { name: /Choose from the model list/i });
  if (await reveal.count()) { await reveal.click(); await page.waitForTimeout(300); }

  const sel = card.locator('select').first();
  const optO = await sel.locator('option').allTextContents();
  log('OpenAI options: ' + JSON.stringify(optO));
  log('  GPT-5.5? ' + optO.some(t=>/GPT-5\.5/.test(t)) + ' | 4o mini? ' + optO.some(t=>/4o mini/i.test(t)) + ' | Custom? ' + optO.some(t=>/Custom/i.test(t)));

  await card.getByText(/Anthropic Claude/i).click(); await page.waitForTimeout(400);
  const optA = await card.locator('select').first().locator('option').allTextContents();
  log('Anthropic options: ' + JSON.stringify(optA));
  log('  Opus 4.8? ' + optA.some(t=>/Opus 4\.8/.test(t)) + ' | Haiku 4.5? ' + optA.some(t=>/Haiku 4\.5/.test(t)));

  await card.getByText(/Google Gemini/i).click(); await page.waitForTimeout(400);
  const optG = await card.locator('select').first().locator('option').allTextContents();
  log('Gemini options: ' + JSON.stringify(optG));
  log('  2.0 Flash? ' + optG.some(t=>/2\.0 Flash/.test(t)) + ' | 1.5 Flash? ' + optG.some(t=>/1\.5 Flash/.test(t)));
  // No save — leave staging config untouched.
} catch(e){ log('FATAL '+e.message); }
finally { log('console errors: '+(errs.length?[...new Set(errs)].join(' | '):'none')); await browser.close(); }
