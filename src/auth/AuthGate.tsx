// Decides what to render based on auth state: a spinner while resolving the
// session, the login screen when signed out, otherwise the app.
import { Loader2 } from 'lucide-react';
import { type ReactNode } from 'react';

import { useAuth } from './AuthContext';
import { LoginScreen } from './LoginScreen';

export function AuthGate({ children }: { children: ReactNode }) {
  const { user, loading } = useAuth();

  if (loading) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-slate-50">
        <Loader2 className="w-6 h-6 animate-spin text-brand" />
      </div>
    );
  }

  if (!user) return <LoginScreen />;

  return <>{children}</>;
}
