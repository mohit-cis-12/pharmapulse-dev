// Source Manager — view, add, edit, test and (de)activate the monitored URLs.
//
// Lists every source the 30-min monitor crawls (company pages + ClinicalTrials
// API queries), shows per-source health, and lets you fix a URL, change its
// feed / recency / AI model, pause/activate it, or crawl it right now.
import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Database, Plus, Play, Pause, Pencil, Save, X, Globe, FlaskConical, RefreshCw,
  AlertTriangle,
} from 'lucide-react';
import {
  newsApi, type Source, type SourceStatusT, type SourceUpdate, type SourceHealth,
} from './api';
import { Loading, ErrorState } from './components';
import { Breadcrumb } from './RecipientsPage';

// Offline fallback only — the live list comes from the registry (useFeedKeys).
// Mirrors the seeded defaults so the pickers still work if /therapy-areas is
// unreachable; matches the fallback pattern used elsewhere in the app.
const FALLBACK_FEEDS = ['MASH', 'AUD', 'ALD'];

// Process-local cache so the registry is fetched once across all the pickers.
let _feedKeysCache: string[] | null = null;

/** The live feed keys from the therapy-area registry (enabled, non-deprecated,
    ordered by position). Falls back to the seeded defaults until the fetch
    resolves / if it fails — so a newly onboarded indication (e.g. BC_HRP) shows
    up in every source picker with no code change. */
function useFeedKeys(): string[] {
  const [feeds, setFeeds] = useState<string[]>(_feedKeysCache ?? FALLBACK_FEEDS);
  useEffect(() => {
    if (_feedKeysCache) { setFeeds(_feedKeysCache); return; }
    let alive = true;
    newsApi.listTherapyAreas()
      .then((tas) => {
        const keys = tas
          .filter((t) => t.enabled && t.status !== 'deprecated')
          .sort((a, b) => (a.position ?? 0) - (b.position ?? 0))
          .map((t) => t.key);
        _feedKeysCache = keys.length ? keys : FALLBACK_FEEDS;
        if (alive) setFeeds(_feedKeysCache);
      })
      .catch(() => { /* keep the fallback */ });
    return () => { alive = false; };
  }, []);
  return feeds;
}
const STATUS_STYLE: Record<SourceStatusT, string> = {
  active: 'bg-emerald-50 text-emerald-700 border-emerald-200',
  degraded: 'bg-amber-50 text-amber-700 border-amber-200',
  failed: 'bg-red-50 text-red-700 border-red-200',
  paused: 'bg-slate-100 text-slate-500 border-slate-200',
};

const cfgStr = (s: Source, k: string): string => {
  const v = s.scrapegraph_config?.[k];
  return v == null ? '' : String(v);
};
const isCT = (s: Source) => s.url.includes('clinicaltrials.gov');

/** The indication feeds a source supplies. Prefers the authoritative feed_keys
    (source_feeds plane); falls back to the legacy single scrapegraph_config.feed_key
    for sources not yet migrated, so older rows still display a feed. */
const feedsOf = (s: Source): string[] =>
  s.feed_keys && s.feed_keys.length
    ? s.feed_keys
    : (cfgStr(s, 'feed_key') ? [cfgStr(s, 'feed_key')] : []);

/** Toggle-chip multi-select for indication feeds — a source can feed several. */
function FeedMultiSelect({
  feeds, selected, onChange,
}: {
  feeds: string[];
  selected: string[];
  onChange: (next: string[]) => void;
}) {
  const toggle = (f: string) =>
    onChange(selected.includes(f) ? selected.filter((x) => x !== f) : [...selected, f]);
  return (
    <div className="flex flex-wrap gap-1.5">
      {feeds.map((f) => {
        const on = selected.includes(f);
        return (
          <button
            type="button" key={f} onClick={() => toggle(f)}
            aria-pressed={on}
            className={`text-[11px] font-semibold px-2.5 py-1 rounded-full border transition-colors ${
              on
                ? 'bg-brand text-white border-brand'
                : 'bg-white text-slate-600 border-slate-200 hover:border-brand'
            }`}
          >
            {f}
          </button>
        );
      })}
      {feeds.length === 0 && <span className="text-[11px] text-slate-400">No indications registered</span>}
    </div>
  );
}

export function SourcesPage({
  indication, onHome, onOpenFeed,
}: {
  indication: string;
  onHome: () => void;
  onOpenFeed: (indication: string) => void;
}) {
  const [items, setItems] = useState<Source[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [statusFilter, setStatusFilter] = useState('');
  const [feedFilter, setFeedFilter] = useState('');
  const [q, setQ] = useState('');
  const [adding, setAdding] = useState(false);
  const [health, setHealth] = useState<SourceHealth | null>(null);
  const [checking, setChecking] = useState(false);
  const [checkMsg, setCheckMsg] = useState<string | null>(null);
  const feeds = useFeedKeys();

  const PAGE = 200;

  const load = useCallback(() => {
    setLoading(true);
    setError(null);
    // Only the monitored (scrapy/CT) sources — the legacy RSS feeds are hidden.
    newsApi.listSources({ status: statusFilter || undefined, method: 'scrapy', limit: PAGE, offset: 0 })
      .then((r) => { setItems(r.items); setTotal(r.total); })
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  }, [statusFilter]);

  const loadMore = () => {
    setLoadingMore(true);
    newsApi.listSources({ status: statusFilter || undefined, method: 'scrapy', limit: PAGE, offset: items.length })
      .then((r) => setItems((xs) => [...xs, ...r.items]))
      .catch((e) => setError(e.message))
      .finally(() => setLoadingMore(false));
  };

  useEffect(() => { load(); }, [load]);

  const loadHealth = useCallback(() => {
    newsApi.sourceHealth().then(setHealth).catch(() => { /* non-fatal */ });
  }, []);
  useEffect(() => { loadHealth(); }, [loadHealth]);

  const runCheck = async () => {
    setChecking(true);
    setCheckMsg(null);
    try {
      const r = await newsApi.runSourceHealthCheck();
      setCheckMsg(
        r.notified
          ? `${r.newly} newly flagged, ${r.recovered} recovered — alert sent.`
          : 'No changes since the last check.',
      );
      loadHealth();
      load();
    } catch (e) {
      setCheckMsg((e as Error).message);
    } finally {
      setChecking(false);
    }
  };

  const patchLocal = (updated: Source) =>
    setItems((xs) => xs.map((s) => (s.id === updated.id ? updated : s)));

  const counts = useMemo(() => {
    const c: Record<string, number> = { active: 0, degraded: 0, failed: 0, paused: 0 };
    for (const s of items) c[s.status] = (c[s.status] ?? 0) + 1;
    return c;
  }, [items]);

  const visible = items.filter((s) => {
    if (feedFilter && !feedsOf(s).includes(feedFilter)) return false;
    if (q && !`${s.name} ${s.url}`.toLowerCase().includes(q.toLowerCase())) return false;
    return true;
  });

  return (
    <div className="flex-1 min-h-0 overflow-y-auto">
      <div className="max-w-5xl mx-auto px-8 py-8">
        <Breadcrumb indication={indication} onHome={onHome} onOpenFeed={onOpenFeed} crumb="Source manager" />

        <div className="flex items-center justify-between mt-3">
          <div>
            <h1 className="text-[22px] font-extrabold text-brand-dark tracking-tight flex items-center gap-2">
              <Database className="w-5 h-5 text-brand" /> Source Manager
            </h1>
            <p className="text-sm text-slate-500 mt-1">
              Every URL the monitor crawls every 30 minutes. Fix a URL, change its
              feed or AI model, pause it, or crawl it now.
            </p>
          </div>
          <button
            onClick={() => setAdding((v) => !v)}
            className="flex items-center gap-1.5 px-4 py-2 text-[13px] font-bold rounded-lg bg-brand text-white hover:bg-brand-hover shrink-0"
          >
            <Plus className="w-4 h-4" /> Add source
          </button>
        </div>

        {/* Health summary — real counts across ALL monitored sources */}
        <div className="flex flex-wrap items-center gap-2 mt-4">
          {(['active', 'degraded', 'failed'] as SourceStatusT[]).map((st) => (
            <span key={st}
              className={`text-[12px] font-semibold px-3 py-1 rounded-full border ${STATUS_STYLE[st]}`}>
              {health?.counts?.[st] ?? counts[st] ?? 0} {st}
            </span>
          ))}
          <span className="text-[12px] font-semibold px-3 py-1 rounded-full border bg-amber-50 text-amber-700 border-amber-200">
            {health?.counts?.stale ?? 0} stale
          </span>
          <span className="text-[12px] font-semibold px-3 py-1 rounded-full border bg-brand-50 text-brand border-brand-100">
            {total} monitored
          </span>
          {health && health.unhealthy.length > 0 && (
            <span className="text-[12px] font-bold px-3 py-1 rounded-full border bg-red-50 text-red-700 border-red-200 flex items-center gap-1">
              <AlertTriangle className="w-3.5 h-3.5" /> {health.unhealthy.length} need attention
            </span>
          )}
          <button
            onClick={runCheck}
            disabled={checking}
            className="ml-auto flex items-center gap-1.5 px-3 py-1.5 text-[12px] font-semibold rounded-lg border border-slate-200 text-slate-600 hover:text-brand disabled:opacity-50"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${checking ? 'animate-spin' : ''}`} /> Run health check
          </button>
        </div>
        {checkMsg && <p className="text-[11px] text-slate-500 mt-1">{checkMsg}</p>}
        <p className="text-[11px] text-slate-400 mt-1">
          Health counts span all monitored sources. The monitor also emails/Slacks the moment a source breaks.
        </p>

        {/* Filters */}
        <div className="flex flex-wrap items-center gap-2 mt-4">
          <input
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="Search name or URL…"
            className="flex-1 min-w-[200px] text-sm border border-slate-200 rounded-md px-3 py-2 outline-none focus:border-brand"
          />
          <select value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)}
            className="text-sm border border-slate-200 rounded-md px-3 py-2 bg-white outline-none focus:border-brand">
            <option value="">All statuses</option>
            <option value="active">Active</option>
            <option value="degraded">Degraded</option>
            <option value="failed">Failed</option>
            <option value="paused">Paused</option>
          </select>
          <select value={feedFilter} onChange={(e) => setFeedFilter(e.target.value)}
            className="text-sm border border-slate-200 rounded-md px-3 py-2 bg-white outline-none focus:border-brand">
            <option value="">All feeds</option>
            {feeds.map((f) => <option key={f} value={f}>{f}</option>)}
          </select>
          <button onClick={load}
            className="flex items-center gap-1.5 px-3 py-2 text-[13px] font-semibold rounded-md border border-slate-200 text-slate-600 hover:bg-slate-50">
            <RefreshCw className="w-3.5 h-3.5" /> Refresh
          </button>
        </div>

        {adding && <AddSource defaultFeed={indication} onAdded={(s) => { setItems((xs) => [s, ...xs]); setAdding(false); }} onCancel={() => setAdding(false)} />}

        {error && <ErrorState message={error} />}
        {loading && <Loading label="Loading sources…" />}

        {!loading && (
          <>
            <p className="text-[12px] text-slate-400 mt-4">
              {visible.length} shown · {items.length} of {total} loaded
            </p>
            <div className="mt-2 space-y-2">
              {visible.map((s) => (
                <SourceRow key={s.id} source={s} onChanged={patchLocal} />
              ))}
            </div>
            {items.length < total && (
              <div className="flex justify-center mt-4">
                <button
                  onClick={loadMore}
                  disabled={loadingMore}
                  className="px-5 py-2 text-[13px] font-semibold rounded-lg border border-slate-200 text-slate-600 hover:bg-slate-50 disabled:opacity-40"
                >
                  {loadingMore ? 'Loading…' : `Load more (${total - items.length} left)`}
                </button>
              </div>
            )}
          </>
        )}
      </div>
    </div>
  );
}

function SourceRow({ source, onChanged }: { source: Source; onChanged: (s: Source) => void }) {
  const [editing, setEditing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [toast, setToast] = useState('');
  const [err, setErr] = useState('');

  const flash = (m: string) => { setToast(m); setTimeout(() => setToast(''), 2200); };

  const act = async (fn: () => Promise<Source | { queued: boolean }>, ok: string) => {
    setBusy(true); setErr('');
    try {
      const r = await fn();
      if (r && 'id' in (r as Source)) onChanged(r as Source);
      flash(ok);
    } catch (e) { setErr(e instanceof Error ? e.message : 'Failed'); }
    finally { setBusy(false); }
  };

  const feedKeys = feedsOf(source);
  const kind = isCT(source) ? 'CT.gov API' : 'listing';

  return (
    <div className="bg-white border border-slate-200 rounded-xl">
      <div className="flex items-center gap-3 px-4 py-3">
        <span className="text-slate-400">{isCT(source) ? <FlaskConical className="w-4 h-4" /> : <Globe className="w-4 h-4" />}</span>
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2">
            <span className="text-[13px] font-semibold text-slate-800 truncate">{source.name}</span>
            <span className={`text-[10px] font-bold px-2 py-0.5 rounded-full border ${STATUS_STYLE[source.status]}`}>{source.status}</span>
            {feedKeys.length === 0 ? (
              <span className="text-[10px] font-semibold px-2 py-0.5 rounded-full bg-slate-50 text-slate-400 border border-slate-200">—</span>
            ) : (
              feedKeys.map((f) => (
                <span key={f} className="text-[10px] font-semibold px-2 py-0.5 rounded-full bg-brand-50 text-brand border border-brand-100">{f}</span>
              ))
            )}
            <span className="text-[10px] text-slate-400">{kind}</span>
          </div>
          <a href={source.url} target="_blank" rel="noreferrer"
            className="block text-[11px] text-slate-400 truncate hover:text-brand hover:underline">{source.url}</a>
        </div>
        <div className="flex items-center gap-1.5 shrink-0">
          {toast && <span className="text-[12px] text-emerald-600 font-medium">{toast}</span>}
          <button title="Crawl now" disabled={busy}
            onClick={() => act(() => newsApi.scrapeSource(source.id), 'Queued ✓')}
            className="p-1.5 rounded-md text-slate-500 hover:bg-emerald-50 hover:text-emerald-600 disabled:opacity-40">
            <Play className="w-4 h-4" />
          </button>
          {source.status === 'paused' ? (
            <button title="Activate" disabled={busy}
              onClick={() => act(() => newsApi.setSourceStatus(source.id, 'active'), 'Active ✓')}
              className="p-1.5 rounded-md text-slate-500 hover:bg-emerald-50 hover:text-emerald-600 disabled:opacity-40">
              <Play className="w-4 h-4" />
            </button>
          ) : (
            <button title="Pause" disabled={busy}
              onClick={() => act(() => newsApi.setSourceStatus(source.id, 'paused'), 'Paused ✓')}
              className="p-1.5 rounded-md text-slate-500 hover:bg-slate-100 disabled:opacity-40">
              <Pause className="w-4 h-4" />
            </button>
          )}
          <button title="Edit" onClick={() => setEditing((v) => !v)}
            className="p-1.5 rounded-md text-slate-500 hover:bg-brand-50 hover:text-brand">
            {editing ? <X className="w-4 h-4" /> : <Pencil className="w-4 h-4" />}
          </button>
        </div>
      </div>
      {source.consecutive_failures > 0 && !editing && (
        <p className="px-4 pb-2 -mt-1 text-[11px] text-amber-600">
          {source.consecutive_failures} consecutive failure{source.consecutive_failures > 1 ? 's' : ''} — the URL may be wrong; edit it.
        </p>
      )}
      {err && <p className="px-4 pb-2 text-[11px] text-red-600">{err}</p>}
      {editing && <EditPanel source={source} onSaved={(s) => { onChanged(s); setEditing(false); flash('Saved ✓'); }} />}
    </div>
  );
}

function EditPanel({ source, onSaved }: { source: Source; onSaved: (s: Source) => void }) {
  const cfg = source.scrapegraph_config ?? {};
  const feeds = useFeedKeys();
  const [url, setUrl] = useState(source.url);
  const [selectedFeeds, setSelectedFeeds] = useState<string[]>(feedsOf(source));
  const [recency, setRecency] = useState(cfgStr(source, 'recency_hours') || '72');
  const [forceBrowser, setForceBrowser] = useState(cfg['force_browser'] === true);
  const [provider, setProvider] = useState(cfgStr(source, 'provider'));
  const [model, setModel] = useState(cfgStr(source, 'model'));
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState('');

  const save = async () => {
    setBusy(true); setErr('');
    try {
      const newCfg: Record<string, unknown> = { ...cfg };
      newCfg['recency_hours'] = Number(recency) || 72;
      newCfg['force_browser'] = forceBrowser;
      if (provider) newCfg['provider'] = provider; else delete newCfg['provider'];
      if (model) newCfg['model'] = model; else delete newCfg['model'];
      // feed_keys drives the source_feeds links; the API mirrors the primary back
      // into scrapegraph_config.feed_key + therapy_areas for legacy readers.
      const body: SourceUpdate = {
        url: url.trim(),
        feed_keys: selectedFeeds,
        scrapegraph_config: newCfg,
      };
      const updated = await newsApi.updateSource(source.id, body);
      onSaved(updated);
    } catch (e) { setErr(e instanceof Error ? e.message : 'Could not save'); }
    finally { setBusy(false); }
  };

  return (
    <div className="border-t border-slate-100 bg-slate-50/60 px-4 py-4 space-y-3">
      <div>
        <label className="text-[11px] font-semibold text-slate-500">URL</label>
        <input value={url} onChange={(e) => setUrl(e.target.value)}
          className="mt-1 w-full text-[13px] border border-slate-200 rounded-md px-3 py-2 outline-none focus:border-brand font-mono" />
      </div>
      <div>
        <label className="text-[11px] font-semibold text-slate-500">Feeds — tap to assign this source to one or more indications</label>
        <div className="mt-1.5">
          <FeedMultiSelect feeds={feeds} selected={selectedFeeds} onChange={setSelectedFeeds} />
        </div>
      </div>
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
        <div>
          <label className="text-[11px] font-semibold text-slate-500">Recency (h)</label>
          <input value={recency} onChange={(e) => setRecency(e.target.value)} inputMode="numeric"
            className="mt-1 w-full text-[13px] border border-slate-200 rounded-md px-2 py-2 outline-none focus:border-brand" />
        </div>
        <label className="flex items-end gap-2 pb-2 cursor-pointer">
          <input type="checkbox" checked={forceBrowser} onChange={(e) => setForceBrowser(e.target.checked)} className="accent-brand w-4 h-4" />
          <span className="text-[12px] text-slate-600">Force browser (JS site)</span>
        </label>
      </div>
      <div className="grid grid-cols-2 gap-3">
        <div>
          <label className="text-[11px] font-semibold text-slate-500">AI model override — provider</label>
          <select value={provider} onChange={(e) => setProvider(e.target.value)}
            className="mt-1 w-full text-[13px] border border-slate-200 rounded-md px-2 py-2 bg-white outline-none focus:border-brand">
            <option value="">Use global scrape model</option>
            <option value="openai">OpenAI / compatible</option>
            <option value="ollama">Local (Ollama)</option>
            <option value="anthropic">Anthropic</option>
            <option value="gemini">Gemini</option>
            <option value="deepseek">DeepSeek</option>
          </select>
        </div>
        <div>
          <label className="text-[11px] font-semibold text-slate-500">AI model name (optional)</label>
          <input value={model} onChange={(e) => setModel(e.target.value)} placeholder="e.g. gpt-4o-mini · gemma3:4b"
            className="mt-1 w-full text-[13px] border border-slate-200 rounded-md px-2 py-2 outline-none focus:border-brand font-mono" />
        </div>
      </div>
      {err && <p className="text-[12px] text-red-600">{err}</p>}
      <div className="flex justify-end">
        <button onClick={save} disabled={busy}
          className="flex items-center gap-1.5 px-4 py-2 text-[13px] font-bold rounded-lg bg-brand text-white hover:bg-brand-hover disabled:opacity-40">
          <Save className="w-3.5 h-3.5" /> {busy ? 'Saving…' : 'Save'}
        </button>
      </div>
    </div>
  );
}

function AddSource({ onAdded, onCancel, defaultFeed }: {
  onAdded: (s: Source) => void; onCancel: () => void; defaultFeed?: string;
}) {
  const feeds = useFeedKeys();
  const [name, setName] = useState('');
  const [url, setUrl] = useState('');
  const [selectedFeeds, setSelectedFeeds] = useState<string[]>(defaultFeed ? [defaultFeed] : []);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState('');

  const add = async () => {
    if (!url.trim()) { setErr('URL is required.'); return; }
    setBusy(true); setErr('');
    try {
      const created = await newsApi.createSource({
        name: name.trim() || url.trim(),
        url: url.trim(),
        source_type: url.includes('clinicaltrials.gov') ? 'clinical' : 'company',
        scraping_method: 'scrapy',
        trust_score: 7,
        feed_keys: selectedFeeds,
        scrapegraph_config: {
          mode: 'auto', recency_hours: 72,
          kind: url.includes('clinicaltrials.gov') ? 'clinicaltrials' : 'listing',
        },
      });
      onAdded(created);
    } catch (e) { setErr(e instanceof Error ? e.message : 'Could not add'); }
    finally { setBusy(false); }
  };

  return (
    <div className="mt-4 bg-brand-50/40 border border-brand-100 rounded-xl p-4 space-y-3">
      <input value={name} onChange={(e) => setName(e.target.value)} placeholder="Name (optional)"
        className="w-full text-[13px] border border-slate-200 rounded-md px-3 py-2 outline-none focus:border-brand" />
      <div>
        <label className="text-[11px] font-semibold text-slate-500">Feeds — tap to assign this source to one or more indications</label>
        <div className="mt-1.5">
          <FeedMultiSelect feeds={feeds} selected={selectedFeeds} onChange={setSelectedFeeds} />
        </div>
      </div>
      <input value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://company.com/news  ·  or a clinicaltrials.gov/search?term=… URL"
        className="w-full text-[13px] border border-slate-200 rounded-md px-3 py-2 outline-none focus:border-brand font-mono" />
      {err && <p className="text-[12px] text-red-600">{err}</p>}
      <div className="flex justify-end gap-2">
        <button onClick={onCancel} className="px-4 py-2 text-[13px] font-semibold rounded-lg border border-slate-200 text-slate-600 hover:bg-slate-50">Cancel</button>
        <button onClick={add} disabled={busy}
          className="flex items-center gap-1.5 px-4 py-2 text-[13px] font-bold rounded-lg bg-brand text-white hover:bg-brand-hover disabled:opacity-40">
          <Plus className="w-3.5 h-3.5" /> {busy ? 'Adding…' : 'Add source'}
        </button>
      </div>
    </div>
  );
}
