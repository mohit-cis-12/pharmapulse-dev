// Alert-rules API client (P039) — admin panel CRUD for alert rules with
// conditions, preview-before-enable, and the sweep/flush-digest ops endpoints.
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

export type AlertSource = 'trial_change' | 'monitor_hit' | 'catalyst_slip';
export type AlertUrgency = 'immediate' | 'digest';

export interface AlertConditions {
  min_materiality?: number | null;
  terminal_only?: boolean | null;
  indications?: string[] | null;
  fields?: string[] | null;
}

export interface AlertRule {
  id: string;
  /** null = built-in System rule (cannot be deleted, only disabled). */
  owner_user_id: string | null;
  name: string;
  source: AlertSource;
  conditions: AlertConditions;
  urgency: AlertUrgency;
  enabled: boolean;
  last_swept_at: string | null;
  created_at: string | null;
}

export interface AlertRulePatch {
  enabled?: boolean;
  conditions?: AlertConditions;
  urgency?: AlertUrgency;
  name?: string;
}

export interface AlertPreview {
  count: number;
  sample: string[];
}

export interface SweepResult {
  rules: number;
  candidates: number;
  fired_immediate: number;
  queued_digest: number;
}

export interface FlushDigestResult {
  digests_created: number;
  items: number;
}

export function listAlertRules(): Promise<AlertRule[]> {
  return req<AlertRule[]>('/alert-rules');
}

export function createAlertRule(body: {
  name: string;
  source: AlertSource;
  conditions: AlertConditions;
  urgency: AlertUrgency;
}): Promise<AlertRule> {
  return req<AlertRule>('/alert-rules', { method: 'POST', body: JSON.stringify(body) });
}

export function updateAlertRule(id: string, patch: AlertRulePatch): Promise<AlertRule> {
  return req<AlertRule>(`/alert-rules/${encodeURIComponent(id)}`, {
    method: 'PATCH',
    body: JSON.stringify(patch),
  });
}

export function deleteAlertRule(id: string): Promise<{ ok: boolean }> {
  return req<{ ok: boolean }>(`/alert-rules/${encodeURIComponent(id)}`, { method: 'DELETE' });
}

/** Dry-run a rule (works pre-save): how often it would have fired recently. */
export function previewAlertRule(
  source: AlertSource,
  conditions: AlertConditions,
  days = 30,
): Promise<AlertPreview> {
  return req<AlertPreview>('/alert-rules/preview', {
    method: 'POST',
    body: JSON.stringify({ source, conditions, days }),
  });
}

export function sweepAlertRules(): Promise<SweepResult> {
  return req<SweepResult>('/alert-rules/sweep', { method: 'POST' });
}

export function flushAlertDigest(): Promise<FlushDigestResult> {
  return req<FlushDigestResult>('/alert-rules/flush-digest', { method: 'POST' });
}
