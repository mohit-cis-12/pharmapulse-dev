// News Filter — per-feed control over what news is kept vs. dropped.
//
// Five sections: include keywords (broaden), exclude keywords (drop noise),
// blocked publishers (drop domains), recency window, and the AI relevance
// filter toggle.
import { useCallback, useEffect, useState } from 'react';
import { Save, FunnelPlus, FunnelX, Ban, Clock, Sparkles } from 'lucide-react';
import { newsApi, type FilterConfig, type FilterConfigUpdate } from './api';
import { Loading, ErrorState, ChipSection } from './components';
import { Breadcrumb } from './RecipientsPage';

const RECENCY_PRESETS: { label: string; hours: number }[] = [
  { label: 'Last 24 hours', hours: 24 },
  { label: 'Last 48 hours', hours: 48 },
  { label: 'Last 3 days', hours: 72 },
  { label: 'Last 7 days', hours: 168 },
  { label: 'Last 14 days', hours: 336 },
  { label: 'Last 30 days', hours: 720 },
];

export function FilterPage({
  indication, onHome, onOpenFeed,
}: {
  indication: string;
  onHome: () => void;
  onOpenFeed: (indication: string) => void;
}) {
  const [cfg, setCfg] = useState<FilterConfig | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState(false);

  const load = useCallback(() => {
    setLoading(true);
    setError(null);
    newsApi.filterConfig(indication)
      .then(setCfg)
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  }, [indication]);

  useEffect(() => { load(); }, [load]);

  const patch = (p: Partial<FilterConfig>) => {
    setCfg((c) => (c ? { ...c, ...p } : c));
    setSaved(false);
  };

  const save = async () => {
    if (!cfg) return;
    setBusy(true);
    setError(null);
    try {
      const body: FilterConfigUpdate = {
        include_keywords: cfg.include_keywords,
        exclude_keywords: cfg.exclude_keywords,
        blocked_publishers: cfg.blocked_publishers,
        recency_hours: cfg.recency_hours,
        ai_relevance_enabled: cfg.ai_relevance_enabled,
      };
      const updated = await newsApi.saveFilterConfig(indication, body);
      setCfg(updated);
      setSaved(true);
      setTimeout(() => setSaved(false), 2500);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not save');
    } finally {
      setBusy(false);
    }
  };

  // Show the stored value as a preset even if it isn't one of the defaults.
  const recencyOptions = cfg && !RECENCY_PRESETS.some((p) => p.hours === cfg.recency_hours)
    ? [...RECENCY_PRESETS, { label: `${cfg.recency_hours} hours (custom)`, hours: cfg.recency_hours }]
    : RECENCY_PRESETS;

  return (
    <div className="flex-1 min-h-0 overflow-y-auto">
      <div className="max-w-3xl mx-auto px-8 py-8">
        <Breadcrumb indication={indication} onHome={onHome} onOpenFeed={onOpenFeed} crumb="News filter" />

        <h1 className="text-[22px] font-extrabold text-brand-dark tracking-tight mt-3">
          News Filter — {indication}
        </h1>
        <p className="text-sm text-slate-500 mt-1">
          Tune what news this feed keeps and what it drops. Applies to both
          FreshRSS and Google News ingestion.
        </p>

        {error && <ErrorState message={error} />}
        {loading && <Loading label="Loading filter…" />}

        {cfg && !loading && (
          <div className="mt-5 space-y-5">
            <ChipSection
              icon={<FunnelPlus className="w-4 h-4" />}
              title="Required topic keywords"
              hint="When set, an article is kept ONLY if its title or summary contains one of these — your therapeutic-area gate that drops off-topic news (oncology, cardiology, …). Leave empty to disable. ClinicalTrials.gov sources are exempt."
              placeholder="Add a required term (e.g. MASH, resmetirom, Madrigal)…"
              values={cfg.include_keywords}
              onChange={(v) => patch({ include_keywords: v })}
            />
            <ChipSection
              icon={<FunnelX className="w-4 h-4" />}
              title="Exclude keywords"
              hint="Drop any article whose title or summary contains one of these — kills noise (e.g. lottery, pilates, obituary, horoscope)."
              placeholder="Add a word to always drop…"
              values={cfg.exclude_keywords}
              onChange={(v) => patch({ exclude_keywords: v })}
            />
            <ChipSection
              icon={<Ban className="w-4 h-4" />}
              title="Blocked publishers"
              hint="Drop any article from these domains. Pre-filled with known non-news sites — add or remove as you like."
              placeholder="Add a domain to block… (e.g. youtube.com)"
              values={cfg.blocked_publishers}
              onChange={(v) => patch({ blocked_publishers: v })}
            />

            {/* Recency window */}
            <div className="bg-white border border-slate-200 rounded-xl overflow-hidden">
              <div className="px-5 py-3 bg-brand-50 flex items-center gap-2">
                <span className="text-brand"><Clock className="w-4 h-4" /></span>
                <div>
                  <h3 className="text-[14px] font-bold text-brand-dark">Recency window</h3>
                  <p className="text-[12px] text-slate-500">
                    Drop news older than this. Widen it so older relevant news isn't lost.
                  </p>
                </div>
              </div>
              <div className="p-5">
                <select
                  value={cfg.recency_hours}
                  onChange={(e) => patch({ recency_hours: Number(e.target.value) })}
                  className="w-full text-sm border border-slate-200 rounded-md px-3 py-2 outline-none focus:border-brand bg-white"
                >
                  {recencyOptions.map((o) => (
                    <option key={o.hours} value={o.hours}>{o.label}</option>
                  ))}
                </select>
              </div>
            </div>

            {/* AI relevance toggle */}
            <div className="bg-white border border-slate-200 rounded-xl overflow-hidden">
              <div className="px-5 py-3 bg-brand-50 flex items-center gap-2">
                <span className="text-brand"><Sparkles className="w-4 h-4" /></span>
                <div>
                  <h3 className="text-[14px] font-bold text-brand-dark">AI relevance filter</h3>
                  <p className="text-[12px] text-slate-500">
                    An AI safety-net that drops borderline-irrelevant news after enrichment.
                  </p>
                </div>
              </div>
              <div className="p-5">
                <label className="flex items-center gap-3 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={cfg.ai_relevance_enabled}
                    onChange={(e) => patch({ ai_relevance_enabled: e.target.checked })}
                    className="w-4 h-4 accent-brand"
                  />
                  <span className="text-[13px] text-slate-700">
                    {cfg.ai_relevance_enabled
                      ? 'On — the AI may drop articles it judges off-topic.'
                      : 'Off — only your keyword and exclude rules decide; the AI never drops news.'}
                  </span>
                </label>
              </div>
            </div>

            {/* Save */}
            <div className="flex items-center justify-end gap-3">
              {saved && <span className="text-[13px] text-emerald-600 font-medium">Saved ✓</span>}
              <button
                onClick={save}
                disabled={busy}
                className="flex items-center gap-1.5 px-5 py-2.5 text-[13px] font-bold rounded-lg bg-brand text-white hover:bg-brand-hover disabled:opacity-40"
              >
                <Save className="w-3.5 h-3.5" /> {busy ? 'Saving…' : 'Save Filter'}
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

