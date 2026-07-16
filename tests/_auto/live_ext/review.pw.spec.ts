// CI Scientists Live — Phase 3 Review/Ship E2E (real browser, mocked backend).
// The human review loop that Phase 1-2 left with no UI: EventPage (ready) →
// "Review & Ship" → ReviewPage tabs → edit exec summary → Save (PATCH) →
// Finalize → Ship dialog → Ship (POST) → success. Proves the previously
// UI-unreachable capture→ship loop is now completable in the product.
import { test, expect, type Route } from '@playwright/test';

const ME = { id: 'u1', email: 'admin@test.local', name: 'Admin', role: 'admin', is_admin: true, permissions: [] };
const CONFIG = {
  event_types: ['earnings_call', 'investor_conference', 'medical_congress', 'kol_webinar', 'rd_day', 'other'],
  feed_keys: [{ key: 'BC_HRP', label: 'Breast Cancer (HR+)' }],
  timezones: ['Asia/Kolkata'],
  asr: { engines: { primary: ['gemini', 'faster_whisper'], live: ['faster_whisper'] }, default_engine: 'gemini', models: {}, labels: {}, cost_rates: {} },
  defaults: { duration_min: 60, timezone: 'Asia/Kolkata', keep_video: false, slide_capture: true },
  disk: { max_gb: 40 },
};
const EV = {
  id: 'ev-1', title: 'AstraZeneca Q2 2026 Earnings Call', company: 'AstraZeneca', ticker: 'AZN',
  event_type: 'earnings_call', feed_keys: ['BC_HRP'], starts_at: '2026-07-29T11:30:00+00:00',
  starts_at_local: '2026-07-29T17:00:00+05:30', timezone: 'Asia/Kolkata', duration_min: 60,
  webcast_url: null, notes: null, status: 'ready', embargo_at: null,
  config: { slide_capture: true, keep_video: false }, article_id: null, active_session_id: null,
  catalyst_id: 'cat-1', created_by: 'u1', created_at: '2026-07-07T00:00:00Z', updated_at: '2026-07-07T00:00:00Z',
};
const PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==', 'base64');

const artifact = (finalized: boolean) => ({
  event: { ...EV, status: 'ready' },
  artifact: {
    version: 1, status: finalized ? 'final' : 'draft',
    exec_summary: 'AZN oncology grew 14%.',
    sections: [{ id: 's0', title: 'Prepared remarks', kind: 'prepared', t0_ms: 0, t1_ms: 5000, body_md: 'CEO strategy.', slide_ids: [] }],
    qa_pairs: [{ idx: 0, asker: 'Analyst', asker_firm: 'JPM', question: 'Enhertu momentum?', answerer: 'CEO', answer: 'Strong.', verbatim_quote: null, topics: [], assets: ['Enhertu'], t0_ms: 0 }],
    metrics: [{ label: 'Revenue', value: '+14%', period: 'Q2', comparison: null, kind: 'revenue', quote: 'grew 14%', t_ms: 5000 }],
    highlights: [{ feed_key: 'BC_HRP', text: 'Enhertu momentum', why: 'BC', asset: 'Enhertu', t_ms: 0, weight: 3 }],
    speakers: [{ name: 'CEO', role: 'exec', org: 'AZN' }],
    full_md: '# AZN Q2', llm_meta: { engine: 'faster_whisper', model: 'distil-large-v3', summary: { headline: 'AZN Q2 +14%', so_what: 'Pressure on peers.' } },
    created_at: '2026-07-29T12:30:00Z', updated_at: '2026-07-29T12:30:00Z',
  },
  versions: [{ version: 1, status: finalized ? 'final' : 'draft', updated_at: '2026-07-29T12:30:00Z' }],
  transcript: [{ idx: 0, t0_ms: 0, t1_ms: 4000, text: 'Welcome to the AstraZeneca call.', speaker: null, section: null }],
  slides: [{ id: 'sl-1', idx: 0, ts_ms: 1000, phash: '0000', starred: false, hidden: false, caption: null, width: 1280, height: 720, url: '/live/media/live/ev-1/sess-1/slides/00000.jpg', thumb_url: '/live/media/live/ev-1/sess-1/slides/00000.jpg' }],
});

test('review and ship a captured event', async ({ page }) => {
  let finalized = false, patched = false, shipped = false;

  await page.addInitScript(() => localStorage.setItem('pharma_ci_token', 'e2e-token'));
  await page.route('**/me', (r) => r.fulfill({ json: ME }));
  await page.route('**/live/**', async (route: Route) => {
    const req = route.request();
    const p = new URL(req.url()).pathname;
    const m = req.method();
    const j = (obj: unknown, status = 200) => route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(obj) });
    if (p.endsWith('/live/config')) return j(CONFIG);
    if (p.includes('/live/media/')) return route.fulfill({ status: 200, contentType: 'image/png', body: PNG });
    if (p.endsWith('/artifact/finalize') && m === 'POST') { finalized = true; return j({ version: 1, status: 'final' }); }
    if (p.endsWith('/ev-1/artifact') && m === 'PATCH') { patched = true; return j({ version: 1, status: 'draft', updated: true }); }
    if (p.endsWith('/ev-1/artifact') && m === 'GET') return j(artifact(finalized));
    if (p.endsWith('/ev-1/processing')) return j({ state: 'ready', overall: 'done', artifact_version: 1, artifact_status: finalized ? 'final' : 'draft', steps: [{ name: 'structure', status: 'done' }] });
    if (p.endsWith('/ev-1/ship') && m === 'POST') { shipped = true; return j({ article_id: 'art-1', feed_keys: ['BC_HRP'], url: '/news?article=art-1' }, 201); }
    if (p.endsWith('/live/events/ev-1')) return j({ event: EV, latest_session: null, latest_artifact: { version: 1, status: finalized ? 'final' : 'draft', qa_count: 1, metric_count: 1, updated_at: '2026-07-29T12:30:00Z' } });
    if (p.endsWith('/live/events')) return j({ items: [EV], total: 1 });
    return j({});
  });

  await page.goto('/');
  await page.getByText('Live Events', { exact: true }).first().click();
  await page.getByTestId('event-row').first().click();
  await expect(page.getByRole('heading', { name: EV.title })).toBeVisible();

  // Event is `ready` → Review & Ship entry point
  await page.getByTestId('review-ship-btn').click();

  // ReviewPage: summary tab shows the exec summary; Q&A/metrics tabs are populated
  await expect(page.getByTestId('edit-exec-summary')).toHaveValue(/AZN oncology grew 14%/);
  await page.getByTestId('tab-qa').click();
  await expect(page.getByTestId('tab-panel-qa')).toContainText('Enhertu momentum?');
  await page.getByTestId('tab-metrics').click();
  // metric label/value are editable <input>s (values aren't in textContent) — assert the input value
  await expect(page.getByTestId('tab-panel-metrics').locator('input').first()).toHaveValue('Revenue');

  // Edit the exec summary → Save (PATCH)
  await page.getByTestId('tab-summary').click();
  await page.getByTestId('edit-exec-summary').fill('EDITED: AZN oncology +14%, Enhertu leads.');
  await page.getByTestId('save-artifact').click();
  await expect.poll(() => patched, { timeout: 10000 }).toBe(true);

  // Finalize → artifact becomes final → Ship appears
  await page.getByTestId('finalize-artifact').click();
  await expect.poll(() => finalized, { timeout: 10000 }).toBe(true);
  await page.getByTestId('open-ship').click();

  // Ship dialog → ship it → success banner + POST fired
  await expect(page.getByTestId('ship-dialog')).toBeVisible();
  await page.getByTestId('ship-submit').click();
  await expect.poll(() => shipped, { timeout: 10000 }).toBe(true);
  await expect(page.getByTestId('ship-success')).toBeVisible({ timeout: 10000 });
});
