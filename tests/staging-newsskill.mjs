import { chromium } from '@playwright/test';
const BASE = process.env.BASE || 'http://localhost:8001';
const browser = await chromium.launch({ headless: true });
const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
const errs = []; const log = m => console.log(m);
page.on('console', m => { if (m.type()==='error') errs.push(m.text().slice(0,140)); });
page.on('pageerror', e => errs.push('PAGEERR '+e.message));
const has = async re => (await page.getByText(re).count()) > 0;
try {
  await page.goto(BASE, { waitUntil:'domcontentloaded', timeout:60000 });
  await page.locator('input[type=email]').fill('staging-admin@ciscientists.com');
  await page.locator('input[type=password]').fill('Staging#Admin1');
  await Promise.all([ page.waitForResponse(r=>r.url().includes('/auth/login')).catch(()=>null), page.getByRole('button',{name:/^Sign in$/}).click() ]);
  await page.waitForTimeout(2500);
  // News → MASH feed → open first article
  await page.getByText(/^News$/).first().click({ timeout: 8000 });
  await page.waitForTimeout(2000);
  await page.getByText(/\bMASH\b/i).first().click({ timeout: 9000 }).catch(()=>log('no MASH feed'));
  await page.waitForTimeout(2500);
  // open first article card
  const art = page.locator('button.w-full.text-left').first();
  await art.click({ timeout: 8000 }).catch(()=>log('article click fallback'));
  await page.waitForTimeout(3000);
  log('Generate CI Alert present: ' + (await has(/Generate CI Alert/i)));
  log('Trigger/Regenerate Alert present: ' + (await has(/Regenerate Alert|Trigger Alert/i)));
  log('Run CI Skill present: ' + (await has(/Run CI Skill/i)));
  log('Run Skill button present: ' + (await has(/^Run Skill$/i)));
  await page.screenshot({ path: 'tests/shots-staging/news-skillonly.png', fullPage: true });

  // Run the skill to confirm it still works
  const [resp] = await Promise.all([
    page.waitForResponse(r => /\/articles\/.+\/alert\/skill/.test(r.url()), { timeout: 90000 }).catch(()=>null),
    page.getByRole('button', { name: /^Run Skill$/i }).click({ timeout: 8000 }).catch(()=>log('no Run Skill btn')),
  ]);
  log('POST /articles/{id}/alert/skill → HTTP ' + (resp?resp.status():'n/a'));
  await page.waitForTimeout(4000);
  const body = (await page.evaluate(()=>document.body.innerText||''));
  log('output modal opened (Generated Alert): ' + /Generated Alert/i.test(body));
  await page.screenshot({ path: 'tests/shots-staging/news-skillrun.png', fullPage: true });
} catch(e){ log('FATAL '+e.message); }
finally { log('console errors: '+(errs.length?[...new Set(errs)].join(' | '):'none')); await browser.close(); }
