// Entity-resolution review API client (P068-S011) — the admin queue for
// ambiguous entity matches plus the on-demand resolver (/resolution/*).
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

export type ResolutionEntityType = 'company' | 'asset' | 'trial' | 'person';
export type ResolutionAction = 'merge' | 'new' | 'skip';

export interface ResolutionCandidate {
  canonical_id: string;
  name: string;
  /** Match score — fraction (0–1) or percent, depending on server version. */
  score: number;
}

export interface ResolutionQueueItem {
  id: string;
  mention: string;
  entity_type: string;
  context: string | null;
  candidates: ResolutionCandidate[];
  status: string;
  created_at: string | null;
}

export interface ResolveResult {
  entity_id: string;
  confidence: number;
  method: string;
}

export function listResolutionQueue(status = 'pending'): Promise<ResolutionQueueItem[]> {
  return req<ResolutionQueueItem[]>(`/resolution/queue?status=${encodeURIComponent(status)}`);
}

export function decideResolution(
  id: string,
  action: ResolutionAction,
  canonicalId?: string,
): Promise<{ ok: boolean }> {
  return req<{ ok: boolean }>(`/resolution/queue/${encodeURIComponent(id)}/decide`, {
    method: 'POST',
    body: JSON.stringify(canonicalId ? { action, canonical_id: canonicalId } : { action }),
  });
}

export function resolveEntity(mention: string, entityType: ResolutionEntityType): Promise<ResolveResult> {
  return req<ResolveResult>('/resolution/resolve', {
    method: 'POST',
    body: JSON.stringify({ mention, entity_type: entityType }),
  });
}
