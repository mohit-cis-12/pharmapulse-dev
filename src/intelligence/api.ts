// Tier-2 intelligence API client — landscape, catalysts, signals, synthesis.
import { authHeaders, getApiBase, notifyAuthExpired } from '../pipeline/api';

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${getApiBase()}${path}`, { ...init, headers: authHeaders(init?.headers) });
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

// ── Landscape (B1) ────────────────────────────────────────────────────────────
export interface LandscapeAsset {
  asset: string;
  moa_class: string | null;
  sponsors: string[];
  lead_sponsor: string | null;
  is_industry: boolean;
  max_phase: string;
  max_phase_rank: number;
  statuses: string[];
  is_recruiting: boolean;
  trial_count: number;
  indications: string[];
  nearest_readout: string | null;
  nct_ids: string[];
  corpus_mentions: number;
  ci_score: number;
  competitive: boolean;
}
export interface LandscapeAssets {
  indication: string;
  focus: string;
  asset_count: number;
  total_asset_count: number;
  assets: LandscapeAsset[];
}
export interface MatrixRow { moa_class: string; cells: Record<string, number>; total: number; }
export interface LandscapeMatrix {
  indication: string;
  focus: string;
  phases: string[];
  rows: MatrixRow[];
  asset_total: number;
}

export function landscapeAssets(indication: string, focus = 'competitive'): Promise<LandscapeAssets> {
  const p = new URLSearchParams({ focus });
  if (indication && indication !== 'ALL') p.set('indication', indication);
  return req<LandscapeAssets>(`/landscape/assets?${p.toString()}`);
}
export function landscapeMatrix(indication: string, focus = 'competitive'): Promise<LandscapeMatrix> {
  const p = new URLSearchParams({ focus });
  if (indication && indication !== 'ALL') p.set('indication', indication);
  return req<LandscapeMatrix>(`/landscape/matrix?${p.toString()}`);
}
export function landscapeSync(): Promise<{ ok: boolean; synced: Record<string, unknown> }> {
  return req('/landscape/sync', { method: 'POST' });
}

// ── Catalysts (B2) ────────────────────────────────────────────────────────────
export interface Catalyst {
  id: string;
  event_date: string;
  date_precision: string;
  catalyst_type: string;
  title: string;
  company: string | null;
  asset: string | null;
  indication: string | null;
  nct_id: string | null;
  url: string | null;
  source: string;
  confidence: number | null;
}

export function listCatalysts(
  indication: string,
  catalystType = 'all',
  daysAhead?: number,
  limit = 300,
): Promise<Catalyst[]> {
  const p = new URLSearchParams({ upcoming: 'true', limit: String(limit) });
  if (indication && indication !== 'ALL') p.set('indication', indication);
  if (catalystType && catalystType !== 'all') p.set('catalyst_type', catalystType);
  if (daysAhead) p.set('days_ahead', String(daysAhead));
  return req<Catalyst[]>(`/catalysts?${p.toString()}`);
}

export function refreshCatalysts(): Promise<{ ok: boolean; scanned: number; catalysts_added: number }> {
  return req('/catalysts/refresh', { method: 'POST' });
}

// ── Signals (B3) ──────────────────────────────────────────────────────────────
export interface Signal {
  id: string;
  signal_type: string;
  entity_type: string | null;
  entity_value: string | null;
  asset: string | null;
  indication: string | null;
  score: number;
  title: string;
  why: string | null;
  url: string | null;
  detected_at: string | null;
}

export function listSignals(
  indication: string,
  signalType = 'all',
  days = 30,
  limit = 100,
): Promise<Signal[]> {
  const p = new URLSearchParams({ days: String(days), limit: String(limit) });
  if (indication && indication !== 'ALL') p.set('indication', indication);
  if (signalType && signalType !== 'all') p.set('signal_type', signalType);
  return req<Signal[]>(`/signals?${p.toString()}`);
}

export function detectSignals(): Promise<{ ok: boolean; total: number } & Record<string, number>> {
  return req('/signals/detect', { method: 'POST' });
}

/** Fetch the .ics with auth and trigger a browser download. */
export async function downloadCatalystIcs(indication: string, catalystType = 'all'): Promise<void> {
  const p = new URLSearchParams();
  if (indication && indication !== 'ALL') p.set('indication', indication);
  if (catalystType && catalystType !== 'all') p.set('catalyst_type', catalystType);
  const res = await fetch(`${getApiBase()}/catalysts/calendar.ics?${p.toString()}`, {
    headers: authHeaders(),
  });
  if (res.status === 401) notifyAuthExpired();
  if (!res.ok) throw new Error(`${res.status} ${res.statusText}`);
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = 'ci-scientists-catalysts.ics';
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}
