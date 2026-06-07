// Workflows API client — configurable automations (v1: scheduled digests).
import { authHeaders, fetchWithRetry, getApiBase, notifyAuthExpired } from '../pipeline/api';

export interface WorkflowScope {
  indications: string[];
  min_priority: string; // any | low | medium | high
  event_types: string[];
  window_hours: number;
  watchlist?: boolean; // restrict to the owner's followed entities
}

export interface WorkflowDelivery {
  email_recipients: string[];
  slack: boolean;
  mode: string; // review | auto_send
}

export interface Workflow {
  id: string;
  name: string;
  enabled: boolean;
  trigger_type: string;
  frequency: string; // daily | weekly
  day_of_week: number | null; // 0=Mon..6=Sun
  hour: number;
  minute: number;
  scope: WorkflowScope;
  action: string;
  delivery: WorkflowDelivery;
  last_run_at: string | null;
  created_at: string | null;
}

export interface WorkflowRun {
  id: string;
  workflow_id: string;
  run_at: string | null;
  status: string; // ok | empty | error
  item_count: number;
  alert_id: string | null;
  detail: string | null;
}

export interface WorkflowInput {
  name: string;
  enabled: boolean;
  trigger_type: string; // schedule | event
  frequency: string;
  day_of_week: number | null;
  hour: number;
  minute: number;
  action?: string; // digest | intel_digest
  scope: WorkflowScope;
  delivery: WorkflowDelivery;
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
  if (res.status === 204) return undefined as T;
  return res.json() as Promise<T>;
}

export const listWorkflows = () => req<Workflow[]>('/workflows');
export const createWorkflow = (body: WorkflowInput) =>
  req<Workflow>('/workflows', { method: 'POST', body: JSON.stringify(body) });
export const updateWorkflow = (id: string, body: Partial<WorkflowInput>) =>
  req<Workflow>(`/workflows/${id}`, { method: 'PATCH', body: JSON.stringify(body) });
export const deleteWorkflow = (id: string) =>
  req<{ ok: boolean }>(`/workflows/${id}`, { method: 'DELETE' });
export const runWorkflow = (id: string) =>
  req<WorkflowRun>(`/workflows/${id}/run`, { method: 'POST' });
export const listRuns = (id: string) => req<WorkflowRun[]>(`/workflows/${id}/runs`);
