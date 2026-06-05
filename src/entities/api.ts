// Entities / competitor-intelligence API client.
import { authHeaders, getApiBase, notifyAuthExpired } from '../pipeline/api';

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
    res = await fetch(`${getApiBase()}${path}`, {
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

export function listEntities(type: string, q = '', limit = 60): Promise<EntityListItem[]> {
  const params = new URLSearchParams({ type, limit: String(limit) });
  if (q.trim()) params.set('q', q.trim());
  return req<EntityListItem[]>(`/entities?${params.toString()}`);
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
