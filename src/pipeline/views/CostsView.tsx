// LLM Costs — token usage + estimated spend, by model and by day.
// Reads /analytics/costs (aggregates article enrichment + alert generation).
import { useEffect, useState } from 'react';
import { DollarSign, Cpu, Hash, RefreshCw } from 'lucide-react';
import { api, type CostsResponse } from '../api';
import {
  EmptyState, ErrorBanner, SectionCard, Spinner, StatCard, fmtNumber,
} from '../components';

const WINDOWS = [7, 30, 90];

export function CostsView() {
  const [days, setDays] = useState(30);
  const [data, setData] = useState<CostsResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = async (d: number) => {
    setLoading(true);
    try {
      setData(await api.getCosts(d));
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to load costs');
    } finally {
      setLoading(false);
    }
  };
  useEffect(() => { void load(days); }, [days]);

  const maxDay = data ? Math.max(1, ...data.by_day.map((d) => d.tokens)) : 1;

  return (
    <div className="flex flex-col gap-6">
      <div className="flex items-center justify-between">
        <div>
          <h2 className="text-lg font-bold text-slate-800">LLM Costs</h2>
          <p className="text-xs text-slate-400">Token usage + estimated spend across enrichment & alert generation. Estimates only.</p>
        </div>
        <div className="flex items-center gap-2">
          <div className="flex items-center gap-1 bg-white border border-slate-200 rounded-lg p-1">
            {WINDOWS.map((w) => (
              <button key={w} onClick={() => setDays(w)}
                className={`px-2.5 py-1 rounded-md text-xs font-semibold ${days === w ? 'bg-pharma-accent text-white' : 'text-slate-500 hover:text-pharma-accent'}`}>
                {w}d
              </button>
            ))}
          </div>
          <button onClick={() => void load(days)} className="p-2 rounded-md border border-slate-200 text-slate-500 hover:bg-slate-50">
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
          </button>
        </div>
      </div>

      {error && <ErrorBanner message={error} />}
      {loading && !data && <Spinner label="Loading costs…" />}

      {data && (
        <>
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
            <StatCard label={`Est. spend (${data.range_days}d)`} value={`$${data.totals.est_cost_usd.toFixed(2)}`} icon={<DollarSign className="w-4 h-4" />} tone="emerald" />
            <StatCard label="Total tokens" value={fmtNumber(data.totals.tokens)} icon={<Hash className="w-4 h-4" />} tone="sky" />
            <StatCard label="LLM calls" value={fmtNumber(data.totals.calls)} icon={<Cpu className="w-4 h-4" />} tone="violet" />
          </div>

          <SectionCard title="By model" subtitle="Estimated blended pricing per 1M tokens">
            {data.by_model.length === 0 ? (
              <EmptyState title="No token usage recorded in this window." hint="Costs appear once articles are enriched or alerts are generated." />
            ) : (
              <table className="w-full text-sm">
                <thead>
                  <tr className="text-[11px] uppercase tracking-wider text-slate-400 font-bold">
                    <th className="text-left py-2">Model</th>
                    <th className="text-right py-2">Calls</th>
                    <th className="text-right py-2">Tokens</th>
                    <th className="text-right py-2">Est. cost</th>
                  </tr>
                </thead>
                <tbody>
                  {data.by_model.map((m) => (
                    <tr key={m.model} className="border-t border-slate-100">
                      <td className="py-2 font-medium text-slate-700">{m.model}</td>
                      <td className="py-2 text-right tabular-nums text-slate-600">{fmtNumber(m.calls)}</td>
                      <td className="py-2 text-right tabular-nums text-slate-600">{fmtNumber(m.tokens)}</td>
                      <td className="py-2 text-right tabular-nums font-semibold text-slate-800">${m.est_cost_usd.toFixed(2)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </SectionCard>

          <SectionCard title="Tokens per day">
            {data.by_day.length === 0 ? (
              <EmptyState title="No daily usage in this window." />
            ) : (
              <div className="flex items-end gap-1 h-40">
                {data.by_day.map((d) => (
                  <div key={d.day} className="flex-1 flex flex-col items-center justify-end group relative">
                    <div
                      className="w-full bg-pharma-accent/70 hover:bg-pharma-accent rounded-t transition-colors"
                      style={{ height: `${Math.max(2, (d.tokens / maxDay) * 100)}%` }}
                    />
                    <div className="absolute -top-9 hidden group-hover:block bg-slate-800 text-white text-[10px] rounded px-1.5 py-1 whitespace-nowrap z-10">
                      {d.day}: {fmtNumber(d.tokens)} tok · ${d.est_cost_usd.toFixed(2)}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </SectionCard>
        </>
      )}
    </div>
  );
}
