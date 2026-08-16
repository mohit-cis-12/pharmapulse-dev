// Typed client for the CI Scientists feed / news API.
//
// Reuses the backend base-URL resolution from the pipeline client so the two
// surfaces always talk to the same backend.
import { authHeaders, fetchWithRetry, getApiBase, notifyAuthExpired } from '../pipeline/api';

export { getApiBase };

export class NewsApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.name = 'NewsApiError';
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
    throw new NewsApiError(
      'Cannot reach the backend. Is the pharma_ci stack running?',
      0,
    );
  }
  if (!res.ok) {
    if (res.status === 401) notifyAuthExpired();
    let detail = `${res.status} ${res.statusText}`;
    try {
      const body = await res.json();
      if (typeof body?.detail === 'string') detail = body.detail;
    } catch {
      /* non-JSON error body */
    }
    throw new NewsApiError(detail, res.status);
  }
  if (res.status === 204) return undefined as T;
  return res.json() as Promise<T>;
}

/** Fetch a branded alert deliverable WITH auth and save it to disk.
 *
 *  These routes are Bearer-protected like the rest of the API, so they cannot be
 *  linked to directly: a plain <a href> navigation sends no Authorization header
 *  and the browser lands on a 401 JSON body instead of a file. The filename comes
 *  from the server's Content-Disposition; `fallbackName` only covers the case
 *  where the header is missing.
 */
async function downloadArticleAlertFile(
  articleId: string,
  kind: 'docx' | 'pdf',
  fallbackName?: string | null,
): Promise<void> {
  let res: Response;
  try {
    res = await fetch(`${getApiBase()}/articles/${articleId}/alert/${kind}`, {
      headers: authHeaders(),
    });
  } catch {
    throw new NewsApiError(
      'Cannot reach the backend. Is the pharma_ci stack running?',
      0,
    );
  }
  if (!res.ok) {
    if (res.status === 401) notifyAuthExpired();
    let detail = `${res.status} ${res.statusText}`;
    try {
      const body = await res.json();
      if (typeof body?.detail === 'string') detail = body.detail;
    } catch {
      /* non-JSON error body */
    }
    throw new NewsApiError(detail, res.status);
  }

  // Prefer the server's filename — it is the one the skill actually stamped.
  const disp = res.headers.get('Content-Disposition') ?? '';
  const match = /filename="?([^"';]+)"?/i.exec(disp);
  const name = match?.[1] || fallbackName || `alert.${kind}`;

  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

function qs(params: Record<string, string | number | undefined | null>): string {
  const parts = Object.entries(params)
    .filter(([, v]) => v !== undefined && v !== null && v !== '')
    .map(([k, v]) => `${encodeURIComponent(k)}=${encodeURIComponent(String(v))}`);
  return parts.length ? `?${parts.join('&')}` : '';
}

// ── Types (mirror app/schemas/feed.py and article schemas) ──────────────────

export type Priority = 'high' | 'medium' | 'low' | 'ignore';

/** Provenance of an indication assignment (P056-S012). 'feed_prior' means the
    indication was inherited from feed routing only — unverified against the
    article content. Older payloads omit the field entirely (legacy). */
export type IndicationSource = 'content' | 'feed_prior' | 'manual';

export interface RelatedArticle {
  article_id: string;
  title: string;
  source_name: string | null;
  url: string;
  published_at: string | null;
  similarity_score: number | null;
}

export interface TrialChangeField {
  field: string;
  old_value: string | null;
  new_value: string | null;
  magnitude: string | null;
  direction: string | null;
  // Not sent on the inline sidecar any more — no 0-100 score renders on a feed card. The
  // standalone TrialChange (below) still carries it; that is a different endpoint.
  so_what?: string | null;
}

export interface TrialChangeSidecar {
  nct_id: string;
  version_from: number | null;
  version_to: number | null;
  version_from_date: string | null;
  version_to_date: string | null;
  changes: TrialChangeField[];
}

// CI Scientists Live — inline event-capture data on a shipped feed item (04 §4).
export interface EventCaptureSidecar {
  event_id: string;
  event_type: string;
  company: string | null;
  occurred_at: string | null;
  slide_count: number;
  hero_slide_url: string | null;
  qa_count: number;
  top_qa: { asker?: string; asker_firm?: string | null; question?: string; answerer?: string; answer?: string }[];
  metrics: { label?: string; value?: string; period?: string | null }[];
  artifact_version: number;
}

export interface FeedNewsItem {
  article_id: string;
  title: string;
  headline: string | null;
  summary: string | null;
  key_facts: string[] | Record<string, unknown> | null;
  event_type: string | null;
  priority: Priority | null;
  priority_score: number | null;
  indications: string[] | null;
  indication_source?: IndicationSource | null;
  indication_confidence?: number | null;
  companies: unknown[] | Record<string, unknown> | null;
  products: string[] | null;
  source_name: string | null;
  url: string;
  published_at: string | null;
  scraped_at: string | null;
  event_date: string | null;
  content_type: string | null;
  // Reader-facing category bucket (Press&PR / Regulatory / Science / Conferences
  // leaf). Always present ('news' is the fallback).
  feed_category: string | null;
  source_tier: number | null;
  so_what: string | null;
  subject_match: boolean | null;
  is_alert: boolean;
  duplicates: RelatedArticle[];
  // Present on trial-update items: the exact CT.gov version-to-version diff.
  trial_change?: TrialChangeSidecar | null;
  // Present on shipped CI Scientists Live items: inline hero slide + top Q&A + metrics.
  event_capture?: EventCaptureSidecar | null;
}

export interface FeedCriteria {
  content_types?: string[];
  event_types?: string[];
  source_tiers?: number[];
  priority?: string[];
  recency_hours?: number | null;
  hide_undated?: boolean;
  exclude_mention_only?: boolean;
}

export interface FeedView {
  id: string;
  feed_key: string;
  name: string;
  is_default: boolean;
  is_system: boolean;
  position: number;
  criteria: FeedCriteria;
}

export interface CriteriaOptions {
  content_types: { value: string; label: string }[];
  event_types: string[];
  source_tiers: { value: number; label: string }[];
  priorities: string[];
}

export interface FeedMute {
  id: string;
  feed_key: string;
  target_kind: string;
  target_value: string;
  reason: string | null;
  created_by: string | null;
}

export interface TrialChange {
  id: string;
  nct_id: string;
  indication: string | null;
  asset: string | null;
  sponsor: string | null;
  title: string | null;
  field: string;
  old_value: string | null;
  new_value: string | null;
  magnitude: string | null;
  direction: string | null;
  materiality: number;
  so_what: string | null;
  version_from: number | null;
  version_to: number | null;
  version_from_date: string | null;
  version_to_date: string | null;
}

export interface FeedSummary {
  indication: string;
  label: string;
  description: string;
  total: number;
  alert_count: number;
  items: FeedNewsItem[];
}

export interface FeedHome {
  feeds: FeedSummary[];
}

export interface FeedNewsList {
  indication: string;
  label: string;
  description: string;
  total: number;
  limit: number;
  offset: number;
  items: FeedNewsItem[];
}

export interface ArticleAIAnalysis {
  headline: string | null;
  summary: string | null;
  key_facts: string[] | Record<string, unknown> | null;
  event_type: string | null;
  companies: unknown[] | Record<string, unknown> | null;
  products: string[] | null;
  molecules: string[] | null;
  therapy_areas: string[] | null;
  indications: string[] | null;
  indication_source?: IndicationSource | null;
  indication_confidence?: number | null;
  geography: string[] | null;
  regulatory_body: string | null;
  trial_ids: string[] | null;
  trial_phase: string | null;
  competitive_implications: string | null;
  affected_assets: string[] | null;
  priority: Priority | null;
  priority_score: number | null;
  priority_reasoning: string | null;
  business_impact: string | null;
  recommended_action: string | null;
  confidence_score: number | null;
  model_version: string | null;
}

export interface ArticleEntity {
  id: string;
  entity_type: string | null;
  entity_value: string | null;
}

export interface ArticleDetail {
  id: string;
  source_id: string | null;
  url: string;
  title: string;
  published_at: string | null;
  scraped_at: string | null;
  word_count: number | null;
  status: string;
  cleaned_text: string | null;
  ai_analysis: ArticleAIAnalysis | null;
  entities: ArticleEntity[];
  // Semantic-dedup cluster.
  duplicates: RelatedArticle[];
  primary: RelatedArticle | null;
  // For CT.gov trial-update articles: the exact version-to-version change.
  trial_change?: TrialChangeSidecar | null;
  // Did a ticked [topic x band] criteria cell fire? Same predicate as the feed chip, so the
  // detail page and the feed can no longer disagree about whether a story alerted.
  is_alert?: boolean;
  alert_topics?: string[];
  alert_reasoning?: string | null;
}

// ── Feed-config types ───────────────────────────────────────────────────────

export interface Recipient {
  id: string;
  feed_key: string;
  email: string;
  role: string | null;
  hidden: boolean;
  created_at: string;
}

export type KeywordTab = 'asset' | 'company' | 'trial_id';

export interface KeywordRule {
  id?: string;
  /** Stable identity across a save. `id` is NOT stable — saving a tab deletes and re-inserts
   *  every row, so each UUID churns. The server preserves whatever slug it receives and mints a
   *  content-derived one for a genuinely new row, so this must be round-tripped untouched:
   *  read it in the GET, send it back in the PUT, never edit or reorder it. Dropping it is what
   *  used to null a whole tab's slugs on every "Save changes". */
  slug?: string | null;
  /** Does this rule go out and FETCH, or only judge what arrived? Every rule qualifies an article
   *  that reaches us by any route; only a discovery-eligible one compiles into an outbound Google
   *  News query. Round-tripped for the same reason `slug` is — the save is a full replace, so a
   *  field the client drops is reset to the default on every row in the tab. */
  discovery_eligible?: boolean;
  terms: Record<string, string[]>;
  priority: string;
  group_no: number;
  position: number;
}

export interface KeywordRulesList {
  feed_key: string;
  tab: KeywordTab;
  rules: KeywordRule[];
}

export interface AlertTopic {
  id: string;
  section: string;
  label: string;
  /** "What triggers an alert" — the agreed scope definition for this topic. */
  trigger?: string | null;
  position: number;
  is_custom: boolean;
}

/** One ticked matrix cell: this topic, at this priority band. */
export interface CriterionCell {
  topic_id: string;
  band: 'high' | 'medium' | 'low';
}

export interface CompetitionGroup {
  group_no: number;
  name: string | null;
  companies: string[];
}

export interface AlertCriteriaState {
  topics: AlertTopic[];
  selections: CriterionCell[];
  filters: Record<string, string[]>;
  groups: CompetitionGroup[];
}

// ── AI model settings ───────────────────────────────────────────────────────

// 'claude_subscription' is not an API: it runs `claude -p` on a personal Pro/Max
// plan (no API credits). Backend-restricted to the 'document' profile.
export type AiProvider =
  | 'openai' | 'ollama' | 'anthropic' | 'gemini' | 'deepseek' | 'voyage'
  | 'claude_subscription';

// The switchable text profiles. CI Scientists Live adds event_structuring +
// event_exec_summary (DOCS 17 §3.1). 'document' = the client-ready branded .docx.
export type AiProfileName =
  | 'collation' | 'alert' | 'scrape' | 'embeddings'
  | 'event_structuring' | 'event_exec_summary' | 'document';

export interface AiProfileTestResult {
  ok: boolean;
  state: 'verified' | 'auth' | 'rate_limit' | 'cli_missing' | 'not_configured'
       | 'failed' | 'not_applicable';
  detail: string;
  provider: string;
  model: string;
  cli_version: string;
  latency_ms: number;
  api_key_scrubbed: boolean;
  reported_cost_usd: number;
}

export interface AiProfile {
  profile: AiProfileName;
  provider: AiProvider;
  model: string;
  endpoint: string;
  has_api_key: boolean;
}

export interface AiSettings {
  collation: AiProfile;
  alert: AiProfile;
  scrape: AiProfile;
  embeddings: AiProfile;
  event_structuring: AiProfile;
  event_exec_summary: AiProfile;
  document: AiProfile;
  providers: AiProvider[];
  embedding_providers: AiProvider[];
  // Which profiles may run on the Claude subscription, and the models it accepts.
  // Server-supplied so the UI never hardcodes the guardrail.
  subscription_profiles: AiProfileName[];
  subscription_models: string[];
}

export interface AiProfileUpdate {
  provider: AiProvider;
  model: string;
  endpoint?: string;
  // "" leaves the stored key untouched; "__CLEAR__" wipes it.
  api_key?: string;
}

// ── CI Scientists Live — AUDIO transcription engine settings (DOCS 17 §9) ────
export type TranscriptionRoleName = 'primary' | 'live';
export interface TranscriptionRole {
  role: string;
  engine: string;
  model: string;
  endpoint: string;
  fallback_engine: string | null;
  params: Record<string, unknown>;
  has_api_key: boolean;
}
export interface TranscriptionSettings {
  primary: TranscriptionRole;
  live: TranscriptionRole;
  engines: Record<string, string[]>;
  models: Record<string, string[]>;
  labels: Record<string, string>;
  cost_rates: Record<string, number>;
}
export interface TranscriptionRoleUpdate {
  engine: string;
  model: string;
  endpoint?: string;
  fallback_engine?: string | null;
  params?: Record<string, unknown>;
  api_key?: string;
}
export interface TranscriptionProbe {
  ok: boolean;
  detail: string;
  engine: string;
  latency_ms: number | null;
}

// ── Source registry (the monitored URLs) ────────────────────────────────────

export type SourceStatusT = 'active' | 'paused' | 'degraded' | 'failed';

export interface Source {
  id: string;
  name: string;
  url: string;
  source_type: string;
  scraping_method: string;
  status: SourceStatusT;
  trust_score: number;
  therapy_areas: string[] | null;
  // The indication feeds this source supplies (authoritative source_feeds plane).
  // A source can feed several indications at once.
  feed_keys?: string[] | null;
  scrapegraph_config: Record<string, unknown> | null;
  last_success_at: string | null;
  last_checked_at: string | null;
  failure_count: number;
  consecutive_failures: number;
  crawl_batch_group: string | null;
}

export interface SourceListResp {
  total: number;
  limit: number;
  offset: number;
  items: Source[];
}

export interface SourceCreate {
  name: string;
  url: string;
  source_type: string;
  scraping_method: string;
  trust_score: number;
  therapy_areas?: string[] | null;
  // Link this source to one OR MORE indication feeds; the API syncs source_feeds.
  feed_keys?: string[] | null;
  scrapegraph_config?: Record<string, unknown> | null;
}

export type SourceUpdate = Partial<SourceCreate> & { status?: SourceStatusT };

// ── News filter (per feed) ──────────────────────────────────────────────────

export interface FilterConfig {
  feed_key: string;
  include_keywords: string[];
  exclude_keywords: string[];
  blocked_publishers: string[];
  recency_hours: number;
  ai_relevance_enabled: boolean;
}

export type FilterConfigUpdate = Omit<FilterConfig, 'feed_key'>;

// ── Trusted-source allowlist (global) ───────────────────────────────────────

export interface SourceAllowlist {
  enabled: boolean;
  patterns: string[];
}

// ── Endpoints ───────────────────────────────────────────────────────────────

export interface ArticleCommentItem {
  id: string;
  article_id: string;
  author_name: string | null;
  body: string;
  created_at: string | null;
  is_mine: boolean;
}

/** A registered indication/feed as returned by GET /therapy-areas (the registry).
    Only the fields the feed pickers need. */
export interface TherapyAreaLite {
  key: string;
  label: string;
  enabled: boolean;
  status?: string | null;          // 'active' | 'deprecated'
  position?: number;
}

export const newsApi = {
  feedHome: () => request<FeedHome>('/feed/home'),

  feed: (
    indication: string,
    p: { search?: string; priority?: Priority; event_type?: string;
         categories?: string; view?: string; date_from?: string; date_to?: string;
         limit?: number; offset?: number } = {},
  ) => request<FeedNewsList>(`/feed/${encodeURIComponent(indication)}${qs(p)}`),

  // ── Feed views (saved lenses) + muted shelf ───────────────────────────
  feedViews: (indication: string) =>
    request<FeedView[]>(`/feed/${encodeURIComponent(indication)}/views`),

  createFeedView: (
    indication: string,
    body: { name: string; criteria: FeedCriteria; is_default?: boolean },
  ) => request<FeedView>(`/feed/${encodeURIComponent(indication)}/views`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  }),

  updateFeedView: (
    indication: string, viewId: string,
    body: { name?: string; criteria?: FeedCriteria; is_default?: boolean },
  ) => request<FeedView>(`/feed/${encodeURIComponent(indication)}/views/${viewId}`, {
    method: 'PUT', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  }),

  deleteFeedView: (indication: string, viewId: string) =>
    request<{ deleted: string }>(
      `/feed/${encodeURIComponent(indication)}/views/${viewId}`, { method: 'DELETE' }),

  criteriaOptions: (indication: string) =>
    request<CriteriaOptions>(`/feed/${encodeURIComponent(indication)}/criteria-options`),

  feedMutes: (indication: string) =>
    request<FeedMute[]>(`/feed/${encodeURIComponent(indication)}/muted`),

  createFeedMute: (
    indication: string,
    body: { target_kind: string; target_value: string; reason?: string },
  ) => request<FeedMute>(`/feed/${encodeURIComponent(indication)}/mute`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  }),

  deleteFeedMute: (indication: string, muteId: string) =>
    request<{ unmuted: string }>(
      `/feed/${encodeURIComponent(indication)}/mute/${muteId}`, { method: 'DELETE' }),

  // ── Trial Change Intelligence (Phase 3) ───────────────────────────────
  feedTrialChanges: (indication: string, minMateriality = 0) =>
    request<TrialChange[]>(
      `/feed/${encodeURIComponent(indication)}/trial-changes?min_materiality=${minMateriality}&limit=100`),

  trialChangeTimeline: (nct: string) =>
    request<TrialChange[]>(`/trials/${encodeURIComponent(nct)}/changes`),

  detectTrialChanges: (nct: string, indication?: string, asset?: string) =>
    request<{ nct_id: string; new_changes: number }>(
      `/trials/${encodeURIComponent(nct)}/detect-changes${qs({ indication, asset })}`,
      { method: 'POST' }),

  getArticle: (id: string) => request<ArticleDetail>(`/articles/${id}`),

  // On-demand: fetch the whole original article body for a snippet-only item.
  fetchArticleFulltext: (id: string) =>
    request<ArticleDetail>(`/articles/${id}/fetch-fulltext`, { method: 'POST' }),

  markIrrelevant: (id: string) =>
    request<unknown>(`/articles/${id}/mark-irrelevant`, { method: 'POST' }),

  // Comments (D58)
  listComments: (id: string) =>
    request<ArticleCommentItem[]>(`/articles/${id}/comments`),
  addComment: (id: string, body: string) =>
    request<ArticleCommentItem>(`/articles/${id}/comments`, {
      method: 'POST',
      body: JSON.stringify({ body }),
    }),

  // Recipients
  recipients: (feedKey: string) =>
    request<Recipient[]>(`/feeds/${feedKey}/recipients`),
  addRecipient: (feedKey: string, body: { email: string; role?: string; hidden?: boolean }) =>
    request<Recipient>(`/feeds/${feedKey}/recipients`, {
      method: 'POST', body: JSON.stringify(body),
    }),
  deleteRecipient: (feedKey: string, id: string) =>
    request<void>(`/feeds/${feedKey}/recipients/${id}`, { method: 'DELETE' }),

  // Keyword rules
  keywordRules: (feedKey: string, tab: KeywordTab) =>
    request<KeywordRulesList>(`/feeds/${feedKey}/keyword-rules${qs({ tab })}`),
  saveKeywordRules: (feedKey: string, tab: KeywordTab, rules: KeywordRule[]) =>
    request<KeywordRulesList>(`/feeds/${feedKey}/keyword-rules${qs({ tab })}`, {
      method: 'PUT', body: JSON.stringify({ rules }),
    }),

  // Alert criteria
  alertCriteria: (feedKey: string) =>
    request<AlertCriteriaState>(`/feeds/${feedKey}/alert-criteria`),
  saveAlertCriteria: (
    feedKey: string,
    body: {
      selections: CriterionCell[];
      filters: Record<string, string[]>;
      groups: CompetitionGroup[];
    },
  ) =>
    request<AlertCriteriaState>(`/feeds/${feedKey}/alert-criteria`, {
      method: 'PUT', body: JSON.stringify(body),
    }),
  addAlertTopic: (feedKey: string, body: { section: string; label: string }) =>
    request<AlertTopic>(`/feeds/${feedKey}/alert-topics`, {
      method: 'POST', body: JSON.stringify(body),
    }),

  // Trigger an on-demand fetch for one feed (the "Update feed" action).
  fetchFeed: (feedKey: string) =>
    request<{ queued: boolean; feed_key: string; task_id: string }>(
      `/feeds/${feedKey}/fetch`,
      { method: 'POST' },
    ),

  // Pipeline counters for one feed — fetched / kept / filtered.
  feedStats: (feedKey: string) =>
    request<FeedStats>(`/feeds/${feedKey}/stats`),

  // ── On-demand alert generation ────────────────────────────────────────
  alertTemplates: () => request<AlertTemplatesList>('/alert-templates'),

  // Claude-style skills: each renders a branded .docx from its own corpus.
  alertSkills: () => request<AlertSkill[]>('/alert-skills'),

  // The skills that may run on ONE article — scoped server-side by the article's
  // indication, so a breast-cancer item offers the Stemline alerts and never the
  // category-generic MASH ones.
  articleAlertSkills: (articleId: string) =>
    request<AlertSkill[]>(`/articles/${articleId}/alert-skills`),

  // Run a skill on arbitrary pasted text (Summarize tab) → alert text +
  // branded .docx (base64). No article needed.
  runSkillOnText: (skillId: string, body: { text: string; title?: string }) =>
    request<SkillRunResult>(`/skills/${skillId}/run`, {
      method: 'POST', body: JSON.stringify(body),
    }),

  getArticleAlert: (articleId: string) =>
    request<ArticleAlert | null>(`/articles/${articleId}/alert`),

  triggerArticleAlertSkill: (articleId: string, skillId: string) =>
    request<ArticleAlert>(`/articles/${articleId}/alert/skill`, {
      method: 'POST', body: JSON.stringify({ skill_id: skillId }),
    }),

  // Download the branded deliverable. These endpoints sit behind the same Bearer
  // auth as every other route, so they CANNOT be a plain <a href> — an anchor
  // navigation carries no Authorization header and the request comes back 401.
  // Fetch with auth and save the blob instead (same shape as downloadCatalystIcs).
  downloadArticleAlertDocx: (articleId: string, filename?: string | null) =>
    downloadArticleAlertFile(articleId, 'docx', filename),

  downloadArticleAlertPdf: (articleId: string, filename?: string | null) =>
    downloadArticleAlertFile(articleId, 'pdf', filename),

  humanizeArticleAlert: (articleId: string, humanizationId: string) =>
    request<ArticleAlert>(`/articles/${articleId}/alert/humanize`, {
      method: 'POST', body: JSON.stringify({ humanization_id: humanizationId }),
    }),

  // ── AI model settings ─────────────────────────────────────────────────
  aiSettings: () => request<AiSettings>('/ai-settings'),

  saveAiProfile: (profile: AiProfileName, body: AiProfileUpdate) =>
    request<AiProfile>(`/ai-settings/${profile}`, {
      method: 'PUT', body: JSON.stringify(body),
    }),

  // Round-trip the profile's backend. Only meaningful for the Claude
  // subscription, where a missing CLI / revoked token is otherwise invisible
  // until a client deliverable needs it.
  testAiProfile: (profile: AiProfileName) =>
    request<AiProfileTestResult>(`/ai-settings/${profile}/test`, { method: 'POST' }),

  // CI Scientists Live — AUDIO transcription engine settings.
  transcriptionSettings: () => request<TranscriptionSettings>('/transcription-settings'),
  saveTranscriptionRole: (role: TranscriptionRoleName, body: TranscriptionRoleUpdate) =>
    request<TranscriptionRole>(`/transcription-settings/${role}`, {
      method: 'PUT', body: JSON.stringify(body),
    }),
  testTranscriptionRole: (role: TranscriptionRoleName, body: TranscriptionRoleUpdate) =>
    request<TranscriptionProbe>(`/transcription-settings/${role}/test`, {
      method: 'POST', body: JSON.stringify(body),
    }),

  // ── Therapy-area registry (the live indication/feed list) ─────────────
  // Drives the feed pickers so they reflect every registered indication
  // (MASH/AUD/ALD/BC_HRP/…) instead of a hardcoded list. Read-open endpoint.
  listTherapyAreas: () => request<TherapyAreaLite[]>('/therapy-areas'),

  // ── Source registry (monitored URLs) ──────────────────────────────────
  listSources: (params: {
    status?: string; method?: string; q?: string; limit?: number; offset?: number;
  } = {}) => {
    const qs = new URLSearchParams();
    if (params.status) qs.set('status', params.status);
    if (params.method) qs.set('scraping_method', params.method);
    if (params.limit != null) qs.set('limit', String(params.limit));
    if (params.offset != null) qs.set('offset', String(params.offset));
    const s = qs.toString();
    return request<SourceListResp>(`/sources${s ? `?${s}` : ''}`);
  },

  createSource: (body: SourceCreate) =>
    request<Source>('/sources', { method: 'POST', body: JSON.stringify(body) }),

  updateSource: (id: string, body: SourceUpdate) =>
    request<Source>(`/sources/${id}`, { method: 'PATCH', body: JSON.stringify(body) }),

  setSourceStatus: (id: string, status: SourceStatusT) =>
    request<Source>(`/sources/${id}/status`, {
      method: 'PATCH', body: JSON.stringify({ status }),
    }),

  scrapeSource: (id: string) =>
    request<{ queued: boolean; task_id: string; source_id: string }>(
      `/sources/${id}/scrape`, { method: 'POST' },
    ),

  // ── Source health ─────────────────────────────────────────────────────
  sourceHealth: () => request<SourceHealth>('/source-health'),
  runSourceHealthCheck: () =>
    request<SourceHealthRun>('/source-health/check', { method: 'POST' }),

  // ── News filter (per feed) ────────────────────────────────────────────
  filterConfig: (feedKey: string) =>
    request<FilterConfig>(`/feeds/${feedKey}/filter`),

  saveFilterConfig: (feedKey: string, body: FilterConfigUpdate) =>
    request<FilterConfig>(`/feeds/${feedKey}/filter`, {
      method: 'PUT', body: JSON.stringify(body),
    }),

  // ── Trusted-source allowlist (global) ─────────────────────────────────
  sourceAllowlist: () => request<SourceAllowlist>('/source-allowlist'),

  saveSourceAllowlist: (body: SourceAllowlist) =>
    request<SourceAllowlist>('/source-allowlist', {
      method: 'PUT', body: JSON.stringify(body),
    }),
};

export interface SourceHealthItem {
  id: string;
  name: string;
  url: string;
  status: string;
  health: string;
  scraping_method: string | null;
  consecutive_failures: number;
  failure_count: number;
  last_success_at: string | null;
  last_checked_at: string | null;
}

export interface SourceHealth {
  counts: Record<string, number>;
  unhealthy: SourceHealthItem[];
  checked_at: string;
}

export interface SourceHealthRun {
  newly: number;
  recovered: number;
  notified: boolean;
  delivery: string;
  counts: Record<string, number>;
}

export interface FeedStats {
  feed_key: string;
  fetched: number;
  kept: number;
  filtered: number;
  processing: number;
  failed: number;
  last_fetch_at: string | null;
}

// ── Article alert (Trigger Alert / Open Output / Humanize) ─────────────────

export interface AlertTemplate {
  id: string;
  label: string;
  kind: 'category' | 'humanization';
  order: number;
}

export interface AlertTemplatesList {
  categories: AlertTemplate[];
  humanizations: AlertTemplate[];
}

export interface AlertSkill {
  id: string;
  label: string;
  description: string;
  indications: string[];
}

export interface SkillRunResult {
  skill_id: string;
  headline: string;
  text: string;
  matched_company: string | null;
  docx_base64: string | null;
  docx_filename: string | null;
}

export interface ArticleAlert {
  article_id: string;
  template_id: string;
  template_label: string | null;
  skill_id: string | null;
  has_docx: boolean;
  docx_filename: string | null;
  has_pdf: boolean;
  pdf_filename: string | null;
  humanization_id: string | null;
  humanization_label: string | null;
  content: string;
  base_content: string | null;
  matched_company: string | null;
  model_version: string | null;
  tokens_used: number | null;
  created_at: string | null;
  updated_at: string | null;
}
