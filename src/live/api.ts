// Typed client for CI Scientists Live — the event-capture extension (DOCS 05).
// Reuses the same backend base-URL + auth-header plumbing as the news client so
// both surfaces talk to the same pharma_ci backend.
import { authHeaders, fetchWithRetry, getApiBase, getAuthToken, notifyAuthExpired } from '../pipeline/api';

export class LiveApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.name = 'LiveApiError';
    this.status = status;
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetchWithRetry(`${getApiBase()}${path}`, {
      ...init,
      headers: authHeaders(init?.headers),
    });
  } catch {
    throw new LiveApiError('Cannot reach the backend. Is the pharma_ci stack running?', 0);
  }
  if (!res.ok) {
    if (res.status === 401) notifyAuthExpired();
    let detail = `${res.status} ${res.statusText}`;
    try {
      const body = await res.json();
      if (typeof body?.detail === 'string') detail = body.detail;
    } catch { /* non-JSON error body */ }
    throw new LiveApiError(detail, res.status);
  }
  if (res.status === 204) return undefined as T;
  return res.json() as Promise<T>;
}

function qs(params: Record<string, string | number | undefined | null>): string {
  const parts = Object.entries(params)
    .filter(([, v]) => v !== undefined && v !== null && v !== '')
    .map(([k, v]) => `${encodeURIComponent(k)}=${encodeURIComponent(String(v))}`);
  return parts.length ? `?${parts.join('&')}` : '';
}

// ── Types (mirror app/schemas/live_event.py + the /live/config payload) ──────

export type EventType =
  | 'earnings_call' | 'investor_conference' | 'medical_congress'
  | 'kol_webinar' | 'rd_day' | 'other';

export type EventStatus =
  | 'scheduled' | 'live' | 'processing' | 'ready' | 'shipped' | 'cancelled' | 'archived';

export interface LiveEventConfig {
  keep_video?: boolean;
  slide_capture?: boolean;
  consent_ack?: boolean;
  asr_engine?: string;
  vocabulary?: string;   // per-event "terms to watch for" — injected into Gemini's prompt
  [k: string]: unknown;
}

export interface LiveEvent {
  id: string;
  title: string;
  company: string | null;
  ticker: string | null;
  event_type: EventType;
  feed_keys: string[];
  starts_at: string;          // UTC ISO
  starts_at_local: string;    // ISO rendered in the saved timezone
  timezone: string;
  duration_min: number;
  webcast_url: string | null;
  notes: string | null;
  status: EventStatus;
  embargo_at: string | null;
  config: LiveEventConfig;
  article_id: string | null;
  active_session_id: string | null;
  catalyst_id: string | null;
  created_by: string | null;
  created_at: string;
  updated_at: string;
}

export interface LiveEventList {
  items: LiveEvent[];
  total: number;
}

export interface FeedKeyOption { key: string; label: string; }

export interface LiveConfig {
  event_types: EventType[];
  feed_keys: FeedKeyOption[];
  timezones: string[];
  asr: {
    engines: Record<string, string[]>;
    default_engine: string;
    models: Record<string, string[]>;
    labels: Record<string, string>;
    cost_rates: Record<string, number>;
  };
  defaults: { duration_min: number; timezone: string; keep_video: boolean; slide_capture: boolean };
  disk: { max_gb: number };
}

export interface LiveEventCreate {
  title: string;
  company?: string | null;
  ticker?: string | null;
  event_type: EventType;
  feed_keys: string[];
  starts_at_local: string;
  timezone: string;
  duration_min?: number;
  webcast_url?: string | null;
  notes?: string | null;
  embargo_at?: string | null;
  config?: LiveEventConfig;
}

export type LiveEventPatch = Partial<LiveEventCreate>;

export interface LiveEventDetail {
  event: LiveEvent;
  latest_session: {
    id: string; status: string; started_at: string | null;
    ended_at: string | null; stats: Record<string, unknown>;
  } | null;
  latest_artifact: {
    version: number; status: string; qa_count: number;
    metric_count: number; updated_at: string | null;
  } | null;
}

const jsonInit = (method: string, body?: unknown): RequestInit => ({
  method,
  headers: { 'Content-Type': 'application/json' },
  body: body === undefined ? undefined : JSON.stringify(body),
});

// ── Session lifecycle types (05 §2) ─────────────────────────────────────────
export interface GoLiveResult {
  session_id: string; event_id: string; resume: boolean; next_seq: number;
  poll_after: number | null;
  asr: { engine: string; model: string; warm: boolean; mode?: string };
}
export interface TranscriptSegment {
  idx: number; t0_ms: number; t1_ms: number; text: string;
  is_final: boolean; source: string; speaker: string | null;
}
export interface SlideLite { id: string; idx: number; ts_ms: number; starred: boolean; thumb_url: string; }
/** `interim_state` is the in-call transcription loop's self-report. The pane only
 *  emits COMPLETE windows, so without this an analyst cannot tell "the first window
 *  hasn't elapsed yet" from "the loop died" — both look like an empty transcript. */
export type InterimState =
  | 'starting' | 'waiting_for_audio' | 'transcribing' | 'ok' | 'done' | 'error';
export interface SessionHealth {
  session_status: string; last_seq: number; transcribed_seq: number;
  lag_ms: number; asr_model: string; disk_ok: boolean;
  interim_state?: InterimState;
  captured_s?: number | null;
  windows_done?: number | null;
  windows_pending?: number | null;
  next_window_in_s?: number | null;
  window_s?: number | null;
  interim_error?: string | null;
}
export interface PollResult {
  cursor: string; segments: TranscriptSegment[];
  slides_new?: SlideLite[]; health?: SessionHealth;
}

// Bearer-only headers (for binary / multipart bodies where the browser must set
// its own Content-Type; the JSON `authHeaders` would clobber the multipart boundary).
function bearer(extra: Record<string, string> = {}): Record<string, string> {
  const t = getAuthToken();
  return t ? { Authorization: `Bearer ${t}`, ...extra } : { ...extra };
}

/** Upload one audio chunk (raw webm/opus bytes) with the seq + capture-clock headers. */
export async function uploadChunk(
  sid: string, seq: number, clientTsMs: number, blob: Blob,
): Promise<{ accepted: boolean; next_seq?: number; dup?: boolean }> {
  const res = await fetch(`${getApiBase()}/live/sessions/${sid}/chunks`, {
    method: 'POST',
    headers: bearer({ 'Content-Type': 'application/octet-stream', 'X-Seq': String(seq), 'X-Client-Ts': String(clientTsMs) }),
    body: blob,
  });
  if (!res.ok) {
    if (res.status === 401) notifyAuthExpired();
    throw new LiveApiError(`chunk ${seq} rejected (${res.status})`, res.status);
  }
  return res.json();
}

/** Upload a captured slide (multipart jpeg + fields). Returns whether it was stored. */
export async function uploadSlide(
  sid: string, jpeg: Blob, fields: { ts_ms: number; phash: string; trigger: 'auto' | 'manual'; width?: number; height?: number },
): Promise<{ stored: boolean; reason?: string; slide?: { id: string; idx: number; ts_ms: number; url: string } }> {
  const fd = new FormData();
  fd.append('image', jpeg, 'slide.jpg');
  fd.append('ts_ms', String(fields.ts_ms));
  fd.append('phash', fields.phash);
  fd.append('trigger', fields.trigger);
  if (fields.width != null) fd.append('width', String(fields.width));
  if (fields.height != null) fd.append('height', String(fields.height));
  const res = await fetch(`${getApiBase()}/live/sessions/${sid}/slides`, {
    method: 'POST', headers: bearer(), body: fd,
  });
  if (!res.ok) {
    if (res.status === 401) notifyAuthExpired();
    throw new LiveApiError(`slide rejected (${res.status})`, res.status);
  }
  return res.json();
}

// ── Review / artifact types (05 §4; shapes mirror LIVE_ARTIFACT_SCHEMA, 17 §6) ──
export interface QAPair {
  idx: number; asker: string; asker_firm: string | null; question: string;
  answerer: string; answer: string; verbatim_quote: string | null;
  topics: string[]; assets: string[]; t0_ms: number;
}
export interface Metric {
  label: string; value: string; period: string | null; comparison: string | null;
  kind: string; quote: string; t_ms: number;
}
export interface Highlight {
  feed_key: string; text: string; why: string; asset: string | null;
  t_ms: number; weight: number;
}
export interface Section {
  id: string; title: string; kind: string; t0_ms: number; t1_ms: number;
  body_md: string; slide_ids: string[];
}
export interface Speaker { name: string; role: string; org: string | null; }

export interface ArtifactBody {
  version: number; status: 'draft' | 'final';
  exec_summary: string | null;
  sections: Section[]; qa_pairs: QAPair[]; metrics: Metric[];
  highlights: Highlight[]; speakers: Speaker[];
  full_md: string | null; llm_meta: Record<string, unknown>;
  created_at: string | null; updated_at: string | null;
}
export interface FinalSegment {
  idx: number; t0_ms: number; t1_ms: number; text: string;
  speaker: string | null; section: string | null;
}
export interface ReviewSlide {
  id: string; idx: number; ts_ms: number; phash: string;
  starred: boolean; hidden: boolean; caption: string | null;
  width: number | null; height: number | null; url: string; thumb_url: string;
}
export interface ArtifactVersionMeta { version: number; status: string; updated_at: string | null; }
export interface ArtifactFull {
  event: LiveEvent;
  artifact: ArtifactBody;
  versions: ArtifactVersionMeta[];
  transcript: FinalSegment[];
  slides: ReviewSlide[];
}

export interface ProcessingStep {
  name: string; status: 'done' | 'running' | 'pending' | 'error';
  model?: string | null; ms?: number | null; tokens?: number | null;
}
export interface ProcessingState {
  state: EventStatus; overall: 'done' | 'running' | 'pending';
  artifact_version: number | null; artifact_status: string | null;
  steps: ProcessingStep[];
}

export interface SlideOp { id: string; starred?: boolean; hidden?: boolean; caption?: string | null; }
export interface ArtifactPatchBody {
  exec_summary?: string | null;
  sections?: Section[]; qa_pairs?: QAPair[]; metrics?: Metric[];
  highlights?: Highlight[]; speakers?: Speaker[];
  full_md?: string | null; slide_ops?: SlideOp[];
}
export interface ShipBody {
  feed_keys: string[]; headline: string; event_type?: string | null;
  materiality_override?: number | null; artifact_version?: number | null;
}
export interface ShipResult { article_id: string; feed_keys: string[]; url: string; }

// Structuring stages the review Regenerate buttons can target (05 §4 / process?step=).
export type RegenStep =
  | 'structure' | 'sections' | 'speakers' | 'qa' | 'metrics' | 'highlights'
  | 'exec_summary' | 'assemble';

export const liveApi = {
  config: () => request<LiveConfig>('/live/config'),
  listEvents: (params: Record<string, string | number | undefined> = {}) =>
    request<LiveEventList>(`/live/events${qs(params)}`),
  createEvent: (body: LiveEventCreate) => request<LiveEvent>('/live/events', jsonInit('POST', body)),
  getEvent: (id: string) => request<LiveEventDetail>(`/live/events/${id}`),
  patchEvent: (id: string, body: LiveEventPatch) =>
    request<LiveEvent>(`/live/events/${id}`, jsonInit('PATCH', body)),
  cancelEvent: (id: string) => request<LiveEvent>(`/live/events/${id}/cancel`, jsonInit('POST')),
  deleteEvent: (id: string) => request<{ ok: boolean }>(`/live/events/${id}`, jsonInit('DELETE')),
  // ── session lifecycle ──
  goLive: (eventId: string) => request<GoLiveResult>(`/live/events/${eventId}/sessions`, jsonInit('POST')),
  addMarker: (sid: string, body: { kind: 'qa_start' | 'star' | 'note'; ts_ms: number; body?: string }) =>
    request<{ id: string; kind: string; ts_ms: number; moved?: boolean }>(`/live/sessions/${sid}/markers`, jsonInit('POST', body)),
  pollSegments: (sid: string, opts: { after?: string; include?: string; slide_after?: number } = {}) =>
    request<PollResult>(`/live/sessions/${sid}/segments${qs({ after: opts.after, include: opts.include ?? 'slides,health', slide_after: opts.slide_after })}`),
  endSession: (sid: string, clientStats?: Record<string, unknown>) =>
    request<{ processing: boolean }>(`/live/sessions/${sid}/end`, jsonInit('POST', { client_stats: clientStats ?? {} })),
  uploadChunk,
  uploadSlide,
  // ── processing + review + ship (05 §4, 09) ──
  getProcessing: (id: string) => request<ProcessingState>(`/live/events/${id}/processing`),
  reprocess: (id: string, step?: RegenStep) =>
    request<{ processing: boolean; step: string | null }>(
      `/live/events/${id}/process${qs({ step })}`, jsonInit('POST')),
  getArtifact: (id: string, version: number | 'latest' = 'latest') =>
    request<ArtifactFull>(`/live/events/${id}/artifact${qs({ version })}`),
  patchArtifact: (id: string, body: ArtifactPatchBody, newVersion = false) =>
    request<{ version: number; status: string; updated: boolean }>(
      `/live/events/${id}/artifact${qs({ new_version: newVersion ? 'true' : undefined })}`,
      jsonInit('PATCH', body)),
  finalizeArtifact: (id: string) =>
    request<{ version: number; status: string }>(`/live/events/${id}/artifact/finalize`, jsonInit('POST')),
  ship: (id: string, body: ShipBody) =>
    request<ShipResult>(`/live/events/${id}/ship`, jsonInit('POST', body)),
  reship: (id: string, body: ShipBody) =>
    request<ShipResult>(`/live/events/${id}/reship`, jsonInit('POST', body)),
  unship: (id: string) =>
    request<{ unshipped: boolean; article_id: string }>(`/live/events/${id}/unship`, jsonInit('POST')),
};

// ── UI helpers ──────────────────────────────────────────────────────────────
export const EVENT_TYPE_LABEL: Record<EventType, string> = {
  earnings_call: 'Earnings call',
  investor_conference: 'Investor conference',
  medical_congress: 'Medical congress',
  kol_webinar: 'KOL webinar',
  rd_day: 'R&D day',
  other: 'Other',
};

export const STATUS_STYLE: Record<EventStatus, { label: string; cls: string }> = {
  scheduled: { label: 'Scheduled', cls: 'bg-slate-100 text-slate-600' },
  live: { label: 'Live', cls: 'bg-red-100 text-red-700' },
  processing: { label: 'Processing', cls: 'bg-amber-100 text-amber-700' },
  ready: { label: 'Ready to ship', cls: 'bg-indigo-100 text-indigo-700' },
  shipped: { label: 'Shipped', cls: 'bg-emerald-100 text-emerald-700' },
  cancelled: { label: 'Cancelled', cls: 'bg-slate-100 text-slate-400 line-through' },
  archived: { label: 'Archived', cls: 'bg-slate-100 text-slate-400' },
};
