// Auth API client — login + current-user lookup against the pharma_ci backend.
// Reuses the shared base-URL + token helpers from the pipeline client.
import { authHeaders, fetchWithRetry, getApiBase, setAuthToken } from '../pipeline/api';

export interface Me {
  id: string;
  email: string;
  name: string | null;
  role: string;
  is_admin: boolean;
  permissions: string[];
  /**
   * Feeds this account may read. `null` means every feed — an admin, or a member
   * with no grants. Older backends omit the field, so treat `undefined` as `null`.
   */
  visible_indications?: string[] | null;
}

async function detail(res: Response, fallback: string): Promise<string> {
  try {
    const body = await res.json();
    if (typeof body?.detail === 'string') return body.detail;
  } catch {
    /* non-JSON body */
  }
  return fallback;
}

/** Exchange email+password for a session token (stored for later requests). */
export async function login(email: string, password: string): Promise<void> {
  let res: Response;
  try {
    res = await fetch(`${getApiBase()}/auth/login`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email, password }),
    });
  } catch {
    throw new Error('Cannot reach the server. Is the backend running?');
  }
  if (!res.ok) {
    throw new Error(await detail(res, 'Login failed.'));
  }
  const data = await res.json();
  setAuthToken(data.access_token);
}

/** Return the authenticated user, or throw if the token is missing/invalid. */
export async function fetchMe(): Promise<Me> {
  const res = await fetchWithRetry(`${getApiBase()}/me`, { headers: authHeaders() });
  if (!res.ok) throw new Error(await detail(res, 'Not authenticated.'));
  return res.json();
}
