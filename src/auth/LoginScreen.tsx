// Full-screen sign-in shown when no valid session exists.
import { useState, type FormEvent } from 'react';
import { Loader2 } from 'lucide-react';

import { useAuth } from './AuthContext';
import logoUrl from '../assets/logo.jpg';

export function LoginScreen() {
  const { login } = useAuth();
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const onSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      await login(email.trim(), password);
    } catch (err) {
      setError((err as Error).message || 'Login failed.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="min-h-screen flex items-center justify-center bg-slate-50 px-4">
      <div className="w-full max-w-sm">
        <div className="flex items-center justify-center mb-8">
          <img src={logoUrl} alt="CI Scientists" className="h-16 w-auto" />
        </div>

        <form
          onSubmit={onSubmit}
          className="bg-white border border-slate-200 rounded-xl shadow-sm p-6 space-y-4"
        >
          <div>
            <h1 className="text-base font-bold text-slate-800">Sign in</h1>
            <p className="text-xs text-slate-400 mt-0.5">
              Use the account your admin set up for you.
            </p>
          </div>

          {error && (
            <div className="text-xs text-red-600 bg-red-50 border border-red-200 rounded-md px-3 py-2">
              {error}
            </div>
          )}

          <div>
            <label className="block text-[11px] font-bold uppercase tracking-wider text-slate-500 mb-1">
              Email
            </label>
            <input
              type="email"
              autoFocus
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              className="w-full p-2.5 text-sm border border-slate-200 rounded-md outline-none focus:ring-2 focus:ring-brand-100 focus:border-brand"
              placeholder="you@example.com"
            />
          </div>

          <div>
            <label className="block text-[11px] font-bold uppercase tracking-wider text-slate-500 mb-1">
              Password
            </label>
            <input
              type="password"
              required
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              className="w-full p-2.5 text-sm border border-slate-200 rounded-md outline-none focus:ring-2 focus:ring-brand-100 focus:border-brand"
              placeholder="••••••••"
            />
          </div>

          <button
            type="submit"
            disabled={busy}
            className="w-full bg-brand text-white py-2.5 rounded-md text-sm font-bold flex items-center justify-center gap-2 hover:bg-brand-dark transition-colors disabled:opacity-60"
          >
            {busy && <Loader2 className="w-4 h-4 animate-spin" />}
            {busy ? 'Signing in…' : 'Sign in'}
          </button>
        </form>

        <p className="text-center text-[11px] text-slate-400 mt-4">
          CI Scientists · authorized users only
        </p>
      </div>
    </div>
  );
}
