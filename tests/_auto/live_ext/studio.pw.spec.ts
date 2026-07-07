// CI Scientists Live — Phase 1c Studio E2E (real browser, fabricated capture).
// Overrides getDisplayMedia with a synthetic canvas+oscillator MediaStream so the
// REAL recorder / slide-detector / uploader / poll run headlessly against a mocked
// backend — no human screen-share, no prod. Drives: Go Live → Studio → share/start
// → live transcript populates → a chunk uploads → a slide renders via the authed
// media proxy → Mark Q&A → End → processing.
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
  webcast_url: null, notes: null, status: 'scheduled', embargo_at: null,
  config: { slide_capture: true, keep_video: false }, article_id: null, active_session_id: null,
  catalyst_id: 'cat-1', created_by: 'u1', created_at: '2026-07-07T00:00:00Z', updated_at: '2026-07-07T00:00:00Z',
};
const SLIDE = { id: 'sl-1', idx: 0, ts_ms: 1000, starred: false, thumb_url: '/live/media/live/ev-1/sess-1/slides/00000.jpg' };
const POLL = {
  cursor: 'live:0',
  segments: [{ idx: 0, t0_ms: 0, t1_ms: 2000, text: 'revenue grew fourteen percent', is_final: true, source: 'live', speaker: null }],
  slides_new: [SLIDE],
  health: { session_status: 'recording', last_seq: 1, transcribed_seq: 1, lag_ms: 2000, asr_model: 'small.en', disk_ok: true },
};
// 1×1 transparent PNG
const PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==', 'base64');

test('studio capture end to end (fabricated stream)', async ({ page }) => {
  let chunks = 0, markers = 0, ended = false;

  await page.addInitScript(() => {
    localStorage.setItem('pharma_ci_token', 'e2e-token');
    // Fabricate a display stream: a changing canvas (video) + an oscillator (audio).
    (navigator.mediaDevices as unknown as { getDisplayMedia: () => Promise<MediaStream> }).getDisplayMedia = async () => {
      const canvas = document.createElement('canvas'); canvas.width = 320; canvas.height = 180;
      const ctx = canvas.getContext('2d')!;
      let f = 0;
      const draw = () => { ctx.fillStyle = f % 2 ? '#123456' : '#abcdef'; ctx.fillRect(0, 0, 320, 180); ctx.fillStyle = '#fff'; ctx.fillRect((f * 47) % 260, 20, 60, 60); f++; };
      draw(); setInterval(draw, 400);
      const v = (canvas as HTMLCanvasElement & { captureStream(fps: number): MediaStream }).captureStream(5);
      const ac = new AudioContext(); await ac.resume().catch(() => {});
      const osc = ac.createOscillator(); const dst = ac.createMediaStreamDestination();
      osc.connect(dst); osc.start();
      return new MediaStream([...v.getVideoTracks(), ...dst.stream.getAudioTracks()]);
    };
  });

  await page.route('**/me', (r) => r.fulfill({ json: ME }));
  await page.route('**/live/**', async (route: Route) => {
    const req = route.request(); const p = new URL(req.url()).pathname; const m = req.method();
    const j = (obj: unknown, status = 200) => route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(obj) });
    if (p.endsWith('/live/config')) return j(CONFIG);
    if (p.includes('/live/media/')) return route.fulfill({ status: 200, contentType: 'image/png', body: PNG });
    if (p.endsWith('/sessions') && m === 'POST') return j({ session_id: 'sess-1', event_id: 'ev-1', resume: false, next_seq: 0, poll_after: null, asr: { engine: 'faster_whisper', model: 'small.en', warm: false } }, 201);
    if (p.endsWith('/chunks') && m === 'POST') { chunks++; return j({ accepted: true, next_seq: chunks }); }
    if (p.endsWith('/slides') && m === 'POST') return j({ stored: true, slide: { id: 'sl-1', idx: 0, ts_ms: 1000, url: SLIDE.thumb_url } }, 201);
    if (p.endsWith('/markers') && m === 'POST') { markers++; return j({ id: 'm1', kind: 'qa_start', ts_ms: 0 }, 201); }
    if (p.endsWith('/segments')) return j(POLL);
    if (p.endsWith('/end') && m === 'POST') { ended = true; return j({ processing: true }, 202); }
    if (p.endsWith('/live/events/ev-1')) return j({ event: EV, latest_session: null, latest_artifact: null });
    if (p.endsWith('/live/events')) return j({ items: [EV], total: 1 });
    return j({});
  });

  await page.goto('/');
  await page.getByText('Live Events', { exact: true }).first().click();
  await page.getByTestId('event-row').first().click();
  await expect(page.getByRole('heading', { name: EV.title })).toBeVisible();
  await page.getByTestId('go-live-btn').click();

  // Studio idle → share & start (the click is the getDisplayMedia gesture)
  await page.getByTestId('studio-start').click();

  // live transcript populates from the poll
  await expect(page.getByTestId('transcript-pane')).toContainText('revenue grew fourteen percent', { timeout: 15000 });
  // a slide renders through the authed media proxy (AuthImg blob fetch)
  await expect(page.getByTestId('slide-current').locator('img')).toBeVisible({ timeout: 15000 });
  // the real MediaRecorder produced + uploaded at least one audio chunk
  await expect.poll(() => chunks, { timeout: 20000 }).toBeGreaterThan(0);

  // Mark Q&A posts a marker
  await page.getByTestId('mark-qa').click();
  await expect.poll(() => markers).toBeGreaterThan(0);

  // End → session end posted → processing screen
  await page.getByTestId('end-session').click();
  await expect(page.getByText('Capture ended — processing')).toBeVisible({ timeout: 10000 });
  expect(ended).toBe(true);
});
