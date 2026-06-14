// Shared login/setup helper for the Playwright suite (tests/*-test.mjs).
//
// Every test currently re-implements the same UI-login -> grab pharma_ci_token ->
// build an auth header + API request context boilerplate. This extracts it so new
// tests (and the scaling-plan tests) reuse one code path. Selectors are
// TEXT/ROLE-anchored (never rename nav labels — they are load-bearing test API).
//
// run-all.mjs reads only top-level tests/*.mjs, so this lib/ file is never run as a
// test itself.
//
// Usage:
//   import { login, BASE } from './lib/login.mjs';
//   const { browser, page, auth, api } = await login();
//   const r = await api.get(`${BASE}/therapy-areas`, { headers: auth });
import { chromium } from '@playwright/test';

export const BASE = process.env.BASE || 'http://localhost:8001';
export const EMAIL = process.env.EMAIL || 'dikshant.b@ciscientists.com';
export const PASS = process.env.PASS || 'bhatia@770B2';

/**
 * Launch chromium, sign in through the UI, and return a ready auth context.
 * @returns {Promise<{browser, page, token, auth, api, BASE}>}
 */
export async function login({ headed = false, viewport = { width: 1440, height: 950 } } = {}) {
  const browser = await chromium.launch({ headless: headed ? false : true });
  const page = await browser.newPage({ viewport });
  await page.goto(BASE, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await page.locator('input[type=email]').fill(EMAIL, { timeout: 20000 });
  await page.locator('input[type=password]').fill(PASS);
  await Promise.all([
    page.waitForResponse((r) => r.url().includes('/auth/login'), { timeout: 30000 }).catch(() => null),
    page.getByRole('button', { name: /^Sign in$/ }).click(),
  ]);
  await page.waitForTimeout(1500);
  const token = await page.evaluate(() => localStorage.getItem('pharma_ci_token'));
  if (!token) {
    await browser.close();
    throw new Error('login failed: no pharma_ci_token in localStorage');
  }
  const auth = { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' };
  const api = page.context().request;
  return { browser, page, token, auth, api, BASE };
}
