// Morning Brief API client — "what changed since you last logged in".
import { authHeaders, fetchWithRetry, getApiBase, notifyAuthExpired } from '../pipeline/api';

export interface BriefArticle {
  id: string;
  title: string | null;
  url: string | null;
  source_name: string | null;
  event_type: string | null;
  indication: string | null;
  created_at: string | null;
}
export interface BriefSignal {
  title: string;
  why: string | null;
  signal_type: string;
  score: number;
  url: string | null;
  // D1 ranking metadata (optional: older payloads predate these fields).
  industry?: boolean;
  cluster_key?: string | null;
  cluster_size?: number;
}
export interface BriefCatalyst {
  event_date: string;
  title: string;
  catalyst_type: string;
  company: string | null;
  indication: string | null;
}
export interface MorningBrief {
  since: string;
  is_first_login: boolean;
  pending_review: number;
  counts: { high_articles: number; signals: number; catalysts_14d: number };
  new_articles: BriefArticle[];
  new_signals: BriefSignal[];
  upcoming_catalysts: BriefCatalyst[];
  // D1: academic/non-industry signal clusters, hidden behind a toggle by default.
  academic_count?: number;
  academic_items?: BriefSignal[];
}

export async function getMorningBrief(): Promise<MorningBrief> {
  let res: Response;
  try {
    res = await fetchWithRetry(`${getApiBase()}/me/brief`, { headers: authHeaders() });
  } catch {
    throw new Error('Cannot reach the server.');
  }
  if (res.status === 401) notifyAuthExpired();
  if (!res.ok) throw new Error(`${res.status} ${res.statusText}`);
  return res.json() as Promise<MorningBrief>;
}

export interface BriefNarrative { narrative: string; model: string | null; item_count: number; }
export async function getBriefNarrative(): Promise<BriefNarrative> {
  const res = await fetchWithRetry(`${getApiBase()}/me/brief/narrative`, { headers: authHeaders() });
  if (res.status === 401) notifyAuthExpired();
  if (!res.ok) throw new Error(`${res.status} ${res.statusText}`);
  return res.json() as Promise<BriefNarrative>;
}
