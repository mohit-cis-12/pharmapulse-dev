// Playwright config for the DEPLOYED-stack smoke — targets the live app already
// served at http://127.0.0.1:8000 (no webServer; the real backend is running).
import { defineConfig, devices } from '@playwright/test';

export default defineConfig({
  testDir: '.',
  testMatch: '**/deployed_smoke.pw.spec.ts',
  reporter: [['line']],
  timeout: 60000,
  use: {
    baseURL: process.env.PW_BASE_URL || 'http://127.0.0.1:8000',
    screenshot: 'only-on-failure',
    trace: 'off',
  },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }],
});
