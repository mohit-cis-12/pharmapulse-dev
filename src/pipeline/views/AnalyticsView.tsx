// Analytics — ingest trends, distributions and top entities.
import { useEffect, useState } from 'react';
import { FileText, Sparkles, Copy, Percent } from 'lucide-react';
import { api, type AnalyticsOverview } from '../api';
import {
  StatCard, SectionCard, Spinner, ErrorBanner, EmptyState, fmtNumber,
} from '../components';

export function AnalyticsView() {
  const [data, setData] = useState<AnalyticsOverview | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [days, setDays] = useState(30);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError(null);
    api.analytics(days)
      .then((d) => active && setData(d))
      .catch((e) => active && setError(e instanceof Error ? e.message : 'Failed to load'))
      .finally(() => active && setLoading(false));
    return () => { active = false; };
  }, [days]);

  return (
    <div className="space-y-6">
      <div className="flex items-end justify-between gap-4">
        <div>
          <h2 className="text-2xl font-bold text-slate-800 tracking-tight">Analytics</h2>
          <p className="text-sm text-slate-400 mt-1">
            Ingest trends, coverage distribution and the most-tracked entities.
          </p>
        </div>
        <select
          value={days}
          onChange={(e) => setDays(Number(e.target.value))}
          className="text-sm border border-slate-200 rounded-lg px-3 py-2 bg-white outline-none focus:border-pharma-accent"
        >
          <option value={7}>Last 7 days</option>
          <option value={30}>Last 30 days</option>
          <option value={90}>Last 90 days</option>
        </select>
      </div>

      {error && <ErrorBanner message={error} />}
      {loading && <Spinner label="Loading analytics…" />}

      {data && !loading && (
        <>
          {/* KPI row */}
          <div className="grid grid-cols-2 lg:grid-cols-5 gap-4">
            <StatCard
              label="Total Articles" value={fmtNumber(data.total_articles)}
              sub={`last ${days}d`}
              icon={<FileText className="w-4 h-4" />} tone="blue"
            />
            <StatCard
              label="Enriched" value={fmtNumber(data.enriched_articles)}
              sub={`last ${days}d`}
              icon={<Sparkles className="w-4 h-4" />} tone="violet"
            />
            <StatCard
              label="Duplicates Collapsed" value={fmtNumber(data.duplicate_articles)}
              sub={`last ${days}d`}
              icon={<Copy className="w-4 h-4" />} tone="slate"
            />
            <StatCard
              label="Ingest Pass Rate"
              value={`${Math.round(data.relevance_rate * 100)}%`}
              sub="passed the ingest gate"
              icon={<Percent className="w-4 h-4" />} tone="slate"
            />
            <StatCard
              label="On-Topic Rate"
              value={`${Math.round(data.on_topic_rate * 100)}%`}
              sub="on-topic for their feed"
              icon={<Percent className="w-4 h-4" />} tone="green"
            />
          </div>

          {/* Daily ingest trend */}
          <SectionCard
            title="Daily Ingest"
            subtitle={`Articles scraped per day — last ${data.range_days} days`}
          >
            <div className="p-6">
              {data.daily_ingest.length === 0 ? (
                <EmptyState title="No ingest in this window" />
              ) : (
                <TrendChart points={data.daily_ingest} />
              )}
            </div>
          </SectionCard>

          {/* Distributions — all charts draw from the one categorical palette
              (--chart-1..6) instead of ad-hoc per-chart hex colors. */}
          <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
            <SectionCard title="By Feed">
              <div className="p-5"><BarList data={data.by_feed} tone="var(--color-chart-2)" /></div>
            </SectionCard>
            <SectionCard title="By Priority">
              <div className="p-5"><BarList data={data.by_priority} tone="var(--color-chart-4)" /></div>
            </SectionCard>
            <SectionCard title="By Event Type">
              <div className="p-5"><BarList data={data.by_event_type} tone="var(--color-chart-1)" /></div>
            </SectionCard>
          </div>

          {/* Top entities */}
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <SectionCard title="Top Companies" subtitle="By article mentions (normalized)">
              <div className="p-5">
                <EntityList items={data.top_companies} />
              </div>
            </SectionCard>
            <SectionCard title="Top Molecules" subtitle="By article mentions (normalized)">
              <div className="p-5">
                <EntityList items={data.top_molecules} />
              </div>
            </SectionCard>
          </div>
        </>
      )}
    </div>
  );
}

function TrendChart({ points }: { points: { date: string; count: number }[] }) {
  const max = Math.max(1, ...points.map((p) => p.count));
  return (
    <div className="flex items-end gap-1 h-40">
      {points.map((p) => (
        <div key={p.date} className="flex-1 flex flex-col items-center gap-1 group min-w-0">
          <div className="w-full flex items-end justify-center h-full">
            <div
              className="w-full max-w-[28px] rounded-t transition-opacity opacity-80 group-hover:opacity-100"
              style={{ height: `${(p.count / max) * 100}%`, background: 'var(--color-chart-1)' }}
              title={`${p.date}: ${p.count}`}
            />
          </div>
          <span className="text-[9px] text-slate-400 tabular-nums truncate w-full text-center">
            {p.date.slice(5)}
          </span>
        </div>
      ))}
    </div>
  );
}

function BarList({ data, tone }: { data: Record<string, number>; tone: string }) {
  const entries = Object.entries(data).sort((a, b) => b[1] - a[1]);
  if (entries.length === 0) {
    return <p className="text-xs text-slate-400">No data.</p>;
  }
  const max = Math.max(1, ...entries.map(([, v]) => v));
  return (
    <div className="space-y-2">
      {entries.map(([label, value]) => (
        <div key={label}>
          <div className="flex justify-between text-[12px] mb-0.5">
            <span className="text-slate-600 font-medium capitalize truncate">
              {label.replace(/_/g, ' ')}
            </span>
            <span className="text-slate-400 tabular-nums">{value}</span>
          </div>
          <div className="h-2 bg-slate-100 rounded-full overflow-hidden">
            <div
              className="h-full rounded-full"
              style={{ width: `${(value / max) * 100}%`, background: tone }}
            />
          </div>
        </div>
      ))}
    </div>
  );
}

function EntityList({ items }: { items: { name: string; count: number }[] }) {
  if (items.length === 0) {
    return <p className="text-xs text-slate-400">No entities yet.</p>;
  }
  const max = Math.max(1, ...items.map((i) => i.count));
  return (
    <div className="space-y-2.5">
      {items.map((it, idx) => (
        <div key={it.name} className="flex items-center gap-3">
          <span className="text-[11px] font-bold text-slate-300 w-5 tabular-nums">
            {idx + 1}
          </span>
          <div className="flex-1 min-w-0">
            <div className="flex justify-between text-[13px] mb-0.5">
              <span className="text-slate-700 font-medium truncate">{it.name}</span>
              <span className="text-slate-400 tabular-nums">{it.count}</span>
            </div>
            <div className="h-1.5 bg-slate-100 rounded-full overflow-hidden">
              <div
                className="h-full bg-pharma-accent rounded-full"
                style={{ width: `${(it.count / max) * 100}%` }}
              />
            </div>
          </div>
        </div>
      ))}
    </div>
  );
}
