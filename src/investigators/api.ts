// Investigator function-page API client (P020/P027) — single-KOL profile built
// from CT.gov principal-investigator records only (product decision).
import { authHeaders, fetchWithRetry, getApiBase, notifyAuthExpired } from '../pipeline/api';

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetchWithRetry(`${getApiBase()}${path}`, { ...init, headers: authHeaders(init?.headers) });
  } catch {
    throw new Error('Cannot reach the server.');
  }
  if (res.status === 401) notifyAuthExpired();
  if (!res.ok) {
    let msg = `${res.status} ${res.statusText}`;
    try { const b = await res.json(); if (typeof b?.detail === 'string') msg = b.detail; } catch { /* */ }
    throw new Error(msg);
  }
  return res.json() as Promise<T>;
}

// ── Investigator page — GET /investigators/{name} ─────────────────────────────
export interface InvestigatorProfile {
  name: string;
  affiliation: string | null;
  trial_count: number;
  max_phase_rank: number | null;
  indications: string[];
  sponsors: string[];
  centrality: number | null;
  last_trial_start: string | null;
}

export interface InvestigatorTrial {
  nct_id: string;
  title: string | null;
  phase: string | null;
  status: string | null;
  indication: string | null;
  role: string | null;
  start_date: string | null;
}

export interface CoInvestigator {
  name: string;
  shared_trials: number;
}

export interface InvestigatorPageData {
  profile: InvestigatorProfile;
  trials: InvestigatorTrial[];
  co_investigators: CoInvestigator[];
}

/** 404 when the investigator is unknown. */
export function getInvestigator(name: string): Promise<InvestigatorPageData> {
  return req<InvestigatorPageData>(`/investigators/${encodeURIComponent(name)}`);
}
