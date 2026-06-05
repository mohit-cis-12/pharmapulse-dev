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

import { getAuthToken, setAuthToken } from '../pipeline/api';
import { fetchMe, login as apiLogin, type Me } from './authApi';

interface AuthValue {
  user: Me | null;
  loading: boolean;
  isAdmin: boolean;
  can: (permission: string) => boolean;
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
    const onExpired = () => setUser(null);
    window.addEventListener('pharma-auth-expired', onExpired);
    return () => window.removeEventListener('pharma-auth-expired', onExpired);
  }, []);

  const login = useCallback(
    async (email: string, password: string) => {
      await apiLogin(email, password);
      setLoading(true);
      await refresh();
    },
    [refresh],
  );

  const logout = useCallback(() => {
    setAuthToken(null);
    setUser(null);
  }, []);

  const can = useCallback(
    (permission: string) =>
      !!user && (user.is_admin || user.permissions.includes(permission)),
    [user],
  );

  const value: AuthValue = {
    user,
    loading,
    isAdmin: !!user?.is_admin,
    can,
    login,
    logout,
    refresh,
  };

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}
