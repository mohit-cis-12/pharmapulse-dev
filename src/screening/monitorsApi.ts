// Saved screens + monitors API client (slice 3.1 — P022 saved screens,
// P038 monitor builder). A saved screen is a named, re-runnable filter; a
// monitor is a screen run on a cadence that alerts on entries/exits/changes.
import { authHeaders, fetchWithRetry, getApiBase, notifyAuthExpired } from '../pipeline/api';
import type { FilterGroup, SortSpec } from './api';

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

// ── Saved screens (P022) ──────────────────────────────────────────────────────
export interface SavedScreen {
  id: string;
  name: string;
  entity_type: string;
  filter: FilterGroup | null;
  sort?: SortSpec[] | null;
  columns?: string[] | null;
  created_at?: string | null;
}

export function createScreen(body: {
  name: string;
  entity_type: string;
  filter: FilterGroup | null;
  sort?: SortSpec[];
  columns?: string[];
}): Promise<SavedScreen> {
  return req<SavedScreen>('/screens', { method: 'POST', body: JSON.stringify(body) });
}

export function listScreens(entityType?: string): Promise<SavedScreen[]> {
  const p = new URLSearchParams();
  if (entityType) p.set('entity_type', entityType);
  const qs = p.toString();
  return req<SavedScreen[]>(`/screens${qs ? `?${qs}` : ''}`);
}

export function deleteScreen(id: string): Promise<{ ok: boolean }> {
  return req<{ ok: boolean }>(`/screens/${encodeURIComponent(id)}`, { method: 'DELETE' });
}

// ── Monitors (P038) ───────────────────────────────────────────────────────────
export type MonitorCadence = 'hourly' | '6h' | 'daily';
export type MonitorStatus = 'active' | 'paused';
export type MonitorEventKind = 'added' | 'removed' | 'field_change';

export interface MonitorEvent {
  id: string;
  run_at: string;
  kind: MonitorEventKind;
  entity_key: string;
  detail: string | null;
}

export interface Monitor {
  id: string;
  name: string;
  entity_type: string;
  cadence: MonitorCadence;
  status: MonitorStatus;
  last_run_at: string | null;
  /** Baseline of the most recent run — null until the first run lands. */
  last_state: { run_at: string; total: number } | null;
  recent_events: MonitorEvent[];
  screen_id?: string | null;
  filter?: FilterGroup | null;
  channels?: string[];
}

export interface MonitorRunResult {
  added: string[];
  removed: string[];
  field_changes: { key: string; field: string; old: unknown; new: unknown }[];
  total: number;
}

export function createMonitor(body: {
  name: string;
  screen_id?: string;
  entity_type?: string;
  filter?: FilterGroup | null;
  cadence: MonitorCadence;
  channels: string[];
}): Promise<Monitor> {
  return req<Monitor>('/monitors', { method: 'POST', body: JSON.stringify(body) });
}

export function listMonitors(): Promise<Monitor[]> {
  return req<Monitor[]>('/monitors');
}

export function runMonitorNow(id: string): Promise<MonitorRunResult> {
  return req<MonitorRunResult>(`/monitors/${encodeURIComponent(id)}/run-now`, { method: 'POST' });
}

export function pauseMonitor(id: string): Promise<{ ok?: boolean; status?: MonitorStatus }> {
  return req(`/monitors/${encodeURIComponent(id)}/pause`, { method: 'POST' });
}

export function resumeMonitor(id: string): Promise<{ ok?: boolean; status?: MonitorStatus }> {
  return req(`/monitors/${encodeURIComponent(id)}/resume`, { method: 'POST' });
}

export function deleteMonitor(id: string): Promise<{ ok: boolean }> {
  return req<{ ok: boolean }>(`/monitors/${encodeURIComponent(id)}`, { method: 'DELETE' });
}
