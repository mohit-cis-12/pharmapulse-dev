// Final-Alert Debrief API client.
//
// Paste a shipped alert → analyze() proposes per-entity intel → the user edits
// and approves → save() persists it. Saved intel surfaces on entity pages and
// is fed back into future alert / battlecard / summary generation.
import { authHeaders, fetchWithRetry, getApiBase, notifyAuthExpired } from '../pipeline/api';

export interface FactItem {
  fact: string;
  category: string;
}

export interface EntityProposal {
  entity_type: string;
  entity_value: string; // canonical
  name: string; // as written in the alert
  facts: FactItem[];
}

export interface AnalyzeResult {
  entities: EntityProposal[];
  entity_count: number;
  fact_count: number;
}

export interface SaveResult {
  saved: number;
}

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetchWithRetry(`${getApiBase()}${path}`, {
      ...init,
      headers: authHeaders(init?.headers),
    });
  } catch {
    throw new Error('Cannot reach the server.');
  }
  if (res.status === 401) notifyAuthExpired();
  if (!res.ok) {
    let msg = `${res.status} ${res.statusText}`;
    try {
      const body = await res.json();
      if (typeof body?.detail === 'string') msg = body.detail;
    } catch {
      /* non-JSON */
    }
    throw new Error(msg);
  }
  return res.json() as Promise<T>;
}

export function analyzeDebrief(text: string): Promise<AnalyzeResult> {
  return req<AnalyzeResult>('/debrief/analyze', {
    method: 'POST',
    body: JSON.stringify({ text }),
  });
}

export function saveDebrief(
  items: EntityProposal[],
  source_label: string | null,
): Promise<SaveResult> {
  return req<SaveResult>('/debrief/save', {
    method: 'POST',
    body: JSON.stringify({ items, source_label }),
  });
}
