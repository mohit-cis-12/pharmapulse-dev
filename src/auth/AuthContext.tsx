// App-wide authentication state + RBAC helper.
//
// Wrap the app in <AuthProvider>. Components call useAuth() to read the current
// user and gate UI with can('permission.key'). Admins implicitly pass can().
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useState,
  type ReactNode,
} from 'react';

import { invalidateFeedKeys } from '../hooks/useFeedKeys';
import { getAuthToken, setAuthToken } from '../pipeline/api';
import { fetchMe, login as apiLogin, type Me } from './authApi';

interface AuthValue {
  user: Me | null;
  loading: boolean;
  isAdmin: boolean;
  can: (permission: string) => boolean;
  /**
   * True if the member's section-visibility list restricts them at all.
   * No longer used for gating — every section, Console included, now has its own
   * `view.*` key, so `canViewSection` answers directly. Kept on the contract because
   * "is this account restricted at all" is still a useful thing to surface.
   */
  isRestricted: boolean;
  /** Whether the user may see a given top-nav section (e.g. 'news', 'summarize'). */
  canViewSection: (section: string) => boolean;
  /** Feeds this user may read, or null for every feed (admin / ungranted member). */
  visibleIndications: string[] | null;
  /** Whether the user may read a given feed (e.g. 'BC_HRP'). */
  canViewFeed: (key: string) => boolean;
  /** True if the user's feed access is narrowed to a specific set. */
  isFeedRestricted: boolean;
  login: (email: string, password: string) => Promise<void>;
  logout: () => void;
  refresh: () => Promise<void>;
}

const AuthContext = createContext<AuthValue | null>(null);

export function useAuth(): AuthValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth must be used within <AuthProvider>');
  return ctx;
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<Me | null>(null);
  const [loading, setLoading] = useState(true);

  const refresh = useCallback(async () => {
    if (!getAuthToken()) {
      setUser(null);
      setLoading(false);
      return;
    }
    try {
      setUser(await fetchMe());
    } catch {
      setUser(null);
      setAuthToken(null);
    } finally {
      setLoading(false);
    }
  }, []);

  // Initial load + react to a 401 from anywhere (token expired/revoked).
  useEffect(() => {
    void refresh();
  }, [refresh]);

  useEffect(() => {
    const onExpired = () => {
      setUser(null);
      invalidateFeedKeys();
    };
    window.addEventListener('pharma-auth-expired', onExpired);
    return () => window.removeEventListener('pharma-auth-expired', onExpired);
  }, []);

  // The feed-key cache is module-level and survives a sign-out, because signing out is a
  // React state change, not a page load. Without clearing it, signing in as a second user
  // in the same tab serves them the FIRST user's feed list from cache and never refetches
  // — /therapy-areas is entitlement-scoped, so the cache is the only thing that leaks.
  // Cleared on every identity change: sign-in, sign-out, and token expiry.
  const login = useCallback(
    async (email: string, password: string) => {
      invalidateFeedKeys();
      await apiLogin(email, password);
      setLoading(true);
      await refresh();
    },
    [refresh],
  );

  const logout = useCallback(() => {
    setAuthToken(null);
    setUser(null);
    invalidateFeedKeys();
  }, []);

  const can = useCallback(
    (permission: string) =>
      !!user && (user.is_admin || user.permissions.includes(permission)),
    [user],
  );

  // Section visibility (view.* keys). A member with NO view.* key sees every
  // section (full-access default); once any are set, only the listed sections
  // are visible. Admins always see all sections.
  const canViewSection = useCallback(
    (section: string) => {
      if (!user) return false;
      if (user.is_admin) return true;
      const viewKeys = user.permissions.filter((p) => p.startsWith('view.'));
      if (viewKeys.length === 0) return true;
      return viewKeys.includes(`view.${section}`);
    },
    [user],
  );

  const isRestricted =
    !!user && !user.is_admin && user.permissions.some((p) => p.startsWith('view.'));

  // Feed access. The backend is the enforcement point — these helpers only stop the UI
  // from offering a feed the API would 404 anyway. `null` (or a backend too old to send
  // the field) means unrestricted, matching visible_indications' ALL sentinel.
  const visibleIndications =
    !user || user.is_admin ? null : (user.visible_indications ?? null);

  const canViewFeed = useCallback(
    (key: string) => {
      if (!user) return false;
      if (user.is_admin) return true;
      const allowed = user.visible_indications;
      if (allowed == null) return true;
      return allowed.includes((key || '').toUpperCase());
    },
    [user],
  );

  const value: AuthValue = {
    user,
    loading,
    isAdmin: !!user?.is_admin,
    can,
    isRestricted,
    canViewSection,
    visibleIndications,
    canViewFeed,
    isFeedRestricted: visibleIndications !== null,
    login,
    logout,
    refresh,
  };

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}
