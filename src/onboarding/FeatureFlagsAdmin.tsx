// Feature-flags control panel — toggle the scaling-plan engine switches from the UI (no .env, no
// deploy). Each flag is a runtime DB override that falls back to the env default; the accessor is
// read at request/task runtime, so a toggle takes effect within seconds. Flags marked "restart" are
// read at process/beat startup and need a worker/beat restart to take full effect. Consumes
// /admin/feature-flags. Admin-only.
import { useEffect, useMemo, useState } from 'react';
import { AlertTriangle, Loader2, RefreshCw, RotateCcw, ToggleLeft } from 'lucide-react';
import {
  listFeatureFlags, setFeatureFlag, clearFeatureFlag, type FeatureFlag,
} from './api';

function Switch({ on, busy, onClick }: { on: boolean; busy: boolean; onClick: () => void }) {
  return (
    <button
      onClick={onClick}
      disabled={busy}
      role="switch"
      aria-checked={on}
      className={`relative inline-flex h-6 w-11 shrink-0 items-center rounded-full transition-colors disabled:opacity-50 ${on ? 'bg-brand' : 'bg-slate-300'}`}
    >
      <span className={`inline-block h-4 w-4 transform rounded-full bg-white transition-transform ${on ? 'translate-x-6' : 'translate-x-1'}`} />
    </button>
  );
}

export default function FeatureFlagsAdmin() {
  const [flags, setFlags] = useState<FeatureFlag[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busyKey, setBusyKey] = useState<string | null>(null);

  const refresh = () => {
    setLoading(true); setError(null);
    listFeatureFlags()
      .then(setFlags)
      .catch((e: unknown) => setError(e instanceof Error ? e.message : String(e)))
      .finally(() => setLoading(false));
  };
  useEffect(refresh, []);

  const groups = useMemo(() => {
    const m = new Map<string, FeatureFlag[]>();
    for (const f of flags) { (m.get(f.group) ?? m.set(f.group, []).get(f.group)!).push(f); }
    return [...m.entries()];
  }, [flags]);

  const run = async (key: string, fn: () => Promise<FeatureFlag[]>) => {
    setBusyKey(key); setError(null);
    try { setFlags(await fn()); }
    catch (e: unknown) { setError(e instanceof Error ? e.message : String(e)); }
    finally { setBusyKey(null); }
  };

  return (
    <div className="bg-white border border-slate-200 rounded-lg shadow-sm">
      <div className="p-4 space-y-4">
        <div className="flex items-center gap-2">
          <ToggleLeft className="w-5 h-5 text-slate-500" />
          <h2 className="text-lg font-semibold">Feature flags</h2>
          <button onClick={refresh} className="ml-auto inline-flex items-center gap-1 text-sm text-slate-600 hover:text-slate-900">
            {loading ? <Loader2 className="w-4 h-4 animate-spin" /> : <RefreshCw className="w-4 h-4" />} Refresh
          </button>
        </div>
        {error && <div className="rounded bg-red-50 text-red-700 text-sm px-3 py-2">{error}</div>}
        <p className="text-xs text-slate-500">
          The scaling-plan engine switches. Toggling sets a runtime override (no deploy) that takes
          effect within seconds; a <b>restart</b> badge means the worker/beat must be restarted to take
          full effect. Most are scale-features — flip them on as you grow past a handful of indications.
        </p>

        {groups.map(([group, items]) => (
          <div key={group} className="border rounded">
            <div className="px-3 py-1.5 bg-slate-50 text-xs font-semibold uppercase text-slate-500 border-b">{group}</div>
            <div className="divide-y">
              {items.map((f) => (
                <div key={f.key} className="px-3 py-2.5 flex items-start gap-3">
                  <Switch on={f.enabled} busy={busyKey === f.key}
                    onClick={() => run(f.key, () => setFeatureFlag(f.key, !f.enabled))} />
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-2 flex-wrap">
                      <span className="text-sm font-medium text-slate-900">{f.label}</span>
                      {f.restart_required && (
                        <span className="inline-flex items-center gap-0.5 text-[10px] uppercase font-bold text-amber-700 bg-amber-100 px-1.5 py-0.5 rounded">
                          <AlertTriangle className="w-3 h-3" /> restart
                        </span>
                      )}
                      {f.source === 'override' && (
                        <span className="text-[10px] uppercase font-bold text-blue-700 bg-blue-100 px-1.5 py-0.5 rounded">override</span>
                      )}
                    </div>
                    <p className="text-xs text-slate-500 mt-0.5">{f.description}</p>
                  </div>
                  {f.source === 'override' && (
                    <button disabled={busyKey === f.key} onClick={() => run(f.key, () => clearFeatureFlag(f.key))}
                      title={`revert to env default (${f.env_default ? 'on' : 'off'})`}
                      className="inline-flex items-center gap-1 text-xs text-slate-400 hover:text-slate-700 shrink-0">
                      <RotateCcw className="w-3.5 h-3.5" /> default
                    </button>
                  )}
                </div>
              ))}
            </div>
          </div>
        ))}
        {!loading && flags.length === 0 && (
          <div className="text-sm text-slate-500">No feature flags exposed.</div>
        )}
      </div>
    </div>
  );
}
