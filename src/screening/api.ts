// Screening-engine API client (P017/P019) — schema-driven entity screening.
// One generic contract: fetch the filter schema for an entity type, then run
// composable AND-filters with server-side sort/pagination/facets.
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

// ── Schema ────────────────────────────────────────────────────────────────────
export type FieldType = 'string' | 'number' | 'date' | 'enum' | 'ordinal';

export interface ScreenField {
  name: string;
  label: string;
  type: FieldType;
  ops: string[];
  values: string[] | null;
  sortable: boolean;
  facetable: boolean;
  default_visible: boolean;
}

export interface ScreenSchema {
  entity_type: string;
  fields: ScreenField[];
}

// ── Screen request / result ───────────────────────────────────────────────────
export interface Predicate {
  field: string;
  op: string;
  value: unknown;
}

export interface FilterGroup {
  op: 'and';
  children: Predicate[];
}

export interface SortSpec {
  field: string;
  dir: 'asc' | 'desc';
}

export interface ScreenRequest {
  entity_type: string;
  filter: FilterGroup | null;
  sort: SortSpec[];
  limit: number;
  offset: number;
  facets: string[];
}

export interface FacetBucket {
  value: string;
  count: number;
}

/** One result row — field set is schema-driven, so values are loosely typed. */
// eslint-disable-next-line @typescript-eslint/no-explicit-any
export type ScreenRow = Record<string, any>;

export interface ScreenResult {
  entity_type: string;
  total: number;
  limit: number;
  offset: number;
  rows: ScreenRow[];
  facets: Record<string, FacetBucket[]>;
}

export function screenSchema(entityType: string): Promise<ScreenSchema> {
  return req<ScreenSchema>(`/screen/schema/${encodeURIComponent(entityType)}`);
}

export function runScreen(request: ScreenRequest): Promise<ScreenResult> {
  return req<ScreenResult>('/screen', { method: 'POST', body: JSON.stringify(request) });
}

// ── PQL (Slice 4.4) — POST /pql {q} ──────────────────────────────────────────
// The compiler may emit nested groups, so the compiled filter tree is wider
// than the flat AND-of-predicates FilterGroup the screener UI edits.
export interface PqlGroup {
  op: string;
  children: (Predicate | PqlGroup)[];
}

export interface PqlCompiledRequest {
  entity_type: string;
  filter: PqlGroup | null;
  sort: SortSpec[] | null;
  limit: number;
  offset: number;
}

export interface PqlResponse {
  request: PqlCompiledRequest;
  result: ScreenResult;
}

/** Compile + execute a PQL query. Rejects with the 422 `detail` on a bad query. */
export function compilePql(q: string): Promise<PqlResponse> {
  return req<PqlResponse>('/pql', { method: 'POST', body: JSON.stringify({ q }) });
}

/** Flatten a compiled PQL filter into screener seed predicates — top-level AND
 *  children only; nested groups can't be edited as chips so they're dropped
 *  (with a console.warn) rather than silently mis-applied. */
export function pqlTopLevelPredicates(filter: PqlGroup | null): Predicate[] {
  if (!filter) return [];
  const preds: Predicate[] = [];
  for (const child of filter.children) {
    if ('field' in child) preds.push(child);
    else console.warn('[pql] nested filter group ignored — screener chips are a flat AND:', child);
  }
  return preds;
}
