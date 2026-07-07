// CI Scientists Live — DEPLOYED-stack smoke (real backend, real DB, real browser).
// Runs against the live app at http://127.0.0.1:8000 with an injected admin token
// (minted by the runner). Creates a clearly-named PLAYWRIGHT- event end to end
// against the real /live API; the runner deletes it afterwards. No mocking.
import { test, expect } from '@playwright/test';

const TOKEN = process.env.PW_TOKEN || '';
const TITLE = `PLAYWRIGHT-${process.env.PW_STAMP || 'SMOKE'}`;

test('deployed Live Events — real create round-trip', async ({ page }) => {
  await page.addInitScript((t) => localStorage.setItem('pharma_ci_token', t), TOKEN);
  await page.goto('/');

  // The Live Events tab is in the deployed nav; open it.
  await page.getByText('Live Events', { exact: true }).first().click({ timeout: 25000 });

  // Real /live/config loads (real indications); create an event.
  await page.getByTestId('new-event-btn').first().click({ timeout: 15000 });
  await expect(page.getByTestId('live-event-modal')).toBeVisible();
  await page.getByTestId('ev-title').fill(TITLE);
  await page.getByTestId('ev-feed-BC_HRP').click();
  await page.getByTestId('ev-datetime').fill('2026-07-29T17:00');
  await page.getByTestId('ev-save').click();

  // Real POST → real DB → navigates to the detail page.
  await expect(page.getByRole('heading', { name: TITLE })).toBeVisible({ timeout: 15000 });
  await expect(page.getByText('Scheduled', { exact: true })).toBeVisible();

  // Back to the calendar — it's in the real list.
  await page.getByTestId('back-to-calendar').click();
  await expect(page.getByTestId('event-row')).toContainText(TITLE);
});
