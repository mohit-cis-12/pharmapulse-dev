// Trial function-page API client (P026) — single-trial profile (S001), graded
// change history and on-demand CT.gov change detection (S016).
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

// ── Trial page (S001) — GET /trials/{nct} ─────────────────────────────────────
export interface TrialCore {
  nct_id: string;
  title: string | null;
  indication: string | null;
  asset: string | null;
  moa_class: string | null;
  sponsor: string | null;
  phase: string | null;
  phase_rank: number | null;
  status: string | null;
  enrollment: number | null;
  locations_count: number | null;
  start_date: string | null;
  primary_completion_date: string | null;
  completion_date: string | null;
  url: string | null;
  last_synced_at: string | null;
}

export interface TrialStatusEntry {
  status: string;
  phase_rank: number | null;
  recorded_at: string | null;
}

export interface TrialInvestigator {
  name: string;
  affiliation: string | null;
  role: string | null;
}

export interface TrialVersion {
  version_no: number;
  version_date: string | null;
  primary_outcomes: string[] | null;
  // The snapshot's age band arrives as an object; older payloads may carry
  // free text — render code handles both.
  eligibility: { min_age: string | null; max_age: string | null } | string | null;
  sites: Array<{ city: string | null; country: string | null; facility: string | null }> | number | null;
}

export interface TrialChangesSummary {
  total: number;
  material: number;
  last_change_date: string | null;
}

export interface TrialPageData {
  trial: TrialCore;
  /** Oldest first. */
  status_history: TrialStatusEntry[];
  investigators: TrialInvestigator[];
  latest_version: TrialVersion | null;
  changes_summary: TrialChangesSummary;
}

export function getTrialPage(nct: string): Promise<TrialPageData> {
  return req<TrialPageData>(`/trials/${encodeURIComponent(nct)}`);
}

// ── Trial changes (S016 / P041) — GET /trials/{nct}/changes ──────────────────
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

/** Newest first. */
export function getTrialChanges(nct: string): Promise<TrialChange[]> {
  return req<TrialChange[]>(`/trials/${encodeURIComponent(nct)}/changes`);
}

/** On-demand CT.gov history pull — may take ~5-15s. */
export function detectChangesNow(nct: string, indication?: string | null): Promise<{ nct_id: string; new_changes: number }> {
  const p = new URLSearchParams();
  if (indication && indication !== 'ALL') p.set('indication', indication);
  const q = p.toString();
  return req(`/trials/${encodeURIComponent(nct)}/detect-changes${q ? `?${q}` : ''}`, { method: 'POST' });
}

// ── PoS forecast (P045 S002) — GET /trials/{nct}/forecast ────────────────────
// The output is always probability + reference class + uncertainty — never a
// bare point estimate.
export interface ForecastReferenceClass {
  label: string;
  n: number;
  advanced: number;
  /** Base rate of advancement in the class, 0–1. */
  rate: number;
  ci_low: number;
  ci_high: number;
  /** 0 = exact class; >0 = levels backed off to find enough comparable trials. */
  backoff_level: number;
}

export interface ForecastFeatureAttribution {
  feature: string;
  value: number | string | null;
  weight: number;
  /** Signed contribution to the forecast (positive pushes probability up). */
  contribution: number;
}

export interface ForecastTrackRecord {
  brier: number;
  n_resolved: number;
  last_resolved_at: string | null;
}

export interface TrialForecast {
  /** 0–1. */
  probability: number;
  uncertainty: { low: number; high: number };
  reference_class: ForecastReferenceClass;
  feature_attributions: ForecastFeatureAttribution[];
  model_version: string;
  track_record: ForecastTrackRecord | null;
  /** 'reference_class_fallback' on cold start (no trained model yet). */
  method?: string;
}

/** 404 when the trial is unknown to the forecaster. */
export function getTrialForecast(nct: string): Promise<TrialForecast> {
  return req<TrialForecast>(`/trials/${encodeURIComponent(nct)}/forecast`);
}

// ── Cross-registry presence (Slice 4.x) — GET /trials/{nct}/registries ───────
export interface TrialRegistryEntry {
  /** 'ctis' (EU) or 'ictrp' (WHO). */
  registry: string;
  registry_id: string;
  title: string | null;
  status: string | null;
  sponsor: string | null;
  url: string | null;
  fetched_at: string | null;
}

/** May be [] — plenty of US-only trials never surface in CTIS / WHO ICTRP. */
export function getTrialRegistries(nct: string): Promise<TrialRegistryEntry[]> {
  return req<TrialRegistryEntry[]>(`/trials/${encodeURIComponent(nct)}/registries`);
}
