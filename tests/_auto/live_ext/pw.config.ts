// Dedicated Playwright config for the Live Events Phase-0 frontend E2E.
// Serves the PRE-BUILT production bundle (PW_DIST) via `vite preview` on a
// throwaway port; the spec mocks the backend. Kept separate from the repo's
// root playwright.config.ts so it never disturbs the main e2e setup.
import { defineConfig, devices } from '@playwright/test';

const PORT = 4188;
const DIST = process.env.PW_DIST || './tests/_auto/live_ext/.pw_dist';

export default defineConfig({
  testDir: '.',
  testMatch: '**/*.pw.spec.ts',
  reporter: [['line']],
  timeout: 90000,
  use: {
    baseURL: `http://localhost:${PORT}`,
    screenshot: 'only-on-failure',
    trace: 'off',
    // Fake media so the Studio's MediaRecorder / AudioContext run headlessly;
    // getDisplayMedia itself is overridden per-test with a fabricated stream.
    launchOptions: {
      args: [
        '--use-fake-ui-for-media-stream',
        '--use-fake-device-for-media-stream',
        '--autoplay-policy=no-user-gesture-required',
      ],
    },
  },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }],
  webServer: {
    command: `npx vite preview --outDir "${DIST}" --port ${PORT} --strictPort`,
    port: PORT,
    reuseExistingServer: false,
    timeout: 60000,
  },
});
