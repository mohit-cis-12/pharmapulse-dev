// CI Scientists Live — Phase 0 frontend E2E (real browser, mocked backend).
// Serves the PRODUCTION bundle and mocks /me + /live/* so the full schedule flow
// is exercised end-to-end without a running backend or any prod touch (DOCS 18 §5,
// 10 §4). Auth is bypassed by seeding the localStorage bearer token + mocking /me.
import { test, expect, type Route } from '@playwright/test';

const ME = {
  id: 'u1', email: 'admin@test.local', name: 'Admin',
  role: 'admin', is_admin: true, permissions: [],
};

const CONFIG = {
  event_types: ['earnings_call', 'investor_conference', 'medical_congress', 'kol_webinar', 'rd_day', 'other'],
  feed_keys: [{ key: 'BC_HRP', label: 'Breast Cancer (HR+)' }, { key: 'MASH', label: 'MASH' }],
  timezones: ['Asia/Kolkata', 'America/New_York', 'Europe/London'],
  asr: {
    engines: { primary: ['gemini', 'openai', 'groq', 'faster_whisper'], live: ['faster_whisper'] },
    default_engine: 'gemini', models: {}, labels: {}, cost_rates: {},
  },
  defaults: { duration_min: 60, timezone: 'Asia/Kolkata', keep_video: false, slide_capture: true },
  disk: { max_gb: 40 },
};

test('schedule a live event end to end', async ({ page }) => {
  let created: Record<string, unknown> | null = null;

  await page.addInitScript(() => localStorage.setItem('pharma_ci_token', 'e2e-token'));

  // NB: we deliberately do NOT add a catch-all API mock. Unmocked boot calls
  // (notifications, brief, etc.) fall through to the preview server, get the SPA
  // index.html, and res.json() throws INSIDE each component's own try/catch —
  // a graceful error state, never a render crash. Returning a wrong-shaped stub
  // instead would crash render (e.g. NotificationBell's res.items.map).
  await page.route('**/me', (r) => r.fulfill({ json: ME }));
  await page.route('**/live/config', (r) => r.fulfill({ json: CONFIG }));
  await page.route('**/live/events**', async (route: Route) => {
    const req = route.request();
    const path = new URL(req.url()).pathname;
    if (req.method() === 'POST' && path.endsWith('/live/events')) {
      const b = JSON.parse(req.postData() || '{}');
      created = {
        id: 'ev-1', title: b.title, company: b.company ?? null, ticker: b.ticker ?? null,
        event_type: b.event_type, feed_keys: b.feed_keys, status: 'scheduled',
        starts_at: '2026-07-29T11:30:00+00:00',
        starts_at_local: (b.starts_at_local ?? '2026-07-29T17:00:00') + '+05:30',
        timezone: b.timezone, duration_min: b.duration_min ?? 60, webcast_url: null, notes: null,
        embargo_at: null, config: b.config ?? {}, article_id: null, active_session_id: null,
        catalyst_id: 'cat-1', created_by: 'u1',
        created_at: '2026-07-07T00:00:00Z', updated_at: '2026-07-07T00:00:00Z',
      };
      return route.fulfill({ status: 201, json: created });
    }
    if (req.method() === 'POST' && path.endsWith('/cancel')) {
      created = { ...(created ?? {}), status: 'cancelled' };
      return route.fulfill({ json: created });
    }
    if (/\/live\/events\/[^/]+$/.test(path)) {
      return route.fulfill({ json: { event: created, latest_session: null, latest_artifact: null } });
    }
    return route.fulfill({ json: { items: created ? [created] : [], total: created ? 1 : 0 } });
  });

  await page.goto('/');

  // TopNav renders once /me resolves; open the Live Events tab.
  const liveTab = page.getByText('Live Events', { exact: true }).first();
  await expect(liveTab).toBeVisible({ timeout: 20000 });
  await liveTab.click();

  // Empty calendar → schedule the first event.
  await expect(page.getByText('Schedule your first live capture')).toBeVisible();
  await page.getByTestId('new-event-btn').first().click();
  await expect(page.getByTestId('live-event-modal')).toBeVisible();

  await page.getByTestId('ev-title').fill('AstraZeneca Q2 2026 Earnings Call');
  await page.getByTestId('ev-feed-BC_HRP').click();
  await page.getByTestId('ev-datetime').fill('2026-07-29T17:00');
  await page.getByTestId('ev-save').click();

  // Navigates to the detail page for the created event.
  await expect(page.getByRole('heading', { name: 'AstraZeneca Q2 2026 Earnings Call' })).toBeVisible();
  await expect(page.getByText('Scheduled', { exact: true })).toBeVisible();

  // Back to the calendar — the event now shows in the list.
  await page.getByTestId('back-to-calendar').click();
  await expect(page.getByTestId('event-row')).toContainText('AstraZeneca Q2 2026 Earnings Call');
});
