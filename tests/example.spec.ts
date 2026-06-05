import { test, expect } from '@playwright/test';

test('take a screenshot of a page', async ({ page }) => {
  await page.goto('https://example.com');
  await page.screenshot({ path: 'screenshot.png' });
  await expect(page).toHaveTitle(/Example/);
});
