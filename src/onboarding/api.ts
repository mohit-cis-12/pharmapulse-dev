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
// Re-run the landscape sync + trial-membership backfill for a LIVE indication NOW (e.g. after editing
// its CT.gov query) instead of waiting for the next scheduled cadence. Idempotent; a failure leaves it live.
export const resyncIndication = (key: string) =>
  req<{ key: string; onboarding_status: string; resync_enqueued: boolean }>(
    `/therapy-areas/${encodeURIComponent(key)}/resync`, { method: 'POST' });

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

// ── Registry MANAGEMENT (full-lifecycle UI control: list / edit / lifecycle / ontology) ─────────────
export interface IndicationItem {
  key: string;
  label: string;
  ct_gov_query: string | null;
  enabled: boolean;
  is_default: boolean;
  position: number;
  activity_tier: string | null;
  onboarding_status: string | null;
  status: string | null;            // active | deprecated
  config_template_key: string | null;
  ontology_term_id: string | null;
  parent_key: string | null;
}
export interface IndicationPatch {
  label?: string;
  ct_gov_query?: string | null;
  enabled?: boolean;
  activity_tier?: string;
  status?: string;                  // 'active' | 'deprecated'
  onboarding_status?: string;
  config_template_key?: string | null;
  ontology_term_id?: string | null;
}
const patch = <T>(path: string, body: unknown) =>
  req<T>(path, { method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });

export const listIndications = (opts: { q?: string; tier?: string; onboarding_status?: string } = {}) => {
  const p = new URLSearchParams();
  if (opts.q) p.set('q', opts.q);
  if (opts.tier) p.set('tier', opts.tier);
  if (opts.onboarding_status) p.set('onboarding_status', opts.onboarding_status);
  p.set('limit', '1000');
  return req<IndicationItem[]>(`/therapy-areas?${p.toString()}`);
};
export const updateIndication = (key: string, body: IndicationPatch) =>
  patch<IndicationItem>(`/therapy-areas/${encodeURIComponent(key)}`, body);
export const mergeIndication = (key: string, into: string) =>
  post<IndicationItem>(`/therapy-areas/${encodeURIComponent(key)}/merge`, { into });
export const deleteIndication = (key: string) =>
  req<void>(`/therapy-areas/${encodeURIComponent(key)}`, { method: 'DELETE' });
// Complete-feed purge: delete the indication AND all its data (every plane/config/history). Requires
// the key as confirmation. Irreversible — unlike deleteIndication (drafts only).
export const purgeIndication = (key: string, confirm: string) =>
  req<{ ok: boolean; purged: Record<string, number>; total: number }>(
    `/therapy-areas/${encodeURIComponent(key)}/purge?confirm=${encodeURIComponent(confirm)}`,
    { method: 'DELETE' });

// ── Alert recipients per indication (who receives its alerts; RECIPIENTS_FROM_ASSIGNMENTS) ────────────
export interface RecipientItem { user_id: string; email: string; channel: string | null; }
export const listRecipients = (key: string) =>
  req<RecipientItem[]>(`/therapy-areas/${encodeURIComponent(key)}/recipients`);
export const addRecipient = (key: string, email: string, channel: string) =>
  post<RecipientItem>(`/therapy-areas/${encodeURIComponent(key)}/recipients`, { email, channel });
export const removeRecipient = (key: string, userId: string) =>
  req<{ ok: boolean }>(`/therapy-areas/${encodeURIComponent(key)}/recipients/${encodeURIComponent(userId)}`,
    { method: 'DELETE' });

// ── Ontology term search (for the MONDO bind picker) ────────────────────────────
export interface OntologyTermLite { term_id: string; canonical_label: string; dimension: string; }
export const searchOntologyTerms = (q: string) =>
  req<OntologyTermLite[]>(`/ontology/terms?dimension=indication&q=${encodeURIComponent(q)}&limit=20`);

// ── Feature flags (scaling-plan engine switches; runtime override, UI-controlled) ────────────────────
export interface FeatureFlag {
  key: string;
  label: string;
  group: string;
  description: string;
  restart_required: boolean;
  enabled: boolean;
  env_default: boolean;
  source: 'override' | 'env';
  updated_by: string | null;
  updated_at: string | null;
}
export const listFeatureFlags = () => req<FeatureFlag[]>('/admin/feature-flags');
export const setFeatureFlag = (key: string, enabled: boolean) =>
  patch<FeatureFlag[]>(`/admin/feature-flags/${encodeURIComponent(key)}`, { enabled });
export const clearFeatureFlag = (key: string) =>
  req<FeatureFlag[]>(`/admin/feature-flags/${encodeURIComponent(key)}`, { method: 'DELETE' });
