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
  type LandscapeAsset, type LandscapeMatrix, type Catalyst, type Signal, type Synthesis, type Deal,
  type Whitespace, type CompareRow, type Trending, type Investigator,
  landscapeAssets, landscapeMatrix, landscapeSync, landscapeWhitespace, compareAssets,
  landscapeTrending, landscapeInvestigators,
  listCatalysts, refreshCatalysts, downloadCatalystIcs,
  listSignals, detectSignals, synthesizeIndication,
  getMyAssets, setMyAssets, listDeals, getCalendarSubscribeUrl,
} from './api';
import {
  type TherapyArea,
  listTherapyAreas, createTherapyArea, updateTherapyArea, deleteTherapyArea,
} from './api';
import { SoWhatPanel } from './SoWhatPanel';
import { GraphExplorer } from './GraphExplorer';
import { ForecastPanel } from './ForecastPanel';
import { ForesightView } from './ForesightView';
import { EventsView } from './EventsView';
import { TrialScreenerView } from '../screening/TrialScreenerView';
import { TrialPage } from '../trials/TrialPage';
import { Target, Check, Layers, Handshake, Link2, Settings2, Plus, Trash2, Users, Network, Gauge, Brain, History, Microscope } from 'lucide-react';

const DEFAULT_INDICATIONS = ['MASH', 'AUD', 'ALD'];
type SubView = 'landscape' | 'trials' | 'catalysts' | 'signals' | 'synthesis' | 'deals' | 'graph' | 'forecast' | 'foresight' | 'events';

const SUBS: { id: SubView; label: string; icon: typeof Grid3x3 }[] = [
  { id: 'landscape', label: 'Landscape', icon: FlaskConical },
  { id: 'trials', label: 'Trials', icon: Microscope },
  { id: 'catalysts', label: 'Catalysts', icon: CalendarDays },
  { id: 'signals', label: 'Signals', icon: Radar },
  { id: 'deals', label: 'Deals', icon: Handshake },
  { id: 'graph', label: 'Graph', icon: Network },
  { id: 'forecast', label: 'Forecast', icon: Gauge },
  { id: 'foresight', label: 'Foresight', icon: Brain },
  { id: 'events', label: 'Event history', icon: History },
  { id: 'synthesis', label: 'So What?', icon: Sparkles },
];

export function IntelligenceApp() {
  const { isAdmin } = useAuth();
  const [sub, setSub] = useState<SubView>('landscape');
  const [indication, setIndication] = useState('MASH');
  // Cross-tab deep-linking: jump carries an asset to a target tab (e.g. Landscape
  // row → "Forecast this"). Cleared on any manual tab click so it fires once.
  const [jump, setJump] = useState<string | null>(null);
  const goAsset = (asset: string, view: SubView) => { setJump(asset); setSub(view); };
  const [areas, setAreas] = useState<TherapyArea[]>([]);
  const [managing, setManaging] = useState(false);
  // P026: a trial page open inside the Trials sub-view; leaving the trials
  // context (sub-view or indication switch) closes it.
  const [openNct, setOpenNct] = useState<string | null>(null);
  useEffect(() => { setOpenNct(null); }, [sub, indication]);

  // Indication filter is driven by the therapy-area registry (B14/A13).
  const loadAreas = async () => {
    try { setAreas(await listTherapyAreas()); } catch { /* fall back to defaults */ }
  };
  useEffect(() => { void loadAreas(); }, []);
  const enabledKeys = areas.filter((a) => a.enabled).map((a) => a.key);
  const indications = [...(enabledKeys.length ? enabledKeys : DEFAULT_INDICATIONS), 'ALL'];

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
          <div className="flex items-center gap-2">
            <div className="flex items-center gap-1 bg-white border border-slate-200 rounded-lg p-1">
              {indications.map((i) => (
                <button key={i} onClick={() => setIndication(i)}
                  className={`px-3 py-1.5 rounded-md text-sm font-semibold transition-colors ${
                    indication === i ? 'bg-brand text-white' : 'text-slate-500 hover:text-brand'}`}>
                  {i}
                </button>
              ))}
            </div>
            {isAdmin && (
              <button onClick={() => setManaging((v) => !v)} title="Manage therapy areas"
                className={`p-2 rounded-lg border ${managing ? 'border-brand text-brand bg-brand-50' : 'border-slate-200 text-slate-500 hover:text-brand'}`}>
                <Settings2 className="w-4 h-4" />
              </button>
            )}
          </div>
        </div>

        {isAdmin && managing && (
          <TherapyAreaManager areas={areas} onChange={loadAreas} />
        )}

        {/* Sub-view nav */}
        <div className="flex items-center gap-1 border-b border-slate-200 mb-5">
          {SUBS.map((s) => {
            const Icon = s.icon;
            return (
              <button key={s.id} onClick={() => { setSub(s.id); setJump(null); }}
                className={`flex items-center gap-1.5 px-3 py-2 text-sm font-semibold border-b-2 -mb-px transition-colors ${
                  sub === s.id ? 'border-brand text-brand' : 'border-transparent text-slate-400 hover:text-brand'}`}>
                <Icon className="w-4 h-4" /> {s.label}
              </button>
            );
          })}
        </div>

        {sub === 'landscape' && <LandscapeView indication={indication}
          onForecast={(a) => goAsset(a, 'forecast')} onGraph={(a) => goAsset(a, 'graph')} />}
        {sub === 'trials' && (openNct
          ? <TrialPage nct={openNct} onBack={() => setOpenNct(null)} />
          : <TrialScreenerView indication={indication} onOpenTrial={setOpenNct} />)}
        {sub === 'catalysts' && <CatalystsView indication={indication} />}
        {sub === 'signals' && <SignalsView indication={indication}
          onForecast={(a) => goAsset(a, 'forecast')} onGraph={(a) => goAsset(a, 'graph')} />}
        {sub === 'deals' && <DealsView indication={indication} />}
        {sub === 'graph' && <GraphExplorer indication={indication} initialAsset={jump} />}
        {sub === 'forecast' && <ForecastPanel indication={indication} initialAsset={jump} />}
        {sub === 'events' && <EventsView indication={indication} />}
        {sub === 'foresight' && <ForesightView indication={indication} />}
        {sub === 'synthesis' && <SynthesisView indication={indication} />}
      </div>
    </div>
  );
}

// ── Therapy-area registry manager (B14, admin) ────────────────────────────────
function TherapyAreaManager({ areas, onChange }: { areas: TherapyArea[]; onChange: () => Promise<void> }) {
  const [key, setKey] = useState('');
  const [label, setLabel] = useState('');
  const [query, setQuery] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const add = async () => {
    if (!key.trim()) return;
    setBusy(true);
    setError(null);
    try {
      await createTherapyArea({ key: key.trim(), label: label.trim() || undefined, ct_gov_query: query.trim() || undefined });
      setKey(''); setLabel(''); setQuery('');
      await onChange();
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  };
  const toggle = async (a: TherapyArea) => {
    try { await updateTherapyArea(a.key, { enabled: !a.enabled }); await onChange(); } catch (e) { setError((e as Error).message); }
  };
  const remove = async (a: TherapyArea) => {
    try { await deleteTherapyArea(a.key); await onChange(); } catch (e) { setError((e as Error).message); }
  };

  return (
    <div className="bg-white border border-slate-200 rounded-xl p-4 mb-4">
      <h3 className="text-sm font-bold text-slate-700 mb-1 flex items-center gap-1.5">
        <Settings2 className="w-4 h-4 text-brand" /> Therapy areas
      </h3>
      <p className="text-xs text-slate-400 mb-3">Configurable indications — drive the filter and the CT.gov landscape sync.</p>

      <div className="flex flex-wrap gap-2 mb-3">
        {areas.map((a) => (
          <span key={a.key} className={`inline-flex items-center gap-1.5 border rounded-full pl-3 pr-2 py-1 text-xs ${a.enabled ? 'border-brand-100 bg-brand-50/40 text-slate-700' : 'border-slate-200 text-slate-400'}`}>
            <button onClick={() => void toggle(a)} title={a.enabled ? 'Disable' : 'Enable'} className="font-semibold">
              {a.enabled ? <Check className="w-3 h-3 inline text-emerald-500" /> : null} {a.key}
            </button>
            {!a.is_default && (
              <button onClick={() => void remove(a)} title="Delete" className="text-slate-300 hover:text-red-500"><Trash2 className="w-3 h-3" /></button>
            )}
          </span>
        ))}
        {areas.length === 0 && <span className="text-xs text-slate-400">No areas configured.</span>}
      </div>

      {error && <div className="text-xs text-red-600 bg-red-50 border border-red-200 rounded-md px-3 py-2 mb-2">{error}</div>}
      <div className="flex flex-wrap items-center gap-2">
        <input value={key} onChange={(e) => setKey(e.target.value.toUpperCase())} placeholder="KEY (e.g. OBESITY)"
          className="w-36 bg-white border border-slate-200 rounded-md px-2 py-1.5 text-sm outline-none focus:ring-2 focus:ring-brand-100" />
        <input value={label} onChange={(e) => setLabel(e.target.value)} placeholder="Label"
          className="w-40 bg-white border border-slate-200 rounded-md px-2 py-1.5 text-sm outline-none focus:ring-2 focus:ring-brand-100" />
        <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="CT.gov query (optional)"
          className="flex-1 min-w-[180px] bg-white border border-slate-200 rounded-md px-2 py-1.5 text-sm outline-none focus:ring-2 focus:ring-brand-100" />
        <button onClick={() => void add()} disabled={busy || !key.trim()}
          className="flex items-center gap-1.5 px-3 py-1.5 rounded-md text-xs font-bold bg-brand text-white hover:bg-brand-dark disabled:opacity-50">
          <Plus className="w-3.5 h-3.5" /> Add
        </button>
      </div>
    </div>
  );
}

// Data-freshness label for a CT.gov sync timestamp; flags >30d as stale so a
// director never reads a months-old landscape as if it were live.
function syncFreshness(iso: string | null): { label: string; stale: boolean } | null {
  if (!iso) return null;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return null;
  const days = Math.floor((Date.now() - d.getTime()) / 86400000);
  const when = d.toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' });
  const ago = days <= 0 ? 'today' : days === 1 ? '1 day ago' : `${days} days ago`;
  return { label: `as of ${when} · ${ago}`, stale: days > 30 };
}

function LandscapeView({ indication, onForecast, onGraph }:
  { indication: string; onForecast?: (a: string) => void; onGraph?: (a: string) => void }) {
  const { isAdmin } = useAuth();
  const [focus, setFocus] = useState<'competitive' | 'all'>('competitive');
  const [assets, setAssets] = useState<LandscapeAsset[]>([]);
  const [matrix, setMatrix] = useState<LandscapeMatrix | null>(null);
  const [meta, setMeta] = useState<{ shown: number; total: number }>({ shown: 0, total: 0 });
  const [lastSynced, setLastSynced] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [syncing, setSyncing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [white, setWhite] = useState<Whitespace | null>(null);
  const [trending, setTrending] = useState<Trending | null>(null);
  const [kols, setKols] = useState<Investigator[]>([]);
  // D66 — one-click "brief this view".
  const [brief, setBrief] = useState<Synthesis | null>(null);
  const [briefing, setBriefing] = useState(false);
  const doBrief = async () => {
    if (!indication || indication === 'ALL') return;
    setBriefing(true);
    try { setBrief(await synthesizeIndication(indication, 30)); }
    catch (e) { setError((e as Error).message); }
    finally { setBriefing(false); }
  };

  const load = async () => {
    setLoading(true);
    try {
      const [a, m, w, tr, inv] = await Promise.all([
        landscapeAssets(indication, focus),
        landscapeMatrix(indication, focus),
        landscapeWhitespace(indication).catch(() => null),
        landscapeTrending(indication).catch(() => null),
        landscapeInvestigators(indication).catch(() => ({ investigators: [] as Investigator[] })),
      ]);
      setAssets(a.assets);
      setMeta({ shown: a.asset_count, total: a.total_asset_count });
      setLastSynced(a.last_synced);
      setMatrix(m);
      setWhite(w);
      setTrending(tr);
      setKols(inv.investigators);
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
          {(() => {
            const f = syncFreshness(lastSynced);
            return f ? (
              <span data-testid="landscape-freshness"
                className={`text-xs ${f.stale ? 'text-amber-600 font-semibold' : 'text-slate-400'}`}
                title="Most recent ClinicalTrials.gov sync for this view">
                · {f.label}{f.stale ? ' — stale' : ''}
              </span>
            ) : null;
          })()}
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
          <button onClick={() => void doBrief()} disabled={briefing || indication === 'ALL'}
            className="flex items-center gap-1.5 px-3 py-2 rounded-md text-xs font-bold border border-brand-100 text-brand hover:bg-brand-50 disabled:opacity-50"
            title="Generate a grounded brief for this indication">
            <Sparkles className={`w-3.5 h-3.5 ${briefing ? 'animate-pulse' : ''}`} />
            {briefing ? 'Briefing…' : 'Brief this view'}
          </button>
          {isAdmin && (
            <button onClick={() => void doSync()} disabled={syncing}
              className="flex items-center gap-1.5 px-3 py-2 rounded-md text-xs font-bold border border-brand-100 text-brand hover:bg-brand-50 disabled:opacity-50">
              <RefreshCw className={`w-3.5 h-3.5 ${syncing ? 'animate-spin' : ''}`} />
              {syncing ? 'Syncing CT.gov…' : 'Refresh from CT.gov'}
            </button>
          )}
        </div>
      </div>

      {(brief || briefing) && (
        <div className="mb-5"><SoWhatPanel data={brief} loading={briefing} error={null} /></div>
      )}

      {error && <div className="text-xs text-red-600 bg-red-50 border border-red-200 rounded-md px-3 py-2 mb-4">{error}</div>}

      {loading ? (
        <div className="flex items-center justify-center py-16"><Loader2 className="w-6 h-6 animate-spin text-brand" /></div>
      ) : (
        <div className="space-y-5">
          {matrix && matrix.rows.length > 0 && <PhaseMatrix matrix={matrix} />}
          {white && white.rows.length > 0 && <WhitespacePanel w={white} />}
          {trending && trending.rows.length > 0 && <TrendingPanel t={trending} />}
          {assets.length > 0 && <MoaCrowding assets={assets} />}
          {kols.length > 0 && <KolPanel kols={kols} />}
          <CrossAssetCompare indication={indication} suggestions={assets.slice(0, 6).map((a) => a.asset)} />
          <AssetTable assets={assets} onForecast={onForecast} onGraph={onGraph} />
        </div>
      )}
    </>
  );
}

// ── Trending mechanisms (F91) ─────────────────────────────────────────────────
function TrendingPanel({ t }: { t: Trending }) {
  const rows = t.rows.slice(0, 8);
  const max = Math.max(1, ...rows.map((r) => r.recent_trials));
  return (
    <div className="bg-white border border-slate-200 rounded-xl p-4">
      <h3 className="text-sm font-bold text-slate-700 mb-1 flex items-center gap-1.5">
        <TrendingUp className="w-4 h-4 text-brand" /> Trending mechanisms
        {t.emerging_count > 0 && <span className="text-[10px] uppercase font-bold text-emerald-600 bg-emerald-50 px-1.5 py-0.5 rounded">{t.emerging_count} emerging</span>}
      </h3>
      <p className="text-xs text-slate-400 mb-3">Recent trial momentum (last {t.window_months} mo) — emerging = fresh activity on a small asset base.</p>
      <div className="space-y-2">
        {rows.map((r) => (
          <div key={r.moa_class}>
            <div className="flex items-center justify-between text-xs mb-0.5">
              <span className="font-semibold text-slate-700">{r.moa_class}
                {r.emerging && <span className="ml-1.5 text-[9px] uppercase font-bold text-emerald-600 bg-emerald-50 px-1 py-0.5 rounded">emerging</span>}
              </span>
              <span className="text-slate-400">{r.recent_trials} recent · {r.asset_count} assets</span>
            </div>
            <div className="h-1.5 bg-slate-100 rounded-full overflow-hidden">
              <div className="h-full bg-brand/70 rounded-full" style={{ width: `${(r.recent_trials / max) * 100}%` }} />
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

// ── KOL / investigator intelligence (F87) ─────────────────────────────────────
function KolPanel({ kols }: { kols: Investigator[] }) {
  return (
    <div className="bg-white border border-slate-200 rounded-xl p-4">
      <h3 className="text-sm font-bold text-slate-700 mb-1 flex items-center gap-1.5">
        <Users className="w-4 h-4 text-brand" /> Key investigators (KOLs)
      </h3>
      <p className="text-xs text-slate-400 mb-3">Principal investigators ranked by trial involvement (ClinicalTrials.gov).</p>
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="text-[11px] uppercase tracking-wider text-slate-400">
              <th className="text-left py-1 pr-3">Investigator</th>
              <th className="text-center py-1 pr-3">Trials</th>
              <th className="text-left py-1 pr-3">Affiliation</th>
              <th className="text-left py-1">Areas</th>
            </tr>
          </thead>
          <tbody>
            {kols.slice(0, 12).map((k) => (
              <tr key={k.name} className="border-t border-slate-100">
                <td className="py-1 pr-3 font-semibold text-slate-700">{k.name}</td>
                <td className="py-1 pr-3 text-center text-brand font-bold">{k.trial_count}</td>
                <td className="py-1 pr-3 text-slate-600 text-[13px]">{k.affiliations[0] || '—'}</td>
                <td className="py-1 text-slate-500 text-[12px]">{k.indications.join(', ')}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

// ── Cross-asset comparison (F89) ──────────────────────────────────────────────
function CrossAssetCompare({ indication, suggestions }: { indication: string; suggestions: string[] }) {
  const [input, setInput] = useState('');
  const [rows, setRows] = useState<CompareRow[] | null>(null);
  const [loading, setLoading] = useState(false);

  const run = async (csv: string) => {
    const list = csv.split(',').map((s) => s.trim()).filter(Boolean);
    if (list.length < 2) return;
    setLoading(true);
    try { setRows((await compareAssets(list, indication)).assets); }
    catch { setRows(null); }
    finally { setLoading(false); }
  };

  return (
    <div className="bg-white border border-slate-200 rounded-xl p-4">
      <h3 className="text-sm font-bold text-slate-700 mb-1 flex items-center gap-1.5">
        <Grid3x3 className="w-4 h-4 text-brand" /> Compare assets
      </h3>
      <p className="text-xs text-slate-400 mb-3">Enter 2+ asset names to compare them side by side.</p>
      <div className="flex items-center gap-2 mb-3">
        <input value={input} onChange={(e) => setInput(e.target.value)}
          placeholder={suggestions.length >= 2 ? `e.g. ${suggestions.slice(0, 3).join(', ')}` : 'e.g. resmetirom, efruxifermin'}
          className="flex-1 bg-white border border-slate-200 rounded-md px-3 py-1.5 text-sm outline-none focus:ring-2 focus:ring-brand-100" />
        <button onClick={() => void run(input)} disabled={loading || input.split(',').filter((s) => s.trim()).length < 2}
          className="flex items-center gap-1.5 px-3 py-1.5 rounded-md text-xs font-bold border border-brand-100 text-brand hover:bg-brand-50 disabled:opacity-50">
          {loading ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Grid3x3 className="w-3.5 h-3.5" />} Compare
        </button>
        {suggestions.length >= 2 && (
          <button onClick={() => { const c = suggestions.slice(0, 3).join(', '); setInput(c); void run(c); }}
            className="text-xs font-semibold text-slate-400 hover:text-brand">Use top 3</button>
        )}
      </div>
      {rows && rows.length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="text-[11px] uppercase tracking-wider text-slate-400">
                <th className="text-left py-1 pr-3">Field</th>
                {rows.map((r) => <th key={r.asset} className="text-left py-1 pr-3 font-bold text-slate-700">{r.asset}</th>)}
              </tr>
            </thead>
            <tbody>
              {[
                ['Mechanism', (r: CompareRow) => r.moa_class || '—'],
                ['Max phase', (r: CompareRow) => r.max_phase || '—'],
                ['Lead developer', (r: CompareRow) => r.lead_sponsor || '—'],
                ['Trials', (r: CompareRow) => String(r.trial_count ?? 0)],
                ['Indications', (r: CompareRow) => (r.indications || []).join(', ') || '—'],
                ['Next readout', (r: CompareRow) => r.nearest_readout ? new Date(r.nearest_readout).toLocaleDateString(undefined, { month: 'short', year: 'numeric' }) : '—'],
                ['News mentions', (r: CompareRow) => String(r.corpus_mentions ?? 0)],
              ].map(([label, fn]) => (
                <tr key={label as string} className="border-t border-slate-100">
                  <td className="py-1 pr-3 text-[11px] uppercase tracking-wider text-slate-400 font-bold">{label as string}</td>
                  {rows.map((r) => (
                    <td key={r.asset} className={`py-1 pr-3 ${r.found ? 'text-slate-700' : 'text-slate-300'}`}>
                      {(fn as (x: CompareRow) => string)(r)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

// ── Whitespace / pipeline-gap vs My Assets (F86) ──────────────────────────────
const BUCKET_STYLE: Record<string, { label: string; cls: string }> = {
  you_compete: { label: 'You compete', cls: 'bg-brand text-white' },
  crowded: { label: 'Crowded', cls: 'bg-rose-100 text-rose-700' },
  moderate: { label: 'Moderate', cls: 'bg-amber-100 text-amber-700' },
  whitespace: { label: 'Whitespace', cls: 'bg-emerald-100 text-emerald-700' },
};

function WhitespacePanel({ w }: { w: Whitespace }) {
  return (
    <div className="bg-white border border-slate-200 rounded-xl p-4">
      <h3 className="text-sm font-bold text-slate-700 mb-1 flex items-center gap-1.5">
        <Target className="w-4 h-4 text-brand" /> Whitespace vs my assets
      </h3>
      <p className="text-xs text-slate-400 mb-3">
        {w.my_assets.length > 0
          ? <>Mechanisms relative to your assets ({w.my_assets.join(', ')}) — {w.whitespace_count} whitespace.</>
          : <>Set "My Assets" in the So What? tab to see where you compete vs whitespace. {w.whitespace_count} sparse mechanisms.</>}
      </p>
      <div className="space-y-1.5">
        {w.rows.map((r) => {
          const s = BUCKET_STYLE[r.bucket] || BUCKET_STYLE.moderate;
          return (
            <div key={r.moa_class} className={`flex items-center gap-2 rounded-lg px-3 py-1.5 ${r.my_present ? 'bg-brand-50/40 border border-brand-100' : 'bg-slate-50'}`}>
              <span className={`text-[10px] uppercase tracking-wider font-bold px-1.5 py-0.5 rounded shrink-0 ${s.cls}`}>{s.label}</span>
              <span className="text-[13px] font-semibold text-slate-700 flex-1 min-w-0 truncate">{r.moa_class}</span>
              <span className="text-xs text-slate-400 shrink-0">{r.asset_count} asset{r.asset_count === 1 ? '' : 's'}</span>
            </div>
          );
        })}
      </div>
    </div>
  );
}

// ── MoA crowding / whitespace (A8) ────────────────────────────────────────────
function MoaCrowding({ assets }: { assets: LandscapeAsset[] }) {
  const groups = new Map<string, LandscapeAsset[]>();
  for (const a of assets) {
    const k = a.moa_class || 'Unclassified';
    if (!groups.has(k)) groups.set(k, []);
    groups.get(k)!.push(a);
  }
  const rows = Array.from(groups.entries())
    .map(([moa, list]) => ({
      moa,
      count: list.length,
      assets: list.slice().sort((a, b) => b.max_phase_rank - a.max_phase_rank),
    }))
    .sort((a, b) => b.count - a.count);
  const max = Math.max(1, ...rows.map((r) => r.count));

  return (
    <div className="bg-white border border-slate-200 rounded-xl p-4">
      <h3 className="text-sm font-bold text-slate-700 mb-1 flex items-center gap-1.5">
        <Layers className="w-4 h-4 text-brand" /> Mechanism crowding
      </h3>
      <p className="text-xs text-slate-400 mb-3">
        Distinct assets per mechanism — crowded rows are competitive, sparse rows are whitespace.
      </p>
      <div className="space-y-2.5">
        {rows.map((r) => (
          <div key={r.moa}>
            <div className="flex items-center justify-between text-xs mb-0.5">
              <span className="font-semibold text-slate-700">{r.moa}</span>
              <span className="text-slate-400">
                {r.count} asset{r.count === 1 ? '' : 's'}
                {r.count <= 1 && (
                  <span className="ml-1.5 text-[9px] uppercase font-bold text-emerald-600 bg-emerald-50 px-1 py-0.5 rounded">whitespace</span>
                )}
              </span>
            </div>
            <div className="h-2 bg-slate-100 rounded-full overflow-hidden mb-1">
              <div
                className={`h-full rounded-full ${r.count >= max * 0.66 ? 'bg-brand' : r.count >= max * 0.33 ? 'bg-brand/60' : 'bg-brand/30'}`}
                style={{ width: `${(r.count / max) * 100}%` }}
              />
            </div>
            <div className="flex flex-wrap gap-1">
              {r.assets.slice(0, 12).map((a) => (
                <span key={a.asset} className="text-[10px] bg-slate-100 text-slate-600 rounded px-1.5 py-0.5">{a.asset}</span>
              ))}
            </div>
          </div>
        ))}
      </div>
    </div>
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

// Asset-level status chip. "Halted" (a terminated/withdrawn/suspended trial) is
// the highest-value competitive tell, so it gets the loudest (rose) treatment.
const STATUS_STYLE: Record<string, string> = {
  Halted: 'bg-rose-100 text-rose-700',
  Recruiting: 'bg-emerald-100 text-emerald-700',
  Active: 'bg-sky-100 text-sky-700',
  Completed: 'bg-slate-100 text-slate-600',
  Planned: 'bg-violet-100 text-violet-700',
};

// Next-readout cell with urgency: readouts within ~4 months are what a director
// is actually watching, so flag them amber with a rough countdown.
function readoutCell(iso: string | null) {
  if (!iso) return <span className="text-slate-300">—</span>;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return <span className="text-slate-300">—</span>;
  const days = Math.round((d.getTime() - Date.now()) / 86400000);
  const label = d.toLocaleDateString(undefined, { year: 'numeric', month: 'short' });
  const imminent = days >= 0 && days <= 120;
  return (
    <span className={imminent ? 'text-amber-600 font-semibold' : 'text-slate-600'}>
      {label}{imminent ? ` · ~${days <= 31 ? `${Math.max(days, 0)}d` : `${Math.round(days / 30)}mo`}` : ''}
    </span>
  );
}

// rank statuses so a "Status" sort floats the CI-relevant ones (Halted) to a pole.
const STATUS_RANK: Record<string, number> = { Halted: 5, Recruiting: 4, Active: 3, Planned: 2, Completed: 1 };

function AssetTable({ assets, onForecast, onGraph }:
  { assets: LandscapeAsset[]; onForecast?: (a: string) => void; onGraph?: (a: string) => void }) {
  const [sortKey, setSortKey] = useState<string>('default');
  const [sortDir, setSortDir] = useState<'asc' | 'desc'>('desc');
  const [haltedOnly, setHaltedOnly] = useState(false);

  if (assets.length === 0) {
    return (
      <div className="text-center text-sm text-slate-400 bg-white border border-slate-200 rounded-xl p-10">
        No assets yet. An admin can hit <span className="font-semibold text-slate-600">Refresh from CT.gov</span> to populate the landscape.
      </div>
    );
  }

  const haltedCount = assets.filter((a) => a.has_terminated).length;
  const accessor = (a: LandscapeAsset, key: string): number | string => {
    switch (key) {
      case 'asset': return (a.asset || '').toLowerCase();
      case 'moa': return (a.moa_class || '').toLowerCase();
      case 'phase': return a.max_phase_rank;
      case 'status': return STATUS_RANK[a.status_summary] || 0;
      case 'sponsor': return (a.lead_sponsor || '').toLowerCase();
      case 'trials': return a.trial_count;
      case 'news': return a.corpus_mentions;
      default: return 0;
    }
  };
  let rows = haltedOnly ? assets.filter((a) => a.has_terminated) : assets.slice();
  if (sortKey === 'readout') {
    rows = rows.slice().sort((a, b) => {
      const am = a.nearest_readout ? new Date(a.nearest_readout).getTime() : null;
      const bm = b.nearest_readout ? new Date(b.nearest_readout).getTime() : null;
      if (am === null && bm === null) return 0;
      if (am === null) return 1;   // no-readout always sorts last
      if (bm === null) return -1;
      return sortDir === 'asc' ? am - bm : bm - am;
    });
  } else if (sortKey !== 'default') {
    rows = rows.slice().sort((a, b) => {
      const va = accessor(a, sortKey), vb = accessor(b, sortKey);
      const cmp = typeof va === 'number' && typeof vb === 'number' ? va - vb : String(va).localeCompare(String(vb));
      return sortDir === 'asc' ? cmp : -cmp;
    });
  }
  const onSort = (key: string) => {
    if (sortKey === key) { setSortDir((d) => (d === 'asc' ? 'desc' : 'asc')); return; }
    setSortKey(key);
    setSortDir(['asset', 'moa', 'sponsor'].includes(key) ? 'asc' : 'desc');
  };
  const arrow = (key: string) => (sortKey === key ? (sortDir === 'asc' ? ' ▲' : ' ▼') : '');
  const Th = ({ label, k, align = 'left' }: { label: string; k: string; align?: 'left' | 'center' }) => (
    <th onClick={() => onSort(k)}
      className={`${align === 'center' ? 'text-center' : 'text-left'} py-2.5 px-3 cursor-pointer select-none hover:text-brand ${sortKey === k ? 'text-brand' : ''}`}>
      {label}{arrow(k)}
    </th>
  );

  return (
    <div className="bg-white border border-slate-200 rounded-xl overflow-hidden" data-testid="landscape-asset-table">
      <div className="flex items-center justify-between gap-2 px-4 py-2 border-b border-slate-100">
        <span className="text-[11px] text-slate-400">{rows.length} of {assets.length} assets{sortKey !== 'default' ? ` · sorted by ${sortKey}` : ''}</span>
        <button onClick={() => setHaltedOnly((v) => !v)} disabled={haltedCount === 0} data-testid="landscape-halted-toggle"
          className={`text-[11px] font-bold px-2 py-0.5 rounded border ${haltedOnly ? 'bg-rose-100 text-rose-700 border-rose-200' : 'border-slate-200 text-slate-500 hover:text-rose-600'} disabled:opacity-40`}>
          {haltedOnly ? '✓ ' : ''}Halted only ({haltedCount})
        </button>
      </div>
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="bg-slate-50 text-[11px] uppercase tracking-wider text-slate-400 font-bold">
              <Th label="Asset" k="asset" />
              <Th label="Mechanism" k="moa" />
              <Th label="Phase" k="phase" />
              <Th label="Status" k="status" />
              <Th label="Lead developer" k="sponsor" />
              <Th label="Trials" k="trials" align="center" />
              <Th label="Next readout" k="readout" />
              <Th label="News" k="news" align="center" />
              <th className="text-right py-2.5 px-3" />
            </tr>
          </thead>
          <tbody>
            {rows.map((a) => (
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
                <td className="py-2.5 px-3">
                  <span className={`text-[11px] font-bold px-1.5 py-0.5 rounded inline-flex items-center gap-1 ${STATUS_STYLE[a.status_summary] || 'bg-slate-100 text-slate-500'}`}>
                    {a.has_terminated && <AlertTriangle className="w-3 h-3" />}
                    {a.status_summary || '—'}
                  </span>
                </td>
                <td className="py-2.5 px-3 text-[13px] text-slate-600">{a.lead_sponsor || '—'}</td>
                <td className="py-2.5 px-2 text-center text-slate-700 font-semibold">{a.trial_count}</td>
                <td className="py-2.5 px-3 text-[13px]">{readoutCell(a.nearest_readout)}</td>
                <td className="py-2.5 px-3 text-center">
                  {a.corpus_mentions > 0 ? (
                    <span className="inline-flex items-center gap-1 text-[12px] font-semibold text-brand">
                      <TrendingUp className="w-3 h-3" />{a.corpus_mentions}
                    </span>
                  ) : <span className="text-slate-300">—</span>}
                </td>
                <td className="py-2.5 px-3 text-right whitespace-nowrap">
                  {onForecast && (
                    <button onClick={() => onForecast(a.asset)} title={`Forecast ${a.asset}`} data-testid="asset-forecast"
                      className="p-1 rounded text-slate-400 hover:text-brand"><Gauge className="w-3.5 h-3.5" /></button>
                  )}
                  {onGraph && (
                    <button onClick={() => onGraph(a.asset)} title={`View ${a.asset} in graph`} data-testid="asset-graph"
                      className="p-1 rounded text-slate-400 hover:text-brand"><Network className="w-3.5 h-3.5" /></button>
                  )}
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

// Days-to-event countdown for a catalyst — what a director actually scans for.
function countdownLabel(iso: string): { text: string; soon: boolean } {
  const d = new Date(iso + 'T00:00:00');
  if (Number.isNaN(d.getTime())) return { text: '', soon: false };
  const days = Math.round((d.getTime() - Date.now()) / 86400000);
  if (days < 0) return { text: 'past', soon: false };
  if (days === 0) return { text: 'today', soon: true };
  if (days === 1) return { text: 'tomorrow', soon: true };
  if (days <= 90) return { text: `in ${days}d`, soon: days <= 30 };
  return { text: `in ${Math.round(days / 30)} mo`, soon: false };
}

// Relative "when" for a signal/event timestamp.
function timeAgo(iso: string | null): string {
  if (!iso) return '';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  const s = Math.floor((Date.now() - d.getTime()) / 1000);
  if (s < 3600) return `${Math.max(1, Math.floor(s / 60))}m ago`;
  if (s < 86400) return `${Math.floor(s / 3600)}h ago`;
  const days = Math.floor(s / 86400);
  if (days < 30) return `${days}d ago`;
  return d.toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' });
}

// Does a name match one of the caller's "My Assets" (substring either way)?
function matchesMine(name: string | null | undefined, myLower: string[]): boolean {
  const n = (name || '').toLowerCase().trim();
  if (!n) return false;
  return myLower.some((m) => m && (m.includes(n) || n.includes(m)));
}

function CatalystsView({ indication }: { indication: string }) {
  const { isAdmin } = useAuth();
  const [type, setType] = useState('all');
  const [items, setItems] = useState<Catalyst[]>([]);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [downloading, setDownloading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [subUrl, setSubUrl] = useState<string | null>(null);
  const [subLoading, setSubLoading] = useState(false);
  const [myLower, setMyLower] = useState<string[]>([]);
  const [when, setWhen] = useState<'upcoming' | 'past'>('upcoming');

  const load = async () => {
    setLoading(true);
    try {
      setItems(await listCatalysts(indication, type, undefined, 300, when === 'upcoming'));
      setError(null);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  };
  useEffect(() => { void load(); }, [indication, type, when]);
  useEffect(() => {
    void (async () => {
      try { const r = await getMyAssets(); setMyLower(r.assets.map((a) => a.toLowerCase())); }
      catch { /* unauthenticated / none set — no highlighting */ }
    })();
  }, []);
  // In "past" mode the API returns past+future; keep only past, most-recent first.
  const _today = new Date(); _today.setHours(0, 0, 0, 0);
  const display = when === 'past'
    ? items.filter((c) => new Date(c.event_date + 'T00:00:00') < _today)
        .slice().sort((a, b) => (a.event_date < b.event_date ? 1 : -1))
    : items;
  const mineCount = display.filter((c) => matchesMine(c.asset, myLower) || matchesMine(c.company, myLower)).length;

  const doSubscribe = async () => {
    setSubLoading(true);
    try { setSubUrl((await getCalendarSubscribeUrl()).url); }
    catch (e) { setError((e as Error).message); }
    finally { setSubLoading(false); }
  };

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
  for (const c of display) {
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
          <span className="text-xs text-slate-400">
            {display.length} {when === 'past' ? 'past' : 'upcoming'}{mineCount > 0 ? ` · ${mineCount} on your assets` : ''}
          </span>
        </div>
        <div className="flex items-center gap-2">
          <div className="flex items-center gap-1 bg-white border border-slate-200 rounded-lg p-1" data-testid="catalyst-when">
            <button onClick={() => setWhen('upcoming')}
              className={`px-2.5 py-1 rounded-md text-xs font-semibold ${when === 'upcoming' ? 'bg-brand text-white' : 'text-slate-500 hover:text-brand'}`}>Upcoming</button>
            <button onClick={() => setWhen('past')}
              className={`px-2.5 py-1 rounded-md text-xs font-semibold ${when === 'past' ? 'bg-brand text-white' : 'text-slate-500 hover:text-brand'}`}>Past</button>
          </div>
          <select value={type} onChange={(e) => setType(e.target.value)}
            className="border border-slate-200 rounded-md px-2 py-1.5 text-xs text-slate-600 outline-none focus:border-brand bg-white">
            {CATALYST_TYPES.map((t) => <option key={t.id} value={t.id}>{t.label}</option>)}
          </select>
          <button onClick={() => void doDownload()} disabled={downloading || items.length === 0}
            className="flex items-center gap-1.5 px-3 py-2 rounded-md text-xs font-bold border border-brand-100 text-brand hover:bg-brand-50 disabled:opacity-50">
            <Download className={`w-3.5 h-3.5 ${downloading ? 'animate-pulse' : ''}`} /> Add to calendar (.ics)
          </button>
          <button onClick={() => void doSubscribe()} disabled={subLoading}
            className="flex items-center gap-1.5 px-3 py-2 rounded-md text-xs font-bold border border-slate-200 text-slate-600 hover:text-brand disabled:opacity-50">
            <Link2 className="w-3.5 h-3.5" /> {subLoading ? 'Getting link…' : 'Subscribe URL'}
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

      {subUrl && (
        <div className="flex items-center gap-2 mb-4 bg-brand-50/40 border border-brand-100 rounded-md px-3 py-2">
          <Link2 className="w-3.5 h-3.5 text-brand shrink-0" />
          <span className="text-xs text-slate-500 shrink-0">Subscribe in your calendar app:</span>
          <input readOnly value={subUrl} onFocus={(e) => e.currentTarget.select()}
            className="flex-1 bg-white border border-slate-200 rounded px-2 py-1 text-xs text-slate-600 min-w-0" />
          <button onClick={() => { void navigator.clipboard?.writeText(subUrl); }}
            className="text-xs font-semibold text-brand hover:text-brand-dark shrink-0">Copy</button>
        </div>
      )}

      {error && <div className="text-xs text-red-600 bg-red-50 border border-red-200 rounded-md px-3 py-2 mb-4">{error}</div>}

      {loading ? (
        <div className="flex items-center justify-center py-16"><Loader2 className="w-6 h-6 animate-spin text-brand" /></div>
      ) : display.length === 0 ? (
        <div className="text-center text-sm text-slate-400 bg-white border border-slate-200 rounded-xl p-10">
          No {when} catalysts for this filter.
        </div>
      ) : (
        <div className="space-y-6">
          {groups.map((g) => (
            <div key={g.key}>
              <h3 className="text-[11px] uppercase tracking-wider text-slate-400 font-bold mb-2">{g.label}</h3>
              <div className="bg-white border border-slate-200 rounded-xl divide-y divide-slate-100">
                {g.rows.map((c) => {
                  const mine = matchesMine(c.asset, myLower) || matchesMine(c.company, myLower);
                  const cd = when === 'past'
                    ? { text: timeAgo(c.event_date + 'T00:00:00'), soon: false }
                    : countdownLabel(c.event_date);
                  return (
                  <div key={c.id} className={`flex items-start gap-3 px-4 py-3 ${mine ? 'bg-brand-50/40 border-l-2 border-brand' : ''}`}>
                    <div className="w-24 shrink-0">
                      <span className="text-[13px] font-bold text-slate-700 block leading-tight">{catalystDateLabel(c)}</span>
                      {cd.text && <span className={`text-[10px] font-semibold ${cd.soon ? 'text-amber-600' : 'text-slate-400'}`}>{cd.text}</span>}
                    </div>
                    <span className={`shrink-0 text-[10px] uppercase tracking-wider font-bold px-1.5 py-0.5 rounded ${TYPE_STYLE[c.catalyst_type] || TYPE_STYLE.other}`}>
                      {c.catalyst_type.replace('_', ' ')}
                    </span>
                    <div className="flex-1 min-w-0">
                      <p className="text-sm font-semibold text-slate-800 leading-snug">
                        {mine && <span className="mr-1.5 text-[9px] uppercase font-bold text-brand bg-brand/10 px-1 py-0.5 rounded align-middle">yours</span>}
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
                  );
                })}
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

function SignalsView({ indication, onForecast, onGraph }:
  { indication: string; onForecast?: (a: string) => void; onGraph?: (a: string) => void }) {
  const { isAdmin } = useAuth();
  const [type, setType] = useState('all');
  const [items, setItems] = useState<Signal[]>([]);
  const [loading, setLoading] = useState(true);
  const [detecting, setDetecting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [myLower, setMyLower] = useState<string[]>([]);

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
  useEffect(() => {
    void (async () => {
      try { const r = await getMyAssets(); setMyLower(r.assets.map((a) => a.toLowerCase())); }
      catch { /* unauthenticated / none set — no highlighting */ }
    })();
  }, []);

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
            const subj = s.asset || s.entity_value;
            const mine = matchesMine(s.asset, myLower) || matchesMine(s.entity_value, myLower);
            const when = timeAgo(s.detected_at);
            return (
              <div key={s.id} className={`bg-white border rounded-xl px-4 py-3 flex items-start gap-3 ${mine ? 'border-brand-100 border-l-2 border-l-brand bg-brand-50/30' : 'border-slate-200'}`}>
                <div className={`w-8 h-8 rounded-lg flex items-center justify-center shrink-0 ${meta.cls}`}>
                  <Icon className="w-4 h-4" />
                </div>
                <div className="flex-1 min-w-0">
                  <div className="flex items-center gap-2 flex-wrap">
                    <span className={`text-[10px] uppercase tracking-wider font-bold px-1.5 py-0.5 rounded ${meta.cls}`}>
                      {meta.label}
                    </span>
                    {subj && <span className="text-[10px] font-semibold text-slate-600 bg-slate-100 px-1.5 py-0.5 rounded">{subj}</span>}
                    {mine && <span className="text-[9px] uppercase font-bold text-brand bg-brand/10 px-1 py-0.5 rounded">yours</span>}
                    {s.indication && <span className="text-[10px] uppercase font-bold text-slate-400">{s.indication}</span>}
                    <span className="text-[11px] text-slate-400">score {s.score.toFixed(1)}</span>
                    {when && <span className="text-[11px] text-slate-400" data-testid="signal-when">· {when}</span>}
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
                {subj && (onForecast || onGraph) && (
                  <div className="shrink-0 flex items-center gap-1">
                    {onForecast && (
                      <button onClick={() => onForecast(subj)} title={`Forecast ${subj}`} data-testid="signal-forecast"
                        className="p-1 rounded text-slate-400 hover:text-brand"><Gauge className="w-3.5 h-3.5" /></button>
                    )}
                    {onGraph && (
                      <button onClick={() => onGraph(subj)} title={`View ${subj} in graph`} data-testid="signal-graph"
                        className="p-1 rounded text-slate-400 hover:text-brand"><Network className="w-3.5 h-3.5" /></button>
                    )}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}
    </>
  );
}

// ── Deals & licensing (A9) ────────────────────────────────────────────────────
// Deal-kind badge — acquisitions are the loudest (rose); a director triages M&A
// differently from a collaboration.
const DEAL_KIND_STYLE: Record<string, string> = {
  acquisition: 'bg-rose-100 text-rose-700',
  licensing: 'bg-sky-100 text-sky-700',
  partnership: 'bg-violet-100 text-violet-700',
  deal: 'bg-slate-100 text-slate-600',
};
const PRIORITY_STYLE: Record<string, string> = {
  critical: 'bg-rose-100 text-rose-700',
  high: 'bg-rose-100 text-rose-700',
  medium: 'bg-amber-100 text-amber-700',
  low: 'bg-slate-100 text-slate-500',
};

function DealsView({ indication }: { indication: string }) {
  const [items, setItems] = useState<Deal[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [myLower, setMyLower] = useState<string[]>([]);

  useEffect(() => {
    setLoading(true);
    listDeals(indication, 540)
      .then((d) => { setItems(d); setError(null); })
      .catch((e) => setError((e as Error).message))
      .finally(() => setLoading(false));
  }, [indication]);
  useEffect(() => {
    void (async () => {
      try { const r = await getMyAssets(); setMyLower(r.assets.map((a) => a.toLowerCase())); }
      catch { /* unauthenticated / none set — no highlighting */ }
    })();
  }, []);

  return (
    <>
      <div className="flex items-center gap-2 mb-4">
        <h2 className="text-sm font-bold text-slate-700 flex items-center gap-1.5">
          <Handshake className="w-4 h-4 text-brand" /> Deals & licensing
        </h2>
        <span className="text-xs text-slate-400">
          {items.length} item{items.length === 1 ? '' : 's'}
          {(() => {
            const acq = items.filter((d) => d.deal_kind === 'acquisition').length;
            return acq > 0 ? ` · ${acq} acquisition${acq === 1 ? '' : 's'}` : '';
          })()}
        </span>
      </div>

      {error && <div className="text-xs text-red-600 bg-red-50 border border-red-200 rounded-md px-3 py-2 mb-4">{error}</div>}

      {loading ? (
        <div className="flex items-center justify-center py-16"><Loader2 className="w-6 h-6 animate-spin text-brand" /></div>
      ) : items.length === 0 ? (
        <div className="text-center text-sm text-slate-400 bg-white border border-slate-200 rounded-xl p-10">
          No deals in this window. M&A, licensing and partnership news will surface here.
        </div>
      ) : (
        <div className="space-y-2">
          {items.map((d) => {
            const mine = d.companies.some((c) => matchesMine(c, myLower)) || d.products.some((p) => matchesMine(p, myLower));
            const prio = (d.priority || '').toLowerCase();
            return (
            <div key={d.id} className={`bg-white border rounded-xl px-4 py-3 ${mine ? 'border-brand-100 border-l-2 border-l-brand bg-brand-50/30' : 'border-slate-200'}`}>
              <div className="flex items-center gap-2 mb-1 flex-wrap">
                <span className={`text-[10px] uppercase tracking-wider font-bold px-1.5 py-0.5 rounded ${DEAL_KIND_STYLE[d.deal_kind] || DEAL_KIND_STYLE.deal}`}>{d.deal_kind}</span>
                {prio && PRIORITY_STYLE[prio] && (
                  <span className={`text-[10px] uppercase tracking-wider font-bold px-1.5 py-0.5 rounded ${PRIORITY_STYLE[prio]}`}>{prio}</span>
                )}
                {mine && <span className="text-[9px] uppercase font-bold text-brand bg-brand/10 px-1 py-0.5 rounded">yours</span>}
                {d.companies.slice(0, 3).map((c) => (
                  <span key={c} className="text-[11px] font-semibold text-slate-600">{c}</span>
                ))}
                {d.indications.slice(0, 3).map((i) => (
                  <span key={i} className="text-[10px] uppercase font-bold text-slate-400">{i}</span>
                ))}
                <span className="text-[11px] text-slate-300">·</span>
                <span className="text-[11px] text-slate-400">{d.date ? new Date(d.date).toLocaleDateString() : ''}</span>
              </div>
              <p className="text-sm font-semibold text-slate-800 leading-snug">
                {d.url ? (
                  <a href={d.url} target="_blank" rel="noreferrer" className="hover:text-brand inline-flex items-start gap-1">
                    {d.headline}<ExternalLink className="w-3 h-3 text-slate-300 mt-0.5 shrink-0" />
                  </a>
                ) : d.headline}
              </p>
              {(d.business_impact || d.summary) && (
                <p className="text-xs text-slate-500 mt-1 line-clamp-2">{d.business_impact || d.summary}</p>
              )}
              {d.competitive_implications && (
                <p data-testid="deal-implications" className="text-xs text-slate-600 mt-1.5 bg-brand-50/50 border border-brand-100 rounded-md px-2 py-1.5">
                  <span className="text-[10px] uppercase tracking-wider font-bold text-brand mr-1">Competitive read</span>
                  {d.competitive_implications}
                </p>
              )}
              {d.products.length > 0 && (
                <div className="flex flex-wrap gap-1 mt-1.5">
                  {d.products.slice(0, 6).map((p) => (
                    <span key={p} className="text-[10px] bg-slate-100 text-slate-600 rounded px-1.5 py-0.5">{p}</span>
                  ))}
                </div>
              )}
            </div>
            );
          })}
        </div>
      )}
    </>
  );
}

// ── So What? synthesis (A1/A2/A3) ─────────────────────────────────────────────
const SYN_DAYS = [14, 30, 60, 90];

function SynthesisView({ indication }: { indication: string }) {
  const [days, setDays] = useState(30);
  const [data, setData] = useState<Synthesis | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // "My Assets" (A5) — the programs implications are written relative to.
  const [assets, setAssets] = useState<string[]>([]);
  const [assetInput, setAssetInput] = useState('');
  const [savingAssets, setSavingAssets] = useState(false);
  const [savedTick, setSavedTick] = useState(false);

  // Drop any prior brief when the scope changes so a stale indication's brief
  // can never render under a new filter.
  useEffect(() => { setData(null); setError(null); }, [indication]);

  useEffect(() => {
    void (async () => {
      try {
        const r = await getMyAssets();
        setAssets(r.assets);
        setAssetInput(r.assets.join(', '));
      } catch { /* unauthenticated or empty — ignore */ }
    })();
  }, []);

  const isAll = !indication || indication === 'ALL';

  const saveAssets = async () => {
    setSavingAssets(true);
    try {
      const parsed = assetInput.split(/[,\n]/).map((s) => s.trim()).filter(Boolean);
      const r = await setMyAssets(parsed);
      setAssets(r.assets);
      setAssetInput(r.assets.join(', '));
      setSavedTick(true);
      setTimeout(() => setSavedTick(false), 1500);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSavingAssets(false);
    }
  };

  const generate = async () => {
    setLoading(true);
    setError(null);
    try {
      setData(await synthesizeIndication(indication, days, assets));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  };

  return (
    <>
      <div className="flex flex-wrap items-center justify-between gap-3 mb-4">
        <div className="flex items-center gap-2">
          <h2 className="text-sm font-bold text-slate-700 flex items-center gap-1.5">
            <Sparkles className="w-4 h-4 text-brand" /> So What? synthesis
          </h2>
          <span className="text-xs text-slate-400">
            grounded implications for {isAll ? 'a chosen indication' : indication}
          </span>
        </div>
        <div className="flex items-center gap-2">
          <select value={days} onChange={(e) => setDays(Number(e.target.value))}
            className="border border-slate-200 rounded-md px-2 py-1.5 text-xs text-slate-600 outline-none focus:border-brand bg-white">
            {SYN_DAYS.map((d) => <option key={d} value={d}>Last {d} days</option>)}
          </select>
          <button onClick={() => void generate()} disabled={loading || isAll}
            className="flex items-center gap-1.5 px-3 py-2 rounded-md text-xs font-bold border border-brand-100 text-brand hover:bg-brand-50 disabled:opacity-50">
            <Sparkles className={`w-3.5 h-3.5 ${loading ? 'animate-pulse' : ''}`} />
            {loading ? 'Synthesizing…' : data ? 'Regenerate' : 'Generate brief'}
          </button>
        </div>
      </div>

      {/* My Assets (A5) — implications are written relative to these. */}
      <div className="bg-white border border-slate-200 rounded-xl p-4 mb-4">
        <div className="flex items-center gap-1.5 mb-2">
          <Target className="w-4 h-4 text-brand" />
          <h3 className="text-sm font-bold text-slate-700">My Assets</h3>
          <span className="text-xs text-slate-400">— implications are written relative to your programs</span>
        </div>
        <div className="flex items-center gap-2">
          <input
            value={assetInput}
            onChange={(e) => setAssetInput(e.target.value)}
            placeholder="e.g. survodutide, semaglutide, your MASH asset…  (comma-separated)"
            className="flex-1 bg-white border border-slate-200 rounded-md px-3 py-2 text-sm outline-none focus:ring-2 focus:ring-brand-100"
          />
          <button onClick={() => void saveAssets()} disabled={savingAssets}
            className="flex items-center gap-1.5 px-3 py-2 rounded-md text-xs font-bold border border-slate-200 text-slate-600 hover:text-brand disabled:opacity-50">
            {savedTick ? <Check className="w-3.5 h-3.5 text-emerald-500" /> : null}
            {savingAssets ? 'Saving…' : savedTick ? 'Saved' : 'Save'}
          </button>
        </div>
        {assets.length > 0 && (
          <div className="flex flex-wrap gap-1.5 mt-2">
            {assets.map((a) => (
              <span key={a} className="text-[11px] bg-brand/10 text-brand font-semibold rounded-full px-2 py-0.5">{a}</span>
            ))}
          </div>
        )}
      </div>

      {isAll ? (
        <div className="text-center text-sm text-slate-400 bg-white border border-slate-200 rounded-xl p-10">
          Pick a specific indication (MASH / AUD / ALD) above to synthesize its “what changed → so what” brief.
        </div>
      ) : !data && !loading && !error ? (
        <div className="text-center text-sm text-slate-400 bg-white border border-slate-200 rounded-xl p-10">
          Hit <span className="font-semibold text-slate-600">Generate brief</span> to turn recent {indication} coverage
          into KEY DEVELOPMENTS → IMPLICATIONS FOR US → RECOMMENDED ACTIONS — every claim cited.
        </div>
      ) : (
        <SoWhatPanel data={data} loading={loading} error={error} />
      )}
    </>
  );
}
