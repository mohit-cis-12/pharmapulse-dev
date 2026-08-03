// Admin-only API client — user & permission management (/admin/*).
import { authHeaders, fetchWithRetry, getApiBase, notifyAuthExpired } from '../pipeline/api';

export interface AdminUser {
  id: string;
  email: string;
  name: string | null;
  role: string;
  is_admin: boolean;
  permissions: string[];
  is_active: boolean;
  created_at: string | null;
  /** Feeds granted to this member. EMPTY means every feed (restriction is opt-in). */
  indications?: string[];
}

export interface UserIndications {
  /** True when this account sees every feed — an admin, or a member with no grants. */
  unrestricted: boolean;
  indications: string[];
  /** Every enabled feed key, straight from the live registry. */
  available: string[];
}

export interface PermissionInfo {
  key: string;
  label: string;
  /** 'permission' = an edit/config capability; 'section' = a top-nav view.* visibility toggle. */
  kind: 'permission' | 'section';
}

export interface CreateUserPayload {
  email: string;
  password: string;
  name?: string;
  role: 'admin' | 'member';
  permissions: string[];
}

export interface UpdateUserPayload {
  name?: string;
  role?: 'admin' | 'member';
  permissions?: string[];
  is_active?: boolean;
  password?: string;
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

export interface AuditItem {
  id: string;
  user_email: string | null;
  action: string;
  target: string | null;
  detail: string | null;
  created_at: string | null;
}
export const getAuditLog = (limit = 100) => req<AuditItem[]>(`/admin/audit-log?limit=${limit}`);

export const listPermissions = () => req<PermissionInfo[]>('/admin/permissions');
export const listUsers = () => req<AdminUser[]>('/admin/users');
export const createUser = (body: CreateUserPayload) =>
  req<AdminUser>('/admin/users', { method: 'POST', body: JSON.stringify(body) });
export const updateUser = (id: string, body: UpdateUserPayload) =>
  req<AdminUser>(`/admin/users/${id}`, { method: 'PATCH', body: JSON.stringify(body) });
export const deleteUser = (id: string) =>
  req<void>(`/admin/users/${id}`, { method: 'DELETE' });

/** Every enabled feed key — the options in the feed-access picker. */
export const listFeeds = () => req<string[]>('/admin/feeds');

/** Which feeds a member may read. */
export const getUserIndications = (id: string) =>
  req<UserIndications>(`/admin/users/${id}/indications`);

/** Replace a member's feed grants. An empty array restores unrestricted access. */
export const setUserIndications = (id: string, indications: string[]) =>
  req<UserIndications>(`/admin/users/${id}/indications`, {
    method: 'PUT',
    body: JSON.stringify({ indications }),
  });
