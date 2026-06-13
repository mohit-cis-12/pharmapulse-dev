// Pipeline landing screen — funnel, 24h activity and fleet health.
import { useCallback, useEffect, useState } from 'react';
import {
  Activity, Bell, Filter, Globe, RefreshCw, Server,
} from 'lucide-react';
import { api, DashboardStats, HealthResponse } from '../api';
import {
  EmptyState, ErrorBanner, SectionCard, Spinner, StatCard, StatusBadge,
  fmtNumber,
} from '../components';

interface FunnelRow {
  label: string;
  value: number;
  tone: string;
}

export function DashboardView() {
  const [stats, setStats] = useState<DashboardStats | null>(null);
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [s, h] = await Promise.all([
        api.dashboardStats(),
        api.health().catch(() => null),
      ]);
      setStats(s);
      setHealth(h);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to load dashboard');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  if (loading && !stats) return <Spinner label="Loading pipeline stats…" />;
  if (error && !stats) return <ErrorBanner message={error} />;
  if (!stats) return <EmptyState title="No data" />;

  const f = stats.funnel;
  const funnel: FunnelRow[] = [
    { label: 'Raw documents ingested', value: f.raw_documents_ingested, tone: 'var(--color-chart-1)' },
    { label: 'Articles created', value: f.articles_total, tone: 'var(--color-chart-2)' },
    { label: 'On-topic (subject match)', value: f.on_topic, tone: 'var(--color-chart-3)' },
    { label: 'AI enriched', value: f.enriched, tone: 'var(--color-chart-6)' },
    { label: 'Alerts generated', value: f.alerts_generated, tone: 'var(--color-chart-4)' },
  ];
  const funnelMax = Math.max(...funnel.map((r) => r.value), 1);

  return (
    <div className="flex flex-col gap-6">
      {/* Header row */}
      <div className="flex items-center justify-between">
        <div>
          <h2 className="text-xl font-bold text-slate-800 tracking-tight">
            Pipeline Overview
          </h2>
          <p className="text-sm text-slate-400">
            Distributed crawl → 3-stage filter → AI enrichment → human review
          </p>
        </div>
        <button
          onClick={load}
          className="flex items-center gap-2 px-3 py-2 text-xs font-semibold rounded-lg border border-slate-200 text-slate-600 hover:bg-white"
        >
          <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
          Refresh
        </button>
      </div>

      {/* Backend health */}
      <div className="flex flex-wrap items-center gap-3 p-4 bg-white border border-slate-200 rounded-xl shadow-sm">
        <Server className="w-4 h-4 text-slate-400" />
        <span className="text-xs font-bold uppercase tracking-wider text-slate-500">
          Backend
        </span>
        {health ? (
          <>
            <HealthPill label="API" ok value={health.status} />
            <HealthPill label="Postgres" ok={health.db === 'connected'} value={health.db} />
            <HealthPill label="Redis" ok={health.redis === 'connected'} value={health.redis} />
            <HealthPill label="S3 / MinIO" ok={health.s3 === 'connected'} value={health.s3} />
          </>
        ) : (
          <span className="text-xs text-red-600 font-semibold">unreachable</span>
        )}
      </div>

      {/* KPI cards */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        <StatCard
          label="Active sources"
          value={fmtNumber(stats.sources.active)}
          sub={`${fmtNumber(stats.sources.total)} total monitored`}
          icon={<Globe className="w-4 h-4" />}
          tone="green"
        />
        <StatCard
          label="Articles · 24h"
          value={fmtNumber(stats.last_24h.articles)}
          sub={`${fmtNumber(stats.last_24h.raw_documents)} raw docs ingested`}
          icon={<Activity className="w-4 h-4" />}
          tone="cyan"
        />
        <StatCard
          label="Review queue"
          value={fmtNumber(stats.review_queue_depth)}
          sub="alerts awaiting sign-off"
          icon={<Bell className="w-4 h-4" />}
          tone="amber"
        />
        <StatCard
          label="Alerts · 24h"
          value={fmtNumber(stats.last_24h.alerts)}
          sub={`${fmtNumber(stats.funnel.alerts_generated)} all-time`}
          icon={<Filter className="w-4 h-4" />}
          tone="violet"
        />
      </div>

      {/* Funnel */}
      <SectionCard
        title="Ingestion Funnel"
        subtitle="Topical feeds enter pre-filtered: raw → articles → on-topic → enriched → alerts"
      >
        <div className="p-6 flex flex-col gap-3">
          {funnel.map((row, i) => {
            const prev = i > 0 ? funnel[i - 1].value : 0;
            // Stage-over-stage retention — the drop at each gate is the story.
            const drop = i > 0 && prev > 0 ? Math.round((1 - row.value / prev) * 100) : null;
            return (
              <div key={row.label} className="flex items-center gap-4">
                <span className="w-56 shrink-0 text-meta font-medium text-slate-600">
                  {row.label}
                </span>
                <div className="flex-1 h-6 bg-slate-100 rounded overflow-hidden">
                  <div
                    className="h-full rounded transition-all"
                    style={{ width: `${Math.max((row.value / funnelMax) * 100, row.value > 0 ? 2 : 0)}%`, background: row.tone }}
                  />
                </div>
                <span className="w-12 text-right text-micro font-semibold tabular-nums text-slate-400">
                  {drop != null ? `−${drop}%` : ''}
                </span>
                <span className="w-16 text-right text-body font-bold text-slate-700 tabular-nums">
                  {fmtNumber(row.value)}
                </span>
              </div>
            );
          })}
          {f.raw_documents_ingested === 0 && (
            <p className="text-xs text-slate-400 mt-2">
              No documents ingested yet — start the Celery crawl workers to populate the funnel.
            </p>
          )}
        </div>
      </SectionCard>

      {/* Breakdown grid */}
      <div className="grid lg:grid-cols-2 gap-6">
        <SectionCard title="Source Fleet Health">
          <div className="p-6 grid grid-cols-2 gap-3">
            <MiniStat label="Active" value={stats.sources.active} />
            <MiniStat label="Paused" value={stats.sources.paused} />
            <MiniStat label="Degraded" value={stats.sources.degraded} />
            <MiniStat label="Failed" value={stats.sources.failed} />
            <MiniStat label="Failed · 24h" value={stats.sources.failed_last_24h} />
            <MiniStat label="Total" value={stats.sources.total} />
          </div>
        </SectionCard>

        <SectionCard title="Articles by Status">
          <div className="p-6 flex flex-col gap-2">
            {Object.keys(stats.articles_by_status).length === 0 ? (
              <p className="text-xs text-slate-400">No articles processed yet.</p>
            ) : (
              Object.entries(stats.articles_by_status).map(([k, v]) => (
                <div key={k} className="flex items-center justify-between">
                  <StatusBadge value={k} />
                  <span className="text-sm font-bold text-slate-700 tabular-nums">
                    {fmtNumber(v)}
                  </span>
                </div>
              ))
            )}
          </div>
        </SectionCard>
      </div>
    </div>
  );
}

function HealthPill({ label, ok, value }: { label: string; ok: boolean; value: string }) {
  return (
    <span className="inline-flex items-center gap-1.5 text-xs">
      <span className={`w-2 h-2 rounded-full ${ok ? 'bg-emerald-500' : 'bg-red-500'}`} />
      <span className="font-semibold text-slate-600">{label}</span>
      <span className="text-slate-400">{value}</span>
    </span>
  );
}

function MiniStat({ label, value }: { label: string; value: number }) {
  return (
    <div className="flex flex-col p-3 bg-slate-50 rounded-lg border border-slate-100">
      <span className="text-[11px] uppercase tracking-wider text-slate-400 font-bold">
        {label}
      </span>
      <span className="text-xl font-bold text-slate-800 tabular-nums">
        {fmtNumber(value)}
      </span>
    </div>
  );
}
