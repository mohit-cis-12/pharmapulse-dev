import { chromium } from 'playwright';
const BASE = 'http://localhost:8000';
const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1600, height: 1200 } });
await page.goto(BASE, { waitUntil: 'domcontentloaded' });
await page.locator('input[type=email]').fill('dikshant.b@ciscientists.com');
await page.locator('input[type=password]').fill('bhatia@770B2');
await page.locator('button[type=submit]').first().click();
await page.waitForTimeout(2500);

for (const NAME of ['Breast Cancer- HR+/HER2- Intelligence', 'MASH Intelligence']) {
  await page.locator('nav a, header a, button, a').filter({ hasText: /^\s*news\s*$/i }).first().click().catch(() => {});
  await page.waitForTimeout(1500);
  await page.getByText(NAME, { exact: true }).first().click().catch(() => {});
  const items = page.locator('li').filter({ hasText: /.{30,}/ });
  await items.first().waitFor({ state: 'visible', timeout: 25000 }).catch(() => {});
  await page.waitForTimeout(1200);
  await Promise.all([
    page.waitForResponse((r) => /\/articles\/.+\/alert-skills/.test(r.url()), { timeout: 25000 }).catch(() => null),
    items.first().click().catch(() => {}),
  ]);
  await page.waitForTimeout(2500);
  const t = await page.locator('body').innerText();
  console.log(`\n===== ${NAME} =====`);
  console.log('includes feedName:', t.includes(NAME));
  console.log('first 260 chars of page text:\n', JSON.stringify(t.slice(0, 260)));
}
await browser.close();
