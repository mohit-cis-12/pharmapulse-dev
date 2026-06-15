// Onboarding + config-template + scheduling API client (P5 Wizard / P3-A7 admin / P4-A8 health).
// Typed wrappers over the FastAPI endpoints built in the scaling plan.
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
  if (res.status === 204) return undefined as unknown as T;
  return res.json() as Promise<T>;
}

// ── Config templates (P3-A7/A8) ────────────────────────────────────────────────
export interface TemplateItem {
  class_key: string;
  parent_class_key: string | null;
  label: string;
  version: number;
  is_default: boolean;
  feed_count: number;
  child_count: number;
}
export interface TemplateDetail extends TemplateItem {
  payload: Record<string, unknown>;
  chain: string[];
  merged_payload: Record<string, unknown>;
}
export interface TemplateDiffKind { changed: boolean; parent: unknown; effective: unknown; }
export interface TemplateDiff {
  class_key: string;
  parent_class_key: string | null;
  kinds: Record<string, TemplateDiffKind>;
}

export const listTemplates = () => req<TemplateItem[]>('/config-templates');
export const getTemplate = (key: string) => req<TemplateDetail>(`/config-templates/${encodeURIComponent(key)}`);
export const templateDiff = (key: string) => req<TemplateDiff>(`/config-templates/${encodeURIComponent(key)}/diff`);
export const effectiveConfig = (feedKey: string) =>
  req<Record<string, unknown>>(`/config-templates/effective/${encodeURIComponent(feedKey)}`);

// ── Scheduling health (P4-A8/F8) ───────────────────────────────────────────────
export interface TierHealth {
  indications: number;
  due_now: number;
  overdue: number;
  oldest_fetch_at: string | null;
  sla_hours: number;
  sla_breach: boolean;
}
export interface SchedulingHealth {
  channel: string;
  healthy: boolean;
  tiers: Record<string, TierHealth>;
}
export const schedulingHealth = (channel = 'publisher') =>
  req<SchedulingHealth>(`/admin/scheduling/health?channel=${encodeURIComponent(channel)}`);

// ── Onboarding state machine + activate (P5-C3/C4/C5) ───────────────────────────
export interface OnboardingStatus { key: string; onboarding_status: string; valid_next: string[]; }
export const onboardingStatus = (key: string) =>
  req<OnboardingStatus>(`/therapy-areas/${encodeURIComponent(key)}/onboarding`);
export const activateIndication = (key: string, ctGovQuery?: string) =>
  req<{ key: string; onboarding_status: string; backfill_enqueued: boolean }>(
    `/therapy-areas/${encodeURIComponent(key)}/activate`,
    { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ct_gov_query: ctGovQuery ?? null }) });
export const rollbackIndication = (key: string) =>
  req<{ key: string; onboarding_status: string }>(
    `/therapy-areas/${encodeURIComponent(key)}/rollback`, { method: 'POST' });

// ── Generated config drafts (P5-B1/B2/B4/B5) ────────────────────────────────────
export interface ConfigDraft {
  id: string;
  indication_key: string;
  kind: string;
  payload: unknown;
  status: string;
  confidence: number | null;
  provenance: string | null;
}
const post = <T>(path: string, body?: unknown) =>
  req<T>(path, body === undefined ? { method: 'POST' }
    : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });

export const generateCompetitionGroups = (key: string) =>
  post<{ draft_id: string; kind: string; groups: unknown[] }>(
    `/therapy-areas/${encodeURIComponent(key)}/drafts/competition-groups`);
export const generateCtGovQuery = (key: string) =>
  post<{ draft_id: string; kind: string; query: string }>(
    `/therapy-areas/${encodeURIComponent(key)}/drafts/ct-gov-query`);
export const generateAiDrafts = (key: string, mondoTerm?: string) =>
  post<{ drafted: Record<string, number>; draft_ids: Record<string, string> }>(
    `/therapy-areas/${encodeURIComponent(key)}/drafts/ai`, { mondo_term: mondoTerm ?? null });
export const listDrafts = (key: string, status?: string) =>
  req<ConfigDraft[]>(`/therapy-areas/${encodeURIComponent(key)}/drafts${status ? `?status=${status}` : ''}`);
export const approveDraft = (key: string, draftId: string) =>
  post<{ id: string; kind: string; promoted: number; status: string }>(
    `/therapy-areas/${encodeURIComponent(key)}/drafts/${draftId}/approve`);
export const rejectDraft = (key: string, draftId: string) =>
  post<{ id: string; status: string }>(
    `/therapy-areas/${encodeURIComponent(key)}/drafts/${draftId}/reject`);

// ── Registry create (P5-C1, wizard step 1) ──────────────────────────────────────
export interface TherapyAreaLite {
  key: string;
  label: string;
  onboarding_status?: string | null;
  enabled?: boolean;
}
export const createTherapyArea = (key: string, label: string) =>
  post<TherapyAreaLite>('/therapy-areas', { key, label, enabled: false });
