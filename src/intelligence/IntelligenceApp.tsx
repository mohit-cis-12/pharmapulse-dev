// Intelligence — Tier-2 "monitoring → intelligence" workspace.
// Sub-views: Landscape (B1), Catalysts (B2), Signals (B3). Each is added as its
// build lands; this file owns the shared shell (indication filter + sub-nav).
import { useEffect, useState } from 'react';
import {
  Grid3x3, Loader2, RefreshCw, ExternalLink, TrendingUp, FlaskConical,
  CalendarDays, Download, Radar, Sparkles, AlertTriangle, ArrowUpRight, Zap,
} from 'lucide-react';
import { useAuth } from '../auth/AuthContext';
import {
  type LandscapeAsset, type LandscapeMatrix, type Catalyst, type Signal,
  landscapeAssets, landscapeMatrix, landscapeSync,
  listCatalysts, refreshCatalysts, downloadCatalystIcs,
  listSignals, detectSignals,
} from './api';

const INDICATIONS = ['MASH', 'AUD', 'ALD', 'ALL'];
type SubView = 'landscape' | 'catalysts' | 'signals';

const SUBS: { id: SubView; label: string; icon: typeof Grid3x3 }[] = [
  { id: 'landscape', label: 'Landscape', icon: FlaskConical },
  { id: 'catalysts', label: 'Catalysts', icon: CalendarDays },
  { id: 'signals', label: 'Signals', icon: Radar },
];

export function IntelligenceApp() {
  const [sub, setSub] = useState<SubView>('landscape');
  const [indication, setIndication] = useState('MASH');

  return (
    <div className="flex-1 min-h-0 overflow-y-auto bg-slate-50">
      <div className="max-w-6xl mx-auto w-full p-6 md:p-8">
        <div className="flex flex-wrap items-end justify-between gap-3 mb-4">
          <div>
            <h1 className="text-lg font-bold text-slate-800">Intelligence</h1>
            <p className="text-xs text-slate-400">
              From monitoring to intelligence — the living competitive landscape, catalysts and signals.
            </p>
          </div>
          <div className="flex items-center gap-1 bg-white border border-slate-200 rounded-lg p-1">
            {INDICATIONS.map((i) => (
              <button key={i} onClick={() => setIndication(i)}
                className={`px-3 py-1.5 rounded-md text-sm font-semibold transition-colors ${
                  indication === i ? 'bg-brand text-white' : 'text-slate-500 hover:text-brand'}`}>
                {i}
              </button>
            ))}
          </div>
        </div>

        {/* Sub-view nav */}
        <div className="flex items-center gap-1 border-b border-slate-200 mb-5">
          {SUBS.map((s) => {
            const Icon = s.icon;
            return (
              <button key={s.id} onClick={() => setSub(s.id)}
                className={`flex items-center gap-1.5 px-3 py-2 text-sm font-semibold border-b-2 -mb-px transition-colors ${
                  sub === s.id ? 'border-brand text-brand' : 'border-transparent text-slate-400 hover:text-brand'}`}>
                <Icon className="w-4 h-4" /> {s.label}
              </button>
            );
          })}
        </div>

        {sub === 'landscape' && <LandscapeView indication={indication} />}
        {sub === 'catalysts' && <CatalystsView indication={indication} />}
        {sub === 'signals' && <SignalsView indication={indication} />}
      </div>
    </div>
  );
}

function LandscapeView({ indication }: { indication: string }) {
  const { isAdmin } = useAuth();
  const [focus, setFocus] = useState<'competitive' | 'all'>('competitive');
  const [assets, setAssets] = useState<LandscapeAsset[]>([]);
  const [matrix, setMatrix] = useState<LandscapeMatrix | null>(null);
  const [meta, setMeta] = useState<{ shown: number; total: number }>({ shown: 0, total: 0 });
  const [loading, setLoading] = useState(true);
  const [syncing, setSyncing] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = async () => {
    setLoading(true);
    try {
      const [a, m] = await Promise.all([
        landscapeAssets(indication, focus),
        landscapeMatrix(indication, focus),
      ]);
      setAssets(a.assets);
      setMeta({ shown: a.asset_count, total: a.total_asset_count });
      setMatrix(m);
      setError(null);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  };
  useEffect(() => { void load(); }, [indication, focus]);

  const doSync = async () => {
    setSyncing(true);
    try { await landscapeSync(); await load(); }
    catch (e) { setError((e as Error).message); }
    finally { setSyncing(false); }
  };

  return (
    <>
      <div className="flex flex-wrap items-center justify-between gap-3 mb-4">
        <div className="flex items-center gap-2">
          <h2 className="text-sm font-bold text-slate-700 flex items-center gap-1.5">
            <FlaskConical className="w-4 h-4 text-brand" /> Pipeline landscape
          </h2>
          <span className="text-xs text-slate-400">
            {meta.shown} assets{focus === 'competitive' && meta.total > meta.shown ? ` · ${meta.total - meta.shown} academic/repurposing hidden` : ''}
          </span>
        </div>
        <div className="flex items-center gap-2">
          <div className="flex items-center gap-1 bg-white border border-slate-200 rounded-lg p-1">
            <button onClick={() => setFocus('competitive')}
              className={`px-2.5 py-1 rounded-md text-xs font-semibold ${focus === 'competitive' ? 'bg-brand text-white' : 'text-slate-500 hover:text-brand'}`}>
              Competitive
            </button>
            <button onClick={() => setFocus('all')}
              className={`px-2.5 py-1 rounded-md text-xs font-semibold ${focus === 'all' ? 'bg-brand text-white' : 'text-slate-500 hover:text-brand'}`}>
              All trials
            </button>
          </div>
          {isAdmin && (
            <button onClick={() => void doSync()} disabled={syncing}
              className="flex items-center gap-1.5 px-3 py-2 rounded-md text-xs font-bold border border-brand-100 text-brand hover:bg-brand-50 disabled:opacity-50">
              <RefreshCw className={`w-3.5 h-3.5 ${syncing ? 'animate-spin' : ''}`} />
              {syncing ? 'Syncing CT.gov…' : 'Refresh from CT.gov'}
            </button>
          )}
        </div>
      </div>

      {error && <div className="text-xs text-red-600 bg-red-50 border border-red-200 rounded-md px-3 py-2 mb-4">{error}</div>}

      {loading ? (
        <div className="flex items-center justify-center py-16"><Loader2 className="w-6 h-6 animate-spin text-brand" /></div>
      ) : (
        <div className="space-y-5">
          {matrix && matrix.rows.length > 0 && <PhaseMatrix matrix={matrix} />}
          <AssetTable assets={assets} />
        </div>
      )}
    </>
  );
}

function cellColor(n: number, max: number): string {
  if (n === 0) return 'bg-slate-50 text-slate-300';
  const t = max > 0 ? n / max : 0;
  if (t > 0.66) return 'bg-brand text-white';
  if (t > 0.33) return 'bg-brand/60 text-white';
  return 'bg-brand/20 text-brand-dark';
}

function PhaseMatrix({ matrix }: { matrix: LandscapeMatrix }) {
  const max = Math.max(1, ...matrix.rows.flatMap((r) => Object.values(r.cells)));
  return (
    <div className="bg-white border border-slate-200 rounded-xl p-4 overflow-x-auto">
      <h3 className="text-sm font-bold text-slate-700 mb-3 flex items-center gap-1.5">
        <Grid3x3 className="w-4 h-4 text-brand" /> Phase × Mechanism — active assets
      </h3>
      <table className="w-full text-sm border-collapse">
        <thead>
          <tr>
            <th className="text-left text-[11px] uppercase tracking-wider text-slate-400 font-bold py-1.5 pr-3">Mechanism</th>
            {matrix.phases.map((p) => (
              <th key={p} className="text-center text-[11px] uppercase tracking-wider text-slate-400 font-bold py-1.5 px-2 w-20">{p}</th>
            ))}
            <th className="text-center text-[11px] uppercase tracking-wider text-slate-400 font-bold py-1.5 px-2 w-14">Total</th>
          </tr>
        </thead>
        <tbody>
          {matrix.rows.map((r) => (
            <tr key={r.moa_class} className="border-t border-slate-100">
              <td className="py-1.5 pr-3 font-semibold text-slate-700 text-[13px]">{r.moa_class}</td>
              {matrix.phases.map((p) => (
                <td key={p} className="px-1 py-1 text-center">
                  <span className={`inline-flex items-center justify-center w-9 h-7 rounded-md text-[13px] font-bold ${cellColor(r.cells[p] || 0, max)}`}>
                    {r.cells[p] || 0}
                  </span>
                </td>
              ))}
              <td className="px-2 py-1.5 text-center font-bold text-slate-800">{r.total}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

const fmtDate = (s: string | null) => (s ? new Date(s).toLocaleDateString(undefined, { year: 'numeric', month: 'short' }) : '—');

function AssetTable({ assets }: { assets: LandscapeAsset[] }) {
  if (assets.length === 0) {
    return (
      <div className="text-center text-sm text-slate-400 bg-white border border-slate-200 rounded-xl p-10">
        No assets yet. An admin can hit <span className="font-semibold text-slate-600">Refresh from CT.gov</span> to populate the landscape.
      </div>
    );
  }
  return (
    <div className="bg-white border border-slate-200 rounded-xl overflow-hidden">
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="bg-slate-50 text-[11px] uppercase tracking-wider text-slate-400 font-bold">
              <th className="text-left py-2.5 px-4">Asset</th>
              <th className="text-left py-2.5 px-3">Mechanism</th>
              <th className="text-left py-2.5 px-3">Phase</th>
              <th className="text-left py-2.5 px-3">Lead developer</th>
              <th className="text-center py-2.5 px-2">Trials</th>
              <th className="text-left py-2.5 px-3">Next readout</th>
              <th className="text-center py-2.5 px-3">News</th>
            </tr>
          </thead>
          <tbody>
            {assets.map((a) => (
              <tr key={a.asset} className="border-t border-slate-100 hover:bg-slate-50/60">
                <td className="py-2.5 px-4">
                  <a href={`https://clinicaltrials.gov/study/${a.nct_ids[0] || ''}`} target="_blank" rel="noreferrer"
                    className="font-bold text-slate-800 hover:text-brand inline-flex items-center gap-1">
                    {a.asset}
                    {a.nct_ids[0] && <ExternalLink className="w-3 h-3 text-slate-300" />}
                  </a>
                  {!a.is_industry && <span className="ml-1.5 text-[9px] uppercase font-bold text-slate-400 bg-slate-100 px-1 py-0.5 rounded">academic</span>}
                </td>
                <td className="py-2.5 px-3 text-[13px] text-slate-600">{a.moa_class}</td>
                <td className="py-2.5 px-3">
                  <span className={`text-[11px] font-bold px-1.5 py-0.5 rounded ${
                    a.max_phase_rank >= 3 ? 'bg-emerald-100 text-emerald-700'
                      : a.max_phase_rank === 2 ? 'bg-amber-100 text-amber-700'
                      : 'bg-slate-100 text-slate-600'}`}>
                    {a.max_phase}
                  </span>
                </td>
                <td className="py-2.5 px-3 text-[13px] text-slate-600">{a.lead_sponsor || '—'}</td>
                <td className="py-2.5 px-2 text-center text-slate-700 font-semibold">{a.trial_count}</td>
                <td className="py-2.5 px-3 text-[13px] text-slate-600">{fmtDate(a.nearest_readout)}</td>
                <td className="py-2.5 px-3 text-center">
                  {a.corpus_mentions > 0 ? (
                    <span className="inline-flex items-center gap-1 text-[12px] font-semibold text-brand">
                      <TrendingUp className="w-3 h-3" />{a.corpus_mentions}
                    </span>
                  ) : <span className="text-slate-300">—</span>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

// ── Catalysts (B2) ──────────────────────────────────────────────────────────
const CATALYST_TYPES: { id: string; label: string }[] = [
  { id: 'all', label: 'All' },
  { id: 'trial_readout', label: 'Trial readouts' },
  { id: 'pdufa', label: 'PDUFA / regulatory' },
  { id: 'conference', label: 'Conferences' },
  { id: 'data_presentation', label: 'Data presentations' },
  { id: 'earnings', label: 'Earnings' },
];

const TYPE_STYLE: Record<string, string> = {
  trial_readout: 'bg-emerald-100 text-emerald-700',
  pdufa: 'bg-rose-100 text-rose-700',
  conference: 'bg-violet-100 text-violet-700',
  data_presentation: 'bg-sky-100 text-sky-700',
  earnings: 'bg-amber-100 text-amber-700',
  other: 'bg-slate-100 text-slate-600',
};

function catalystDateLabel(c: Catalyst): string {
  const d = new Date(c.event_date + 'T00:00:00');
  if (c.date_precision === 'day') return d.toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' });
  if (c.date_precision === 'quarter') {
    const q = Math.floor(d.getMonth() / 3) + 1;
    return `Q${q} ${d.getFullYear()}`;
  }
  if (c.date_precision === 'year') return String(d.getFullYear());
  return d.toLocaleDateString(undefined, { month: 'short', year: 'numeric' });
}

function CatalystsView({ indication }: { indication: string }) {
  const { isAdmin } = useAuth();
  const [type, setType] = useState('all');
  const [items, setItems] = useState<Catalyst[]>([]);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [downloading, setDownloading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = async () => {
    setLoading(true);
    try {
      setItems(await listCatalysts(indication, type));
      setError(null);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  };
  useEffect(() => { void load(); }, [indication, type]);

  const doRefresh = async () => {
    setRefreshing(true);
    try { await refreshCatalysts(); await load(); }
    catch (e) { setError((e as Error).message); }
    finally { setRefreshing(false); }
  };
  const doDownload = async () => {
    setDownloading(true);
    try { await downloadCatalystIcs(indication, type); }
    catch (e) { setError((e as Error).message); }
    finally { setDownloading(false); }
  };

  // group by year-month for the timeline
  const groups: { key: string; label: string; rows: Catalyst[] }[] = [];
  for (const c of items) {
    const d = new Date(c.event_date + 'T00:00:00');
    const key = `${d.getFullYear()}-${d.getMonth()}`;
    const label = d.toLocaleDateString(undefined, { month: 'long', year: 'numeric' });
    let g = groups.find((x) => x.key === key);
    if (!g) { g = { key, label, rows: [] }; groups.push(g); }
    g.rows.push(c);
  }

  return (
    <>
      <div className="flex flex-wrap items-center justify-between gap-3 mb-4">
        <div className="flex items-center gap-2">
          <h2 className="text-sm font-bold text-slate-700 flex items-center gap-1.5">
            <CalendarDays className="w-4 h-4 text-brand" /> Catalyst calendar
          </h2>
          <span className="text-xs text-slate-400">{items.length} upcoming</span>
        </div>
        <div className="flex items-center gap-2">
          <select value={type} onChange={(e) => setType(e.target.value)}
            className="border border-slate-200 rounded-md px-2 py-1.5 text-xs text-slate-600 outline-none focus:border-brand bg-white">
            {CATALYST_TYPES.map((t) => <option key={t.id} value={t.id}>{t.label}</option>)}
          </select>
          <button onClick={() => void doDownload()} disabled={downloading || items.length === 0}
            className="flex items-center gap-1.5 px-3 py-2 rounded-md text-xs font-bold border border-brand-100 text-brand hover:bg-brand-50 disabled:opacity-50">
            <Download className={`w-3.5 h-3.5 ${downloading ? 'animate-pulse' : ''}`} /> Add to calendar (.ics)
          </button>
          {isAdmin && (
            <button onClick={() => void doRefresh()} disabled={refreshing}
              className="flex items-center gap-1.5 px-3 py-2 rounded-md text-xs font-bold border border-slate-200 text-slate-500 hover:bg-slate-50 disabled:opacity-50">
              <RefreshCw className={`w-3.5 h-3.5 ${refreshing ? 'animate-spin' : ''}`} />
              {refreshing ? 'Scanning news…' : 'Refresh from news'}
            </button>
          )}
        </div>
      </div>

      {error && <div className="text-xs text-red-600 bg-red-50 border border-red-200 rounded-md px-3 py-2 mb-4">{error}</div>}

      {loading ? (
        <div className="flex items-center justify-center py-16"><Loader2 className="w-6 h-6 animate-spin text-brand" /></div>
      ) : items.length === 0 ? (
        <div className="text-center text-sm text-slate-400 bg-white border border-slate-200 rounded-xl p-10">
          No upcoming catalysts for this filter.
        </div>
      ) : (
        <div className="space-y-6">
          {groups.map((g) => (
            <div key={g.key}>
              <h3 className="text-[11px] uppercase tracking-wider text-slate-400 font-bold mb-2">{g.label}</h3>
              <div className="bg-white border border-slate-200 rounded-xl divide-y divide-slate-100">
                {g.rows.map((c) => (
                  <div key={c.id} className="flex items-start gap-3 px-4 py-3">
                    <div className="w-24 shrink-0">
                      <span className="text-[13px] font-bold text-slate-700">{catalystDateLabel(c)}</span>
                    </div>
                    <span className={`shrink-0 text-[10px] uppercase tracking-wider font-bold px-1.5 py-0.5 rounded ${TYPE_STYLE[c.catalyst_type] || TYPE_STYLE.other}`}>
                      {c.catalyst_type.replace('_', ' ')}
                    </span>
                    <div className="flex-1 min-w-0">
                      <p className="text-sm font-semibold text-slate-800 leading-snug">
                        {c.url ? (
                          <a href={c.url} target="_blank" rel="noreferrer" className="hover:text-brand inline-flex items-start gap-1">
                            {c.title}<ExternalLink className="w-3 h-3 text-slate-300 mt-0.5 shrink-0" />
                          </a>
                        ) : c.title}
                      </p>
                      <p className="text-xs text-slate-400 mt-0.5">
                        {[c.company, c.asset, c.indication].filter(Boolean).join(' · ')}
                        {c.source === 'ct_gov' ? ' · CT.gov' : c.source === 'corpus_llm' ? ' · news' : ''}
                      </p>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          ))}
        </div>
      )}
    </>
  );
}

// ── Signals (B3) ────────────────────────────────────────────────────────────
const SIGNAL_TYPES: { id: string; label: string }[] = [
  { id: 'all', label: 'All' },
  { id: 'high_impact_event', label: 'High-impact events' },
  { id: 'volume_spike', label: 'Coverage spikes' },
  { id: 'new_entrant', label: 'New entrants' },
  { id: 'trial_status_change', label: 'Trial status changes' },
];

const SIGNAL_META: Record<string, { icon: typeof Zap; cls: string; label: string }> = {
  high_impact_event: { icon: Zap, cls: 'bg-rose-100 text-rose-700', label: 'high impact' },
  volume_spike: { icon: ArrowUpRight, cls: 'bg-amber-100 text-amber-700', label: 'spike' },
  new_entrant: { icon: Sparkles, cls: 'bg-emerald-100 text-emerald-700', label: 'new entrant' },
  trial_status_change: { icon: AlertTriangle, cls: 'bg-slate-200 text-slate-700', label: 'trial change' },
};

function SignalsView({ indication }: { indication: string }) {
  const { isAdmin } = useAuth();
  const [type, setType] = useState('all');
  const [items, setItems] = useState<Signal[]>([]);
  const [loading, setLoading] = useState(true);
  const [detecting, setDetecting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = async () => {
    setLoading(true);
    try {
      setItems(await listSignals(indication, type));
      setError(null);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  };
  useEffect(() => { void load(); }, [indication, type]);

  const doDetect = async () => {
    setDetecting(true);
    try { await detectSignals(); await load(); }
    catch (e) { setError((e as Error).message); }
    finally { setDetecting(false); }
  };

  return (
    <>
      <div className="flex flex-wrap items-center justify-between gap-3 mb-4">
        <div className="flex items-center gap-2">
          <h2 className="text-sm font-bold text-slate-700 flex items-center gap-1.5">
            <Radar className="w-4 h-4 text-brand" /> What changed
          </h2>
          <span className="text-xs text-slate-400">{items.length} signals</span>
        </div>
        <div className="flex items-center gap-2">
          <select value={type} onChange={(e) => setType(e.target.value)}
            className="border border-slate-200 rounded-md px-2 py-1.5 text-xs text-slate-600 outline-none focus:border-brand bg-white">
            {SIGNAL_TYPES.map((t) => <option key={t.id} value={t.id}>{t.label}</option>)}
          </select>
          {isAdmin && (
            <button onClick={() => void doDetect()} disabled={detecting}
              className="flex items-center gap-1.5 px-3 py-2 rounded-md text-xs font-bold border border-brand-100 text-brand hover:bg-brand-50 disabled:opacity-50">
              <RefreshCw className={`w-3.5 h-3.5 ${detecting ? 'animate-spin' : ''}`} />
              {detecting ? 'Detecting…' : 'Run detection'}
            </button>
          )}
        </div>
      </div>

      {error && <div className="text-xs text-red-600 bg-red-50 border border-red-200 rounded-md px-3 py-2 mb-4">{error}</div>}

      {loading ? (
        <div className="flex items-center justify-center py-16"><Loader2 className="w-6 h-6 animate-spin text-brand" /></div>
      ) : items.length === 0 ? (
        <div className="text-center text-sm text-slate-400 bg-white border border-slate-200 rounded-xl p-10">
          No signals yet.{isAdmin ? ' Hit ' : ' '}
          {isAdmin && <span className="font-semibold text-slate-600">Run detection</span>}
          {isAdmin ? ' to scan for changes.' : 'Check back soon.'}
        </div>
      ) : (
        <div className="space-y-2">
          {items.map((s) => {
            const meta = SIGNAL_META[s.signal_type] || SIGNAL_META.high_impact_event;
            const Icon = meta.icon;
            return (
              <div key={s.id} className="bg-white border border-slate-200 rounded-xl px-4 py-3 flex items-start gap-3">
                <div className={`w-8 h-8 rounded-lg flex items-center justify-center shrink-0 ${meta.cls}`}>
                  <Icon className="w-4 h-4" />
                </div>
                <div className="flex-1 min-w-0">
                  <div className="flex items-center gap-2 flex-wrap">
                    <span className={`text-[10px] uppercase tracking-wider font-bold px-1.5 py-0.5 rounded ${meta.cls}`}>
                      {meta.label}
                    </span>
                    {s.indication && <span className="text-[10px] uppercase font-bold text-slate-400">{s.indication}</span>}
                    <span className="text-[11px] text-slate-400">score {s.score.toFixed(1)}</span>
                  </div>
                  <p className="text-sm font-semibold text-slate-800 leading-snug mt-1">
                    {s.url ? (
                      <a href={s.url} target="_blank" rel="noreferrer" className="hover:text-brand inline-flex items-start gap-1">
                        {s.title}<ExternalLink className="w-3 h-3 text-slate-300 mt-0.5 shrink-0" />
                      </a>
                    ) : s.title}
                  </p>
                  {s.why && <p className="text-xs text-slate-400 mt-0.5">{s.why}</p>}
                </div>
              </div>
            );
          })}
        </div>
      )}
    </>
  );
}
