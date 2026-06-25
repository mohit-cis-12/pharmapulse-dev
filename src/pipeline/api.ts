// Typed client for the Pharma CI FastAPI backend.
//
// The backend runs locally via docker-compose (see pharma_ci/). The base URL
// defaults to http://localhost:8000 and can be overridden at runtime — the
// override is persisted in localStorage so no rebuild is needed.

const API_URL_STORAGE_KEY = 'pharma_ci_api_url';
const TOKEN_STORAGE_KEY = 'pharma_ci_token';

function isElectron(): boolean {
  return typeof window !== 'undefined' && !!(window as any).require;
}

// Where the backend lives when no explicit override is stored:
//   • Electron desktop (owner)        → http://localhost:8000
//   • Vite dev server (port 3000/5173)→ http://localhost:8000 (separate API)
//   • Served by the backend itself    → same origin (Tailscale/prod, one URL)
function defaultApiBase(): string {
  if (typeof window === 'undefined' || isElectron()) return 'http://localhost:8000';
  const { origin, port } = window.location;
  if (port === '3000' || port === '5173') return 'http://localhost:8000';
  if (origin && origin.startsWith('http')) return origin;
  return 'http://localhost:8000';
}

export function getApiBase(): string {
  try {
    return localStorage.getItem(API_URL_STORAGE_KEY)?.trim() || defaultApiBase();
  } catch {
    return defaultApiBase();
  }
}

export function setApiBase(url: string): void {
  try {
    if (url.trim()) localStorage.setItem(API_URL_STORAGE_KEY, url.trim());
    else localStorage.removeItem(API_URL_STORAGE_KEY);
  } catch {
    /* localStorage unavailable — fall back to default */
  }
}

// ── Auth token ──────────────────────────────────────────────────────────────
// The JWT issued by /auth/login. Persisted so a refresh keeps the user logged
// in; attached as `Authorization: Bearer` to every request.

export function getAuthToken(): string | null {
  try {
    return localStorage.getItem(TOKEN_STORAGE_KEY);
  } catch {
    return null;
  }
}

export function setAuthToken(token: string | null): void {
  try {
    if (token) localStorage.setItem(TOKEN_STORAGE_KEY, token);
    else localStorage.removeItem(TOKEN_STORAGE_KEY);
  } catch {
    /* localStorage unavailable */
  }
}

/** Build request headers (JSON + bearer token), merging any caller-supplied. */
export function authHeaders(extra?: HeadersInit): Record<string, string> {
  const headers: Record<string, string> = { 'Content-Type': 'application/json' };
  const token = getAuthToken();
  if (token) headers.Authorization = `Bearer ${token}`;
  if (extra) Object.assign(headers, extra as Record<string, string>);
  return headers;
}

/** Called on a 401 so the AuthProvider can drop the session and show login. */
export function notifyAuthExpired(): void {
  setAuthToken(null);
  try {
    window.dispatchEvent(new CustomEvent('pharma-auth-expired'));
  } catch {
    /* non-browser */
  }
}

export class PipelineApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.name = 'PipelineApiError';
    this.status = status;
  }
}

const _RETRYABLE_STATUS = new Set([502, 503, 504]);

function _backoff(attempt: number): Promise<void> {
  // 250ms, 600ms (+ jitter) — short enough to be invisible on a transient blip.
  const base = attempt === 0 ? 250 : 600;
  return new Promise((r) => setTimeout(r, base + Math.random() * 100));
}

/**
 * `fetch` with transient-failure resilience. A single dropped keep-alive socket
 * (the API can close idle connections) otherwise turns a populated screen into a
 * hard "cannot reach the server" error. We retry:
 *   • any request that *throws* a network/connection error (no response was
 *     received, so even a POST is safe to resend); and
 *   • idempotent GET/HEAD that come back 502/503/504 (a real upstream blip).
 * A received 4xx/5xx for a non-idempotent request is returned as-is — never
 * resent — to avoid double-submitting.
 */
export async function fetchWithRetry(
  input: string,
  init?: RequestInit,
  opts?: { retries?: number },
): Promise<Response> {
  const retries = opts?.retries ?? 2;
  const method = (init?.method ?? 'GET').toUpperCase();
  const idempotent = method === 'GET' || method === 'HEAD';
  let lastErr: unknown;
  for (let attempt = 0; attempt <= retries; attempt++) {
    try {
      const res = await fetch(input, init);
      if (idempotent && _RETRYABLE_STATUS.has(res.status) && attempt < retries) {
        await _backoff(attempt);
        continue;
      }
      return res;
    } catch (err) {
      lastErr = err;
      if (attempt < retries) {
        await _backoff(attempt);
        continue;
      }
      throw err;
    }
  }
  throw lastErr;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetchWithRetry(`${getApiBase()}${path}`, {
      ...init,
      headers: authHeaders(init?.headers),
    });
  } catch {
    throw new PipelineApiError(
      'Cannot reach the backend. Is the pharma_ci stack running?',
      0,
    );
  }
  if (!res.ok) {
    if (res.status === 401) notifyAuthExpired();
    let detail = `${res.status} ${res.statusText}`;
    try {
      const body = await res.json();
      if (body?.detail) detail = typeof body.detail === 'string' ? body.detail : detail;
    } catch {
      /* non-JSON error body */
    }
    throw new PipelineApiError(detail, res.status);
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

// ── Domain types (mirror the backend Pydantic schemas) ──────────────────────

export type SourceStatus = 'active' | 'paused' | 'failed' | 'degraded';
export type SourceTypeT =
  | 'regulator' | 'company' | 'news' | 'clinical' | 'patent' | 'investor';
export type ScrapingMethod = 'api' | 'rss' | 'scrapy' | 'playwright';
export type ArticleStatus =
  | 'new' | 'processing' | 'processed' | 'duplicate' | 'filtered_out' | 'failed';
export type FilterStage = 'a_keyword' | 'b_ner' | 'c_llm' | 'passed_all';
export type AlertStatus =
  | 'pending_review' | 'approved' | 'rejected' | 'sent' | 'failed';
export type AlertType = 'real_time' | 'newsletter' | 'digest';
export type Priority = 'high' | 'medium' | 'low' | 'ignore';
export type ReviewActionType = 'approve' | 'edit' | 'reject' | 'escalate';

export interface HealthResponse {
  status: string;
  db: string;
  redis: string;
  s3: string;
}

export interface Source {
  id: string;
  name: string;
  url: string;
  source_type: SourceTypeT;
  country: string | null;
  company_mapping: string | null;
  crawl_frequency_minutes: number;
  scraping_method: ScrapingMethod;
  parser_class: string | null;
  use_generic_parser: boolean;
  status: SourceStatus;
  trust_score: number;
  // Indication feeds this source supplies (authoritative source_feeds plane);
  // a source can monitor for several indications at once.
  feed_keys?: string[] | null;
  crawl_batch_group: string | null;
  parser_quality_score: number | null;
  last_checked_at: string | null;
  last_success_at: string | null;
  failure_count: number;
  consecutive_failures: number;
  notes: string | null;
  created_at: string;
  updated_at: string | null;
}

export interface CrawlRun {
  id: string;
  source_id: string;
  started_at: string | null;
  finished_at: string | null;
  status: string | null;
  urls_found: number;
  urls_new: number;
  urls_duplicate: number;
  bytes_downloaded: number;
  proxy_used: boolean;
  error: string | null;
  worker_id: string | null;
  created_at: string;
}

export interface SourceDetail extends Source {
  latest_crawl_run: CrawlRun | null;
}

export interface Paginated<T> {
  total: number;
  limit: number;
  offset: number;
  items: T[];
}

export interface SourceStatsSummary {
  count_by_status: Record<string, number>;
  count_by_type: Record<string, number>;
  count_by_batch_group: Record<string, number>;
  total_active_sources: number;
  sources_failed_last_24h: number;
}

export interface SourceCreate {
  name: string;
  url: string;
  source_type: SourceTypeT;
  scraping_method: ScrapingMethod;
  trust_score: number;
  // Assign this source to one or more indication feeds; the API syncs source_feeds.
  feed_keys?: string[] | null;
  country?: string;
  company_mapping?: string;
  crawl_frequency_minutes?: number;
  crawl_batch_group?: string;
  parser_class?: string;
  use_generic_parser?: boolean;
  notes?: string;
  status?: SourceStatus;
}

export interface SourceUpdate extends Partial<SourceCreate> {}

export interface ScrapeQueuedResponse {
  queued: boolean;
  task_id: string;
  source_id: string;
}

export interface Article {
  id: string;
  source_id: string | null;
  url: string;
  canonical_url: string | null;
  title: string;
  author: string | null;
  published_at: string | null;
  scraped_at: string | null;
  language: string;
  word_count: number | null;
  status: ArticleStatus;
  filter_stage_reached: FilterStage | null;
  similarity_score: number | null;
  created_at: string;
}

export interface ArticleAIAnalysis {
  id: string;
  article_id: string;
  headline: string | null;
  summary: string | null;
  event_type: string | null;
  products: string[] | null;
  therapy_areas: string[] | null;
  geography: string[] | null;
  competitive_implications: string | null;
  priority: Priority | null;
  priority_score: number | null;
  priority_reasoning: string | null;
  business_impact: string | null;
  recommended_action: string | null;
  confidence_score: number | null;
  model_version: string | null;
  created_at: string;
}

export interface ArticleEntity {
  id: string;
  entity_type: string | null;
  entity_value: string | null;
  normalized_value: string | null;
  confidence: number | null;
}

export interface ArticleDetail extends Article {
  cleaned_text: string | null;
  ai_analysis: ArticleAIAnalysis | null;
  entities: ArticleEntity[];
}

export interface Alert {
  id: string;
  article_id: string;
  alert_type: AlertType | null;
  subject: string | null;
  body_text: string | null;
  body_html: string | null;
  status: AlertStatus;
  confidence_threshold_passed: boolean;
  approved_by: string | null;
  approved_at: string | null;
  sent_at: string | null;
  created_at: string;
}

export interface ReviewQueueItem {
  alert: Alert;
  article_title: string | null;
  article_url: string | null;
  article_published_at: string | null;
  priority: Priority | null;
  priority_score: number | null;
  summary: string | null;
  competitive_implications: string | null;
  recommended_action: string | null;
}

export interface ReviewActionResult {
  alert_id: string;
  action: ReviewActionType;
  new_alert_status: AlertStatus;
  review_action_id: string;
}

export interface SearchResultItem {
  article_id: string;
  title: string;
  headline: string | null;
  summary: string | null;
  url: string;
  feed_key: string | null;
  event_type: string | null;
  priority: Priority | null;
  published_at: string | null;
  scraped_at: string | null;
  similarity: number | null;
}

export interface SearchResults {
  query: string;
  mode: string;
  total: number;
  items: SearchResultItem[];
}

export interface ChatSource {
  n: number;
  title: string;
  url: string;
  article_id: string;
  feed_key: string | null;
  similarity: number | null;
}

export interface ChatResponse {
  conversation_id: string;
  question: string;
  answer: string;
  sources: ChatSource[];
  model: string | null;
}

export interface TrendPoint {
  date: string;
  count: number;
}

export interface EntityCount {
  name: string;
  count: number;
}

export interface AnalyticsOverview {
  range_days: number;
  total_articles: number;
  enriched_articles: number;
  duplicate_articles: number;
  relevance_rate: number;
  on_topic_rate: number;
  daily_ingest: TrendPoint[];
  by_feed: Record<string, number>;
  by_priority: Record<string, number>;
  by_event_type: Record<string, number>;
  top_companies: EntityCount[];
  top_molecules: EntityCount[];
}

export interface DashboardStats {
  funnel: {
    raw_documents_ingested: number;
    articles_total: number;
    on_topic: number;
    enriched: number;
    alerts_generated: number;
  };
  last_24h: { raw_documents: number; articles: number; alerts: number };
  sources: {
    total: number;
    active: number;
    paused: number;
    degraded: number;
    failed: number;
    failed_last_24h: number;
  };
  articles_by_status: Record<string, number>;
  alerts_by_status: Record<string, number>;
  review_queue_depth: number;
}

export interface ArticleAudit {
  article: {
    id: string;
    title: string | null;
    url: string | null;
    publisher: string | null;
    source_name: string | null;
    source_type: string | null;
    status: string | null;
    filter_stage_reached: string | null;
    word_count: number | null;
    published_at: string | null;
    scraped_at: string | null;
    created_at: string | null;
  };
  filter_log: {
    stage: string | null;
    result: string | null;
    reason: string | null;
    matched_keywords: string[];
    model_used: string | null;
    processing_time_ms: number | null;
    created_at: string | null;
  }[];
  analysis: {
    priority: string | null;
    priority_score: number | null;
    priority_llm_signal: string | null;
    event_type: string | null;
    confidence_score: number | null;
    model_version: string | null;
    prompt_version: string | null;
    processing_time_ms: number | null;
    key_facts: unknown;
    created_at: string | null;
  } | null;
  alert_outputs: {
    template_id: string;
    template_label: string | null;
    matched_company: string | null;
    model_version: string | null;
    tokens_used: number | null;
    created_at: string | null;
  }[];
}

export interface NotificationItem {
  kind: string;
  title: string;
  subtitle: string | null;
  score: number | null;
  url: string | null;
  at: string | null;
}
export interface NotificationsResponse {
  badge: number;
  pending_review: number;
  signal_count: number;
  items: NotificationItem[];
}

export interface CommandEntity {
  entity_type: string;
  name: string;
  article_count: number;
}
export interface CommandArticle {
  article_id: string;
  title: string | null;
  url: string | null;
  event_type: string | null;
  priority: string | null;
}
export interface CommandResults {
  query: string;
  entities: CommandEntity[];
  articles: CommandArticle[];
}

export interface CostModel {
  model: string;
  calls: number;
  tokens: number;
  est_cost_usd: number;
}
export interface CostDay {
  day: string;
  tokens: number;
  est_cost_usd: number;
}
export interface CostsResponse {
  range_days: number;
  totals: { calls: number; tokens: number; est_cost_usd: number };
  by_model: CostModel[];
  by_day: CostDay[];
}

// ── Endpoint functions ──────────────────────────────────────────────────────

export interface DedupItem {
  id: string;
  title: string | null;
  url: string | null;
  dedup_level: string | null;
  similarity: number | null;
}
export interface DedupCluster { primary: DedupItem; duplicates: DedupItem[]; count: number; }
export interface DedupClusters { clusters: DedupCluster[]; cluster_count: number; }

/** A registered indication/feed (the therapy-area registry) — only the fields the
    source feed-picker needs. */
export interface TherapyAreaLite {
  key: string;
  label: string;
  enabled: boolean;
  status?: string | null;   // 'active' | 'deprecated'
  position?: number;
}

export const api = {
  health: () => request<HealthResponse>('/health'),

  listTherapyAreas: () => request<TherapyAreaLite[]>('/therapy-areas'),

  dashboardStats: () => request<DashboardStats>('/dashboard/stats'),

  listSources: (p: {
    status?: SourceStatus;
    source_type?: SourceTypeT;
    crawl_batch_group?: string;
    scraping_method?: ScrapingMethod;
    limit?: number;
    offset?: number;
  } = {}) => request<Paginated<Source>>(`/sources${qs(p)}`),

  getSource: (id: string) => request<SourceDetail>(`/sources/${id}`),

  createSource: (body: SourceCreate) =>
    request<Source>('/sources', { method: 'POST', body: JSON.stringify(body) }),

  updateSource: (id: string, body: SourceUpdate) =>
    request<Source>(`/sources/${id}`, { method: 'PATCH', body: JSON.stringify(body) }),

  updateSourceStatus: (id: string, status: SourceStatus) =>
    request<Source>(`/sources/${id}/status`, {
      method: 'PATCH',
      body: JSON.stringify({ status }),
    }),

  forceScrape: (id: string) =>
    request<ScrapeQueuedResponse>(`/sources/${id}/scrape`, { method: 'POST' }),

  sourceCrawlRuns: (id: string) =>
    request<CrawlRun[]>(`/sources/${id}/crawl-runs`),

  sourceStats: () => request<SourceStatsSummary>('/sources/stats/summary'),

  listArticles: (p: {
    status?: ArticleStatus;
    filter_stage?: FilterStage;
    source_id?: string;
    search?: string;
    limit?: number;
    offset?: number;
  } = {}) => request<Paginated<Article>>(`/articles${qs(p)}`),

  getArticle: (id: string) => request<ArticleDetail>(`/articles/${id}`),

  getArticleAudit: (id: string) => request<ArticleAudit>(`/articles/${id}/audit`),

  dedupClusters: (limit = 25) => request<DedupClusters>(`/dedup/clusters?limit=${limit}`),

  getNotifications: () => request<NotificationsResponse>('/notifications'),

  commandSearch: (q: string) =>
    request<CommandResults>(`/search/command?q=${encodeURIComponent(q)}`),

  getCosts: (days = 30) => request<CostsResponse>(`/analytics/costs?days=${days}`),

  listAlerts: (p: {
    status?: AlertStatus;
    alert_type?: AlertType;
    limit?: number;
    offset?: number;
  } = {}) => request<Paginated<Alert>>(`/alerts${qs(p)}`),

  getAlert: (id: string) => request<Alert>(`/alerts/${id}`),

  reviewQueue: (p: { limit?: number; offset?: number } = {}) =>
    request<Paginated<ReviewQueueItem>>(`/review/queue${qs(p)}`),

  submitReviewAction: (
    alertId: string,
    body: {
      action: ReviewActionType;
      notes?: string;
      edited_subject?: string;
      edited_body?: string;
    },
  ) =>
    request<ReviewActionResult>(`/review/${alertId}/action`, {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  search: (q: string, mode: 'keyword' | 'semantic' = 'keyword', limit = 30) =>
    request<SearchResults>(`/search${qs({ q, mode, limit })}`),

  analytics: (days = 30) =>
    request<AnalyticsOverview>(`/analytics/overview${qs({ days })}`),

  chat: (question: string) =>
    request<ChatResponse>('/chat', {
      method: 'POST',
      body: JSON.stringify({ question }),
    }),
};
