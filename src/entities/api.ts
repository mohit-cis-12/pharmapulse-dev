// Entities / competitor-intelligence API client.
import { authHeaders, fetchWithRetry, getApiBase, notifyAuthExpired } from '../pipeline/api';

export interface EntityListItem {
  entity_type: string;
  name: string;
  article_count: number;
  last_seen: string | null;
}

export interface EntityArticleItem {
  id: string;
  title: string | null;
  url: string | null;
  source_name: string | null;
  published_at: string | null;
  created_at: string | null;
  priority: string | null;
  event_type: string | null;
  indications: string[];
  summary: string | null;
}

export interface EntityStat {
  label: string;
  count: number;
}

export interface EntityIntelItem {
  id: string;
  fact: string;
  category: string | null;
  source_label: string | null;
  created_at: string | null;
}

export interface EntityDetail {
  entity_type: string;
  name: string;
  article_count: number;
  last_seen: string | null;
  aliases: string[];
  by_event_type: EntityStat[];
  by_indication: EntityStat[];
  recent_articles: EntityArticleItem[];
  intel: EntityIntelItem[];
}

export interface FollowItem {
  entity_type: string;
  entity_value: string;
}

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetchWithRetry(`${getApiBase()}${path}`, {
      ...init,
      headers: authHeaders(init?.headers),
    });
  } catch {
    throw new Error('Cannot reach the server.');
  }
  if (res.status === 401) notifyAuthExpired();
  if (!res.ok) {
    let msg = `${res.status} ${res.statusText}`;
    try {
      const body = await res.json();
      if (typeof body?.detail === 'string') msg = body.detail;
    } catch {
      /* non-JSON */
    }
    throw new Error(msg);
  }
  return res.json() as Promise<T>;
}

export function listEntities(
  type: string,
  q = '',
  limit = 60,
  includeNoncommercial = false,
): Promise<EntityListItem[]> {
  const params = new URLSearchParams({ type, limit: String(limit) });
  if (q.trim()) params.set('q', q.trim());
  if (includeNoncommercial) params.set('include_noncommercial', 'true');
  return req<EntityListItem[]>(`/entities?${params.toString()}`);
}

/** Like listEntities, but also surfaces the X-Unreviewed-Count header so the UI
    can offer a "Show unreviewed (N)" toggle. Junk entities (US states as
    companies, "placebo"/"N/A") are hidden unless includeUnreviewed is true. */
export async function browseEntities(
  type: string,
  q = '',
  limit = 60,
  includeNoncommercial = false,
  includeUnreviewed = false,
): Promise<{ items: EntityListItem[]; unreviewed: number }> {
  const params = new URLSearchParams({ type, limit: String(limit) });
  if (q.trim()) params.set('q', q.trim());
  if (includeNoncommercial) params.set('include_noncommercial', 'true');
  if (includeUnreviewed) params.set('include_unreviewed', 'true');
  const res = await fetchWithRetry(`${getApiBase()}/entities?${params.toString()}`, {
    headers: authHeaders(),
  });
  if (res.status === 401) notifyAuthExpired();
  if (!res.ok) throw new Error(`${res.status} ${res.statusText}`);
  const items = (await res.json()) as EntityListItem[];
  const unreviewed = Number(res.headers.get('X-Unreviewed-Count') || '0');
  return { items, unreviewed };
}

export function entityDetail(type: string, name: string): Promise<EntityDetail> {
  return req<EntityDetail>(`/entities/${type}/${encodeURIComponent(name)}`);
}

// ── Watchlist (per-user follows) ──────────────────────────────────────────────

export function listFollows(): Promise<FollowItem[]> {
  return req<FollowItem[]>('/me/follows');
}

export function addFollow(entity_type: string, entity_value: string): Promise<FollowItem> {
  return req<FollowItem>('/me/follows', {
    method: 'POST',
    body: JSON.stringify({ entity_type, entity_value }),
  });
}

export function removeFollow(entity_type: string, entity_value: string): Promise<{ ok: boolean }> {
  const p = new URLSearchParams({ entity_type, entity_value });
  return req<{ ok: boolean }>(`/me/follows?${p.toString()}`, { method: 'DELETE' });
}

export function watchlistFeed(limit = 40): Promise<EntityArticleItem[]> {
  return req<EntityArticleItem[]>(`/me/watchlist/feed?limit=${limit}`);
}

export interface Battlecard {
  name: string;
  entity_type: string;
  markdown: string;
  model: string;
  article_count: number;
}

export function generateBattlecard(type: string, name: string): Promise<Battlecard> {
  return req<Battlecard>(`/entities/${type}/${encodeURIComponent(name)}/battlecard`, {
    method: 'POST',
  });
}

export interface MergeResult {
  from: string;
  into: string;
  entity_type: string;
  merged_articles: number;
  alias_created: boolean;
}

/** Merge one entity variant into another canonical name (admin). */
export function mergeEntities(type: string, fromValue: string, intoValue: string): Promise<MergeResult> {
  return req<MergeResult>(`/entities/${type}/merge`, {
    method: 'POST',
    body: JSON.stringify({ from_value: fromValue, into_value: intoValue }),
  });
}

export interface TrialStatusSnapshot { status: string | null; recorded_at: string | null; }
export interface AssetTrial {
  nct_id: string;
  phase: string | null;
  phase_rank: number | null;
  status: string | null;
  sponsor: string | null;
  indication: string | null;
  primary_completion_date: string | null;
  url: string | null;
  status_history: TrialStatusSnapshot[];
}
export interface AssetCatalyst {
  event_date: string | null;
  date_precision: string;
  catalyst_type: string;
  title: string;
  url: string | null;
}
export interface AssetCompetitor { asset: string; phase_rank: number | null; sponsor: string | null; }
export interface AssetProfile {
  asset: string;
  entity_type: string;
  moa_class: string | null;
  developers: string[];
  trial_count: number;
  trials: AssetTrial[];
  catalysts: AssetCatalyst[];
  competitive_set: AssetCompetitor[];
}

export function assetProfile(type: string, name: string): Promise<AssetProfile> {
  return req<AssetProfile>(`/entities/${type}/${encodeURIComponent(name)}/asset-profile`);
}

export interface LabelCount { label: string; count: number; }
export interface CompetitiveAnalytics {
  range_days: number;
  share_of_voice: { name: string; count: number; pct: number }[];
  weekly: { week: string; count: number }[];
  by_event_type: LabelCount[];
  by_indication: LabelCount[];
}

export function competitiveAnalytics(days = 90): Promise<CompetitiveAnalytics> {
  return req<CompetitiveAnalytics>(`/analytics/competitive?days=${days}`);
}

// ── Momentum (H119) + coverage quality (H120) + latest signal (F84) ─────────────
export interface MomentumRow { name: string; recent: number; older: number; total: number; momentum: number; }
export interface Momentum { days: number; rising: MomentumRow[]; falling: MomentumRow[]; }
export function competitiveMomentum(days = 180): Promise<Momentum> {
  return req<Momentum>(`/analytics/momentum?days=${days}`);
}
export interface CoverageQuality {
  total_articles: number; duplicates: number; dedup_rate: number;
  enriched: number; enrichment_rate: number; high_priority: number;
  filtered_out: number; filter_rate: number;
}
export function coverageQuality(): Promise<CoverageQuality> {
  return req<CoverageQuality>('/analytics/coverage-quality');
}
export interface LatestSignal {
  entity_type: string; name: string; signal_count: number;
  latest_signal_at: string | null; latest_title: string | null; latest_type: string | null;
}
export function latestSignal(type: string, name: string): Promise<LatestSignal> {
  return req<LatestSignal>(`/entities/${type}/${encodeURIComponent(name)}/latest-signal`);
}

// ── Collections / decks (D59) ───────────────────────────────────────────────────
export interface Collection { id: string; name: string; share_token: string; item_count: number; created_at: string | null; }
export interface CollectionItem { article_id: string; title: string | null; url: string | null; added_at: string | null; }
export interface CollectionDetail extends Collection { items: CollectionItem[]; }

export function listCollections(): Promise<Collection[]> { return req<Collection[]>('/collections'); }
export function createCollection(name: string): Promise<Collection> {
  return req<Collection>('/collections', { method: 'POST', body: JSON.stringify({ name }) });
}
export function getCollection(id: string): Promise<CollectionDetail> { return req<CollectionDetail>(`/collections/${id}`); }
export function deleteCollection(id: string): Promise<{ ok: boolean }> { return req(`/collections/${id}`, { method: 'DELETE' }); }
export function addToCollection(id: string, body: { article_id: string; title?: string; url?: string }): Promise<CollectionItem> {
  return req<CollectionItem>(`/collections/${id}/items`, { method: 'POST', body: JSON.stringify(body) });
}

// ── Saved searches ────────────────────────────────────────────────────────────

export interface SavedSearch {
  id: string;
  name: string;
  kind: string;
  query: string | null;
}

export function listSavedSearches(): Promise<SavedSearch[]> {
  return req<SavedSearch[]>('/me/searches');
}
export function createSavedSearch(name: string, kind: string, query: string): Promise<SavedSearch> {
  return req<SavedSearch>('/me/searches', {
    method: 'POST',
    body: JSON.stringify({ name, kind, query }),
  });
}
export function deleteSavedSearch(id: string): Promise<{ ok: boolean }> {
  return req<{ ok: boolean }>(`/me/searches/${id}`, { method: 'DELETE' });
}

// ── CSV export (client-side, Excel-compatible) ─────────────────────────────────

export function downloadCsv(filename: string, rows: Record<string, unknown>[]): void {
  if (!rows.length) return;
  const headers = Object.keys(rows[0]);
  const esc = (v: unknown) => `"${String(v ?? '').replace(/"/g, '""')}"`;
  const csv = [
    headers.join(','),
    ...rows.map((r) => headers.map((h) => esc(r[h])).join(',')),
  ].join('\n');
  const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' });
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = filename;
  a.click();
}
