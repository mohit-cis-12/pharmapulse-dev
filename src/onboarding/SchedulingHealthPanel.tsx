// Scheduling-health panel (P4-A8/F8 UI) — per-tier freshness + SLA breach at fan-out scale.
// Read-only; consumes /admin/scheduling/health.
import { useEffect, useState } from 'react';
import { Activity, AlertTriangle, CheckCircle2, Loader2, RefreshCw } from 'lucide-react';
import { schedulingHealth, type SchedulingHealth } from './api';

export default function SchedulingHealthPanel() {
  const [channel, setChannel] = useState<'publisher' | 'google'>('publisher');
  const [data, setData] = useState<SchedulingHealth | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const refresh = () => {
    setLoading(true);
    setError(null);
    schedulingHealth(channel)
      .then((d) => setData(d))
      .catch((e: unknown) => setError(e instanceof Error ? e.message : String(e)))
      .finally(() => setLoading(false));
  };

  useEffect(refresh, [channel]);

  return (
    <div className="p-4 space-y-4">
      <div className="flex items-center gap-2">
        <Activity className="w-5 h-5 text-slate-500" />
        <h2 className="text-lg font-semibold">Scheduling health</h2>
        <select
          value={channel}
          onChange={(e) => setChannel(e.target.value as 'publisher' | 'google')}
          className="ml-3 border rounded text-sm px-2 py-1"
        >
          <option value="publisher">publisher</option>
          <option value="google">google</option>
        </select>
        <button onClick={refresh} className="ml-auto inline-flex items-center gap-1 text-sm text-slate-600 hover:text-slate-900">
          {loading ? <Loader2 className="w-4 h-4 animate-spin" /> : <RefreshCw className="w-4 h-4" />} Refresh
        </button>
      </div>
      {error && <div className="rounded bg-red-50 text-red-700 text-sm px-3 py-2">{error}</div>}

      {data && (
        <>
          <div className={`inline-flex items-center gap-2 text-sm font-medium px-3 py-1.5 rounded ${data.healthy ? 'bg-emerald-50 text-emerald-700' : 'bg-amber-50 text-amber-800'}`}>
            {data.healthy ? <CheckCircle2 className="w-4 h-4" /> : <AlertTriangle className="w-4 h-4" />}
            {data.healthy ? 'All tiers within SLA' : 'One or more tiers breaching SLA'}
          </div>
          <table className="w-full text-sm border rounded overflow-hidden">
            <thead className="bg-slate-50 text-slate-600">
              <tr>
                <th className="text-left px-3 py-2">Tier</th>
                <th className="text-right px-3 py-2">Indications</th>
                <th className="text-right px-3 py-2">Due now</th>
                <th className="text-right px-3 py-2">Overdue</th>
                <th className="text-right px-3 py-2">SLA (h)</th>
                <th className="text-left px-3 py-2">Oldest fetch</th>
                <th className="text-left px-3 py-2">SLA</th>
              </tr>
            </thead>
            <tbody className="divide-y">
              {Object.entries(data.tiers).map(([tier, t]) => (
                <tr key={tier}>
                  <td className="px-3 py-2 font-medium">{tier}</td>
                  <td className="px-3 py-2 text-right">{t.indications}</td>
                  <td className="px-3 py-2 text-right">{t.due_now}</td>
                  <td className="px-3 py-2 text-right">{t.overdue}</td>
                  <td className="px-3 py-2 text-right">{t.sla_hours}</td>
                  <td className="px-3 py-2 text-slate-500">{t.oldest_fetch_at ?? '—'}</td>
                  <td className="px-3 py-2">
                    <span className={`text-xs px-2 py-0.5 rounded ${t.sla_breach ? 'bg-red-100 text-red-700' : 'bg-emerald-100 text-emerald-700'}`}>
                      {t.sla_breach ? 'breach' : 'ok'}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
    </div>
  );
}
