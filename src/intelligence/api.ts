// Tier-2 intelligence API client — landscape, catalysts, signals, synthesis.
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
  has_terminated: boolean;
  status_summary: string;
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
  last_synced: string | null;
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

// ── Matrix cell drill-down (P028-S010) — assets behind one Phase × MoA cell ────
export interface MatrixCellAsset {
  asset: string;
  sponsor: string | null;
  trial_count: number;
  statuses: string[];
  nct_ids: string[];
  nearest_readout: string | null;
}
export interface MatrixCellDetail {
  indication: string;
  moa_class: string;
  phase_rank: number;
  assets: MatrixCellAsset[];
  trial_count_total: number;
}
export function matrixCell(indication: string, moaClass: string, phaseRank: number, focus = 'competitive'): Promise<MatrixCellDetail> {
  const p = new URLSearchParams({ moa_class: moaClass, phase_rank: String(phaseRank), focus });
  if (indication && indication !== 'ALL') p.set('indication', indication);
  return req<MatrixCellDetail>(`/landscape/matrix/cell?${p.toString()}`);
}

// ── Whitespace / pipeline-gap vs My Assets (F86) ────────────────────────────────
export interface WhitespaceRow {
  moa_class: string;
  asset_count: number;
  my_present: boolean;
  max_phase_rank: number;
  assets: string[];
  bucket: 'you_compete' | 'crowded' | 'moderate' | 'whitespace';
}
export interface Whitespace {
  indication: string;
  my_assets: string[];
  rows: WhitespaceRow[];
  whitespace_count: number;
}
export function landscapeWhitespace(indication: string): Promise<Whitespace> {
  const p = new URLSearchParams();
  if (indication && indication !== 'ALL') p.set('indication', indication);
  return req<Whitespace>(`/landscape/whitespace?${p.toString()}`);
}

// ── Cross-asset comparison (F89) ────────────────────────────────────────────────
export interface CompareRow {
  asset: string;
  found: boolean;
  moa_class: string | null;
  lead_sponsor: string | null;
  max_phase: string;
  max_phase_rank?: number;
  trial_count: number;
  nearest_readout: string | null;
  corpus_mentions: number;
  indications: string[];
  is_recruiting?: boolean;
}
export function compareAssets(assets: string[], indication?: string): Promise<{ assets: CompareRow[] }> {
  const p = new URLSearchParams({ assets: assets.join(',') });
  if (indication && indication !== 'ALL') p.set('indication', indication);
  return req<{ assets: CompareRow[] }>(`/landscape/compare?${p.toString()}`);
}

// ── Trending mechanisms (F91) ───────────────────────────────────────────────────
export interface TrendingRow {
  moa_class: string;
  asset_count: number;
  total_trials: number;
  recent_trials: number;
  recent_share: number;
  emerging: boolean;
}
export interface Trending { indication: string; window_months: number; rows: TrendingRow[]; emerging_count: number; }
export function landscapeTrending(indication: string): Promise<Trending> {
  const p = new URLSearchParams();
  if (indication && indication !== 'ALL') p.set('indication', indication);
  return req<Trending>(`/landscape/trending?${p.toString()}`);
}

// ── KOL / investigator intelligence (F87) ───────────────────────────────────────
export interface Investigator {
  name: string;
  trial_count: number;
  affiliations: string[];
  indications: string[];
  roles: string[];
}
export function landscapeInvestigators(indication: string): Promise<{ indication: string; investigators: Investigator[] }> {
  const p = new URLSearchParams();
  if (indication && indication !== 'ALL') p.set('indication', indication);
  return req<{ indication: string; investigators: Investigator[] }>(`/landscape/investigators?${p.toString()}`);
}

// ── Catalysts (B2) ────────────────────────────────────────────────────────────
export type CatalystStatus = 'scheduled' | 'occurred' | 'cancelled' | 'slipped';

// P037/P042 impact scoring — who a catalyst hits and how hard. Optional on the
// wire (parallel backend build); render defensively until every item carries it.
export interface CatalystImpact {
  magnitude: number;
  severity_tier: 'high' | 'medium' | 'low';
  affected_assets: { asset: string; relation: string; weight: number }[];
  so_what: string;
}

export interface Catalyst {
  id: string;
  event_date: string;
  /** 'day' | 'month' | 'quarter' | 'half' | 'year' */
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
  // P032/S001 calendar contract (parallel backend build — render defensively
  // until the server ships them on every item).
  window_start: string | null;
  window_end: string | null;
  status: CatalystStatus;
  prev_event_date: string | null;
  /** P037/P042 — absent/null until the backend ships impact scoring. */
  impact?: CatalystImpact | null;
}

export interface CatalystListOpts {
  status?: CatalystStatus;
  /** Inclusive ISO date (YYYY-MM-DD) range bounds; older servers ignore them. */
  dateFrom?: string;
  dateTo?: string;
}

export function listCatalysts(
  indication: string,
  catalystType = 'all',
  daysAhead?: number,
  limit = 300,
  upcoming = true,
  opts: CatalystListOpts = {},
): Promise<Catalyst[]> {
  const p = new URLSearchParams({ upcoming: String(upcoming), limit: String(limit) });
  if (indication && indication !== 'ALL') p.set('indication', indication);
  if (catalystType && catalystType !== 'all') p.set('catalyst_type', catalystType);
  if (daysAhead) p.set('days_ahead', String(daysAhead));
  if (opts.status) p.set('status', opts.status);
  if (opts.dateFrom) p.set('from', opts.dateFrom);
  if (opts.dateTo) p.set('to', opts.dateTo);
  return req<Catalyst[]>(`/catalysts?${p.toString()}`);
}

export function refreshCatalysts(): Promise<{ ok: boolean; scanned: number; catalysts_added: number }> {
  return req('/catalysts/refresh', { method: 'POST' });
}

/** A tokenised, auth-header-free .ics URL a calendar app can subscribe to (A11). */
export function getCalendarSubscribeUrl(): Promise<{ url: string; token: string }> {
  return req<{ url: string; token: string }>('/catalysts/subscribe-url');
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

// ── Synthesis (A1/A2) — the grounded "So What?" brief ───────────────────────────
export interface SynthesisSource {
  n: number;
  title: string;
  url: string;
  article_id: string;
  feed_key: string | null;
  similarity: number;
}
export interface Synthesis {
  scope_type: string;
  scope_value: string;
  entity_type: string | null;
  days: number;
  my_assets: string[];
  scope_label: string;
  generated_at: string;
  markdown: string;
  sources: SynthesisSource[];
  model: string | null;
  article_count: number;
}

/** Synthesize a "So What?" brief for an indication (or any) scope. */
export function synthesizeIndication(indication: string, days = 30, myAssets: string[] = []): Promise<Synthesis> {
  return req<Synthesis>('/synthesis', {
    method: 'POST',
    body: JSON.stringify({
      scope_type: 'indication',
      scope_value: indication,
      days,
      my_assets: myAssets,
    }),
  });
}

// ── Therapy areas (B14) — configurable indication registry ──────────────────────
export interface TherapyArea {
  key: string;
  label: string;
  ct_gov_query: string | null;
  enabled: boolean;
  is_default: boolean;
  position: number;
}
export function listTherapyAreas(): Promise<TherapyArea[]> {
  return req<TherapyArea[]>('/therapy-areas');
}
export function createTherapyArea(body: { key: string; label?: string; ct_gov_query?: string }): Promise<TherapyArea> {
  return req<TherapyArea>('/therapy-areas', { method: 'POST', body: JSON.stringify(body) });
}
export function updateTherapyArea(key: string, body: { enabled?: boolean; label?: string; ct_gov_query?: string }): Promise<TherapyArea> {
  return req<TherapyArea>(`/therapy-areas/${encodeURIComponent(key)}`, { method: 'PATCH', body: JSON.stringify(body) });
}
export function deleteTherapyArea(key: string): Promise<{ ok: boolean }> {
  return req<{ ok: boolean }>(`/therapy-areas/${encodeURIComponent(key)}`, { method: 'DELETE' });
}

// ── Deals (A9) — M&A / licensing / partnership tracker ──────────────────────────
export interface Deal {
  id: string;
  date: string | null;
  deal_kind: string;
  headline: string | null;
  summary: string | null;
  companies: string[];
  products: string[];
  business_impact: string | null;
  competitive_implications: string | null;
  geography: string[];
  indications: string[];
  priority: string | null;
  url: string | null;
}
export function listDeals(indication: string, days = 365, limit = 100): Promise<Deal[]> {
  const p = new URLSearchParams({ days: String(days), limit: String(limit) });
  if (indication && indication !== 'ALL') p.set('indication', indication);
  return req<Deal[]>(`/deals?${p.toString()}`);
}

// ── Graph memory (knowledge graph) — the temporal graph behind foresight ───────
export interface GraphNode {
  id: string;
  node_type: string;
  key: string;
  label: string;
  meta: Record<string, unknown>;
}
export interface GraphEdge {
  id: string;
  src_id: string;
  dst_id: string;
  rel_type: string;
  weight: number;
  t_event: string | null;
  meta: Record<string, unknown>;
}
export interface GraphStats {
  node_count: number;
  edge_count: number;
  nodes_by_type: Record<string, number>;
  edges_by_type: Record<string, number>;
  last_built: string | null;
}
export interface GraphNeighborhood {
  center: GraphNode | null;
  nodes: GraphNode[];
  edges: GraphEdge[];
}

export function graphStats(): Promise<GraphStats> {
  return req<GraphStats>('/graph/stats');
}
export function graphSearch(q: string, limit = 20): Promise<{ q: string; results: GraphNode[] }> {
  return req<{ q: string; results: GraphNode[] }>(`/graph/search?q=${encodeURIComponent(q)}&limit=${limit}`);
}
export function graphEntity(opts: {
  type?: string; key?: string; label?: string; hops?: number; asOf?: string;
}): Promise<GraphNeighborhood> {
  const p = new URLSearchParams();
  if (opts.type) p.set('type', opts.type);
  if (opts.key) p.set('key', opts.key);
  if (opts.label) p.set('label', opts.label);
  p.set('hops', String(opts.hops ?? 2));
  if (opts.asOf) p.set('as_of', opts.asOf);
  return req<GraphNeighborhood>(`/graph/entity?${p.toString()}`);
}
export function graphRebuild(): Promise<{ ok: boolean; nodes: number; edges: number }> {
  return req('/graph/rebuild', { method: 'POST' });
}

// ── Forecast base-rate priors (P1) — the transparent reference class ────────────
export interface ReferenceClass {
  reference_class: {
    phase_rank: number; phase_label: string; indication: string;
    ta_area: string; moa_class: string | null; biomarker: boolean;
  };
  next_transition: { label: string | null; p: number | null; citation: string };
  loa_from_phase: { p: number; citation: string };
  ta_benchmark: {
    area: string; loa_phase1_overall: number; ta_multiplier: number;
    loa_phase1_ta: number; note: string | null; citation: string;
  };
  biomarker_uplift: { applied: boolean; multiplier: number; citation: string };
  adjusted_estimate: { p: number; basis: string };
  observed_in_coverage: {
    n_trials: number; terminated: number; terminated_rate: number | null;
    recruiting: number; completion_slips: number; note: string | null;
  };
}
export function getPriors(opts: { phase: number; indication?: string; moa?: string; biomarker?: boolean }): Promise<ReferenceClass> {
  const p = new URLSearchParams({ phase: String(opts.phase) });
  if (opts.indication && opts.indication !== 'ALL') p.set('indication', opts.indication);
  if (opts.moa) p.set('moa', opts.moa);
  if (opts.biomarker) p.set('biomarker', 'true');
  return req<ReferenceClass>(`/forecast/priors?${p.toString()}`);
}
export interface PriorRow {
  prior_key: string; kind: string; label: string; p: number;
  phase_rank: number | null; scope: string | null; n: number | null;
  source: string; citation: string | null;
}
export function getPriorsTable(): Promise<{ priors: PriorRow[] }> {
  return req<{ priors: PriorRow[] }>('/forecast/priors/table');
}

// ── Prediction (P2) — the grounded, calibrated forecast ─────────────────────────
export interface ForecastDriver { factor: string; direction: '+' | '-'; evidence: number[]; note: string; }
export interface ForecastResult {
  subject: {
    found: boolean; type: string; value: string; asset: string;
    indication: string | null; phase_label: string | null; moa_class: string | null;
    sponsor: string | null; nct_id: string | null; trial_count: number;
  };
  question: string;
  insufficient_signal: boolean;
  grounded: boolean;
  probability: number | null;
  llm_probability?: number | null;
  model_probability?: number | null;
  base_rate: { p: number; basis: string; citation: string } | null;
  confidence?: string;
  confidence_interval?: { lo: number; hi: number; width: number; n_eff: number; drivers: string[] } | null;
  class_readthrough?: {
    moa_class: string | null; indication: string | null; siblings: string[];
    advanced: string[]; terminated: string[]; class_success_rate: number | null;
    direction: string; note: string;
  } | null;
  horizon?: string;
  drivers: ForecastDriver[];
  analogs: string[];
  leading_indicators: string[];
  what_would_change_my_mind?: string | null;
  so_what: string | null;
  rationale: string | null;
  graph_context?: string | null;
  biology?: {
    source: string; disease: string; efo_id: string; association_count: number | null;
    top_targets: { symbol: string; score: number }[]; url: string;
  } | null;
  sources: SynthesisSource[];
  model: string | null;
  note?: string;
}
export function predictOutcome(body: {
  subject_type: string; subject_value: string; question?: string;
  my_assets?: string[]; days?: number; biomarker?: boolean;
}): Promise<ForecastResult> {
  return req<ForecastResult>('/predict', { method: 'POST', body: JSON.stringify(body) });
}
export function entityForecast(entityType: string, name: string, days = 120): Promise<ForecastResult> {
  return req<ForecastResult>(`/forecast/entity/${encodeURIComponent(entityType)}/${encodeURIComponent(name)}?days=${days}`);
}

// ── Track record (P4) — the self-scoring calibration loop ───────────────────────
export interface ReliabilityBin { bin: string; n: number; mean_predicted: number; observed_rate: number; }
export interface TrackRecord {
  resolved: number; pending: number; total: number;
  brier: number | null; baseline_brier: number | null; skill: number | null;
  calibration_gap?: number | null; calibration_error?: number | null; mean_predicted?: number | null;
  base_outcome_rate: number | null;
  reliability: ReliabilityBin[];
  outcome_definition?: string;
  note?: string;
}
export function getTrackRecord(): Promise<TrackRecord> {
  return req<TrackRecord>('/forecast/track-record');
}
export function runBacktest(): Promise<{ ok: boolean; created: number }> {
  return req('/forecast/backtest', { method: 'POST' });
}
export function runResolve(): Promise<{ ok: boolean; checked: number; resolved: number }> {
  return req('/forecast/resolve', { method: 'POST' });
}

// ── Trained outcome model (P3) ──────────────────────────────────────────────────
export interface ModelInfo { trained: boolean; n_train?: number; train_brier?: number; train_acc?: number; pos_rate?: number; }
export function getModelInfo(): Promise<ModelInfo> { return req<ModelInfo>('/forecast/model'); }
export function trainModel(): Promise<{ ok: boolean; trained: boolean; n_train?: number; train_brier?: number; train_acc?: number; reason?: string }> {
  return req('/forecast/train', { method: 'POST' });
}

// ── Foresight agent + scenario simulator (P5) ───────────────────────────────────
export interface ForesightAnswer {
  intent: string;
  answer: string;
  forecast?: ForecastResult;
  scenario?: ScenarioResult;
  sources: SynthesisSource[];
  model: string | null;
  route?: { intent: string; subject: string; subject_type: string; event: string };
}
export interface ScenarioResult {
  asset: string; event: string; my_assets: string[];
  markdown: string; competitors?: string[]; sources: SynthesisSource[]; model: string | null; grounded: boolean;
}
export function foresightAsk(question: string, myAssets: string[] = []): Promise<ForesightAnswer> {
  return req<ForesightAnswer>('/foresight/ask', { method: 'POST', body: JSON.stringify({ question, my_assets: myAssets }) });
}
export function foresightScenario(asset: string, event: string, myAssets: string[] = []): Promise<ScenarioResult> {
  return req<ScenarioResult>('/foresight/scenario', { method: 'POST', body: JSON.stringify({ asset, event, my_assets: myAssets }) });
}

// ── Position watch + ahead-of-time alerting (T3) ────────────────────────────────
export interface Threat {
  competitor: string | null; asset: string | null; catalyst: string; type: string;
  event_date: string; days_out: number; impact: number; indication: string | null;
  nct_id: string | null; url: string | null;
}
export interface Position {
  asset: string; indication: string | null; moa_class: string | null; found: boolean;
  rank: number | null; total: number; ahead_of: string[]; behind: string[]; threats: Threat[];
}
export function foresightPosition(asset: string): Promise<Position> {
  return req<Position>(`/foresight/position/${encodeURIComponent(asset)}`);
}
export function foresightThreats(): Promise<{ my_assets: string[]; threats: Record<string, Threat[]> }> {
  return req('/foresight/threats');
}
export function foresightScan(assets: string[] = []): Promise<{ emitted: number; assets: string[]; note?: string }> {
  return req('/foresight/threats/scan', { method: 'POST', body: JSON.stringify({ assets }) });
}

// ── Position watch (P037/P042) — rival catalysts threatening My Assets ──────────
export interface PositionWatchThreat {
  my_asset: string;
  rival_asset: string;
  catalyst: {
    id: string;
    title: string;
    catalyst_type: string;
    event_date: string;
    date_precision: string;
    window_start: string | null;
    window_end: string | null;
    nct_id: string | null;
    indication: string | null;
  };
  days_until: number;
  threat_score: number;
  rationale: string;
}
export interface PositionWatch {
  my_assets: string[];
  threats: PositionWatchThreat[];
  generated_at: string;
}
export function positionWatch(days = 90): Promise<PositionWatch> {
  return req<PositionWatch>(`/position-watch?days=${days}`);
}

// ── Curated event-history + analyst-in-the-loop (T4, the moat) ──────────────────
export interface CuratedEvent {
  id: string; event_date: string | null; event_type: string; company: string | null;
  asset: string | null; indication: string | null; title: string; magnitude: string | null;
  so_what: string | null; source_kind: string | null; url: string | null;
  validation_status: string; validated_at: string | null; validation_note: string | null;
}
export function listEvents(indication: string, validation?: string): Promise<{ count: number; events: CuratedEvent[] }> {
  const p = new URLSearchParams();
  if (indication && indication !== 'ALL') p.set('indication', indication);
  if (validation) p.set('validation', validation);
  return req(`/events?${p.toString()}`);
}
export function buildEvents(indication: string): Promise<{ ok: boolean; created: number }> {
  const p = new URLSearchParams();
  if (indication && indication !== 'ALL') p.set('indication', indication);
  return req(`/events/build?${p.toString()}`, { method: 'POST' });
}
export function validateEvent(id: string, action: string, note?: string): Promise<{ ok: boolean; validation_status?: string }> {
  return req(`/events/${id}/validate`, { method: 'POST', body: JSON.stringify({ action, note }) });
}
export interface PendingPrediction { id: string; subject_value: string; question: string; probability: number | null; horizon: string | null; created_at: string | null; }
export function pendingPredictions(): Promise<{ predictions: PendingPrediction[] }> {
  return req('/forecast/predictions/pending');
}
export function resolvePrediction(id: string, outcome: number): Promise<{ ok: boolean; brier?: number }> {
  return req(`/forecast/predictions/${id}/resolve?outcome=${outcome}`, { method: 'POST' });
}

// ── My Assets (A5) — the user's own programs synthesis writes implications for ──
export function getMyAssets(): Promise<{ assets: string[] }> {
  return req<{ assets: string[] }>('/me/assets');
}
export function setMyAssets(assets: string[]): Promise<{ assets: string[] }> {
  return req<{ assets: string[] }>('/me/assets', {
    method: 'PUT',
    body: JSON.stringify({ assets }),
  });
}

/** Synthesize a "So What?" brief for one competitor entity. */
export function synthesizeEntity(
  entityType: string,
  name: string,
  days = 30,
  myAssets: string[] = [],
): Promise<Synthesis> {
  return req<Synthesis>('/synthesis', {
    method: 'POST',
    body: JSON.stringify({
      scope_type: 'entity',
      scope_value: name,
      entity_type: entityType,
      days,
      my_assets: myAssets,
    }),
  });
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
