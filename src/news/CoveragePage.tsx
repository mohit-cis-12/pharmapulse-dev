// Coverage & Materiality console — the tick UI that defines what each feed
// shows. Edits the criteria of saved "lens" views (Phase 2). Single shared
// config per feed (no per-user overlays in v1).
import { useCallback, useEffect, useMemo, useState } from 'react';
import { Plus, Trash2, Save, Star, Check } from 'lucide-react';
import {
  newsApi, type FeedView, type FeedCriteria, type CriteriaOptions,
} from './api';
import { Loading, ErrorState, prettyEvent } from './components';
import { Breadcrumb } from './RecipientsPage';

const RECENCY_OPTS: { label: string; value: number | null }[] = [
  { label: 'Any time', value: null },
  { label: 'Last 24 hours', value: 24 },
  { label: 'Last 48 hours', value: 48 },
  { label: 'Last 3 days', value: 72 },
  { label: 'Last 7 days', value: 168 },
  { label: 'Last 14 days', value: 336 },
  { label: 'Last 30 days', value: 720 },
];

const emptyCriteria: FeedCriteria = {
  content_types: [], event_types: [], source_tiers: [], priority: [],
  min_materiality: 0, recency_hours: null, hide_undated: false,
  exclude_mention_only: false,
};

export function CoveragePage({
  indication, onHome, onOpenFeed,
}: {
  indication: string;
  onHome: () => void;
  onOpenFeed: (indication: string) => void;
}) {
  const [views, setViews] = useState<FeedView[]>([]);
  const [options, setOptions] = useState<CriteriaOptions | null>(null);
  const [selectedId, setSelectedId] = useState<string>('');
  const [draft, setDraft] = useState<FeedView | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);

  const load = useCallback(() => {
    setLoading(true);
    setError(null);
    Promise.all([newsApi.feedViews(indication), newsApi.criteriaOptions(indication)])
      .then(([vs, opts]) => {
        setViews(vs);
        setOptions(opts);
        const keep = vs.find((v) => v.id === selectedId) ?? vs.find((v) => v.is_default) ?? vs[0];
        if (keep) { setSelectedId(keep.id); setDraft(structuredClone(keep)); }
      })
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [indication]);

  useEffect(() => { load(); }, [load]);

  const select = (v: FeedView) => {
    setSelectedId(v.id);
    setDraft(structuredClone(v));
    setSaved(false);
  };

  const crit: FeedCriteria = useMemo(
    () => ({ ...emptyCriteria, ...(draft?.criteria ?? {}) }), [draft],
  );
  const patchCrit = (p: Partial<FeedCriteria>) => {
    if (!draft) return;
    setDraft({ ...draft, criteria: { ...crit, ...p } });
    setSaved(false);
  };
  const toggleIn = <T,>(arr: T[] | undefined, val: T): T[] => {
    const set = new Set(arr ?? []);
    set.has(val) ? set.delete(val) : set.add(val);
    return [...set];
  };

  const save = async () => {
    if (!draft) return;
    setSaving(true);
    setError(null);
    try {
      const updated = draft.id
        ? await newsApi.updateFeedView(indication, draft.id, {
            name: draft.name, criteria: draft.criteria, is_default: draft.is_default,
          })
        : await newsApi.createFeedView(indication, {
            name: draft.name, criteria: draft.criteria, is_default: draft.is_default,
          });
      setSaved(true);
      setTimeout(() => setSaved(false), 2500);
      setSelectedId(updated.id);
      // reload list to reflect default flips / new view
      const vs = await newsApi.feedViews(indication);
      setViews(vs);
      setDraft(structuredClone(vs.find((v) => v.id === updated.id) ?? updated));
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not save');
    } finally {
      setSaving(false);
    }
  };

  const newView = () => {
    setSelectedId('');
    setDraft({
      id: '', feed_key: indication, name: 'New view', is_default: false,
      is_system: false, position: 999, criteria: structuredClone(emptyCriteria),
    });
    setSaved(false);
  };

  const remove = async (v: FeedView) => {
    if (v.is_system || !v.id) return;
    if (!confirm(`Delete view "${v.name}"?`)) return;
    try {
      await newsApi.deleteFeedView(indication, v.id);
      const vs = await newsApi.feedViews(indication);
      setViews(vs);
      const next = vs.find((x) => x.is_default) ?? vs[0];
      if (next) select(next); else setDraft(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not delete');
    }
  };

  if (loading) return <Shell indication={indication} onHome={onHome} onOpenFeed={onOpenFeed}><Loading label="Loading coverage…" /></Shell>;
  if (error && !draft) return <Shell indication={indication} onHome={onHome} onOpenFeed={onOpenFeed}><ErrorState message={error} /></Shell>;

  return (
    <Shell indication={indication} onHome={onHome} onOpenFeed={onOpenFeed}>
      <div className="grid grid-cols-[240px_1fr] gap-6">
        {/* View list */}
        <div>
          <div className="flex items-center justify-between mb-2">
            <span className="text-[11px] uppercase tracking-wider font-bold text-slate-400">Lenses</span>
            <button onClick={newView} className="text-brand hover:text-brand-dark" title="New view">
              <Plus className="w-4 h-4" />
            </button>
          </div>
          <div className="space-y-1">
            {views.map((v) => (
              <button
                key={v.id}
                onClick={() => select(v)}
                className={`w-full text-left px-3 py-2 rounded-lg text-[13px] font-semibold flex items-center justify-between gap-2 ${
                  selectedId === v.id ? 'bg-brand text-white' : 'bg-white text-slate-600 hover:bg-brand-50'
                }`}
              >
                <span className="truncate flex items-center gap-1.5">
                  {v.is_default && <Star className={`w-3 h-3 ${selectedId === v.id ? 'text-white' : 'text-amber-400'}`} fill="currentColor" />}
                  {v.name}
                </span>
                {!v.is_system && (
                  <Trash2
                    onClick={(e) => { e.stopPropagation(); remove(v); }}
                    className={`w-3.5 h-3.5 shrink-0 ${selectedId === v.id ? 'text-white/70 hover:text-white' : 'text-slate-300 hover:text-rose-500'}`}
                  />
                )}
              </button>
            ))}
            {draft && !draft.id && (
              <div className="px-3 py-2 rounded-lg text-[13px] font-semibold bg-brand text-white">New view…</div>
            )}
          </div>
        </div>

        {/* Editor */}
        {draft && options && (
          <div className="bg-white border border-slate-200 rounded-xl p-5">
            <div className="flex items-center gap-3 mb-4">
              <input
                value={draft.name}
                disabled={draft.is_system}
                onChange={(e) => { setDraft({ ...draft, name: e.target.value }); setSaved(false); }}
                className="flex-1 text-lg font-bold text-slate-800 border-b border-transparent focus:border-brand outline-none disabled:text-slate-500"
              />
              <label className="flex items-center gap-1.5 text-[12px] font-semibold text-slate-500">
                <input
                  type="checkbox"
                  checked={draft.is_default}
                  onChange={(e) => { setDraft({ ...draft, is_default: e.target.checked }); setSaved(false); }}
                />
                Default lens
              </label>
            </div>
            {draft.is_system && (
              <p className="text-[12px] text-amber-600 bg-amber-50 border border-amber-100 rounded-md px-2.5 py-1.5 mb-4">
                System preset — you can tune its criteria; it can't be renamed or deleted.
              </p>
            )}

            <Section title="Content type" hint="What kinds of items appear">
              <ChipRow
                options={options.content_types.map((c) => ({ value: c.value, label: c.label }))}
                selected={crit.content_types ?? []}
                onToggle={(v) => patchCrit({ content_types: toggleIn(crit.content_types, v as string) })}
              />
            </Section>

            <Section title="Relevance" hint="Drop off-topic / passing mentions">
              <Toggle
                label="On-topic only (hide exclusion-criteria & passing mentions)"
                checked={!!crit.exclude_mention_only}
                onChange={(b) => patchCrit({ exclude_mention_only: b })}
              />
            </Section>

            <Section title="Materiality" hint={`Only show items scoring ≥ ${crit.min_materiality ?? 0}`}>
              <div className="flex items-center gap-3">
                <input
                  type="range" min={0} max={100} step={5}
                  value={crit.min_materiality ?? 0}
                  onChange={(e) => patchCrit({ min_materiality: Number(e.target.value) })}
                  className="flex-1 accent-brand"
                />
                <span className="text-[13px] font-bold tabular-nums text-slate-700 w-8">{crit.min_materiality ?? 0}</span>
              </div>
            </Section>

            <Section title="Priority" hint="Enrichment's importance band">
              <ChipRow
                options={options.priorities.map((p) => ({ value: p, label: p }))}
                selected={crit.priority ?? []}
                onToggle={(v) => patchCrit({ priority: toggleIn(crit.priority, v as string) })}
              />
            </Section>

            <Section title="Event type" hint="Kind of development (empty = all)">
              <ChipRow
                wrap
                options={options.event_types.map((e) => ({ value: e, label: prettyEvent(e) }))}
                selected={crit.event_types ?? []}
                onToggle={(v) => patchCrit({ event_types: toggleIn(crit.event_types, v as string) })}
              />
            </Section>

            <Section title="Source trust" hint="Primary vs aggregator">
              <ChipRow
                options={options.source_tiers.map((t) => ({ value: String(t.value), label: t.label }))}
                selected={(crit.source_tiers ?? []).map(String)}
                onToggle={(v) => patchCrit({ source_tiers: toggleIn(crit.source_tiers, Number(v)) })}
              />
            </Section>

            <Section title="Recency & dating">
              <div className="flex items-center gap-4 flex-wrap">
                <select
                  value={crit.recency_hours ?? ''}
                  onChange={(e) => patchCrit({ recency_hours: e.target.value === '' ? null : Number(e.target.value) })}
                  className="text-[13px] border border-slate-200 rounded-md px-2 py-1.5 outline-none focus:border-brand"
                >
                  {RECENCY_OPTS.map((o) => (
                    <option key={String(o.value)} value={o.value ?? ''}>{o.label}</option>
                  ))}
                </select>
                <Toggle label="Hide undated items" checked={!!crit.hide_undated} onChange={(b) => patchCrit({ hide_undated: b })} />
              </div>
            </Section>

            <div className="flex items-center gap-3 mt-5 pt-4 border-t border-slate-100">
              <button
                onClick={save}
                disabled={saving}
                className="flex items-center gap-1.5 px-4 py-2 bg-brand text-white text-[13px] font-semibold rounded-lg hover:bg-brand-dark disabled:opacity-60"
              >
                {saved ? <Check className="w-4 h-4" /> : <Save className="w-4 h-4" />}
                {saved ? 'Saved' : saving ? 'Saving…' : draft.id ? 'Save changes' : 'Create view'}
              </button>
              <button onClick={() => onOpenFeed(indication)} className="text-[13px] font-semibold text-slate-500 hover:text-brand">
                Preview in feed →
              </button>
              {error && <span className="text-[12px] text-rose-500">{error}</span>}
            </div>
          </div>
        )}
      </div>
    </Shell>
  );
}

function Shell({
  indication, onHome, onOpenFeed, children,
}: {
  indication: string; onHome: () => void; onOpenFeed: (i: string) => void; children: React.ReactNode;
}) {
  return (
    <div className="flex-1 min-h-0 overflow-y-auto">
      <div className="max-w-4xl mx-auto px-8 py-8">
        <Breadcrumb indication={indication} onHome={onHome} onOpenFeed={onOpenFeed} crumb="Coverage & materiality" />
        <h1 className="text-2xl font-extrabold text-brand-dark tracking-tight mb-1">Coverage &amp; materiality — {indication}</h1>
        <p className="text-sm text-slate-500 mb-6 max-w-2xl">
          Tick what each lens shows. The feed grades every item 0-100 for materiality and tags whether your
          topic is the article's subject; these lenses turn that into what you see — no hardcoded rules.
        </p>
        {children}
      </div>
    </div>
  );
}

function Section({ title, hint, children }: { title: string; hint?: string; children: React.ReactNode }) {
  return (
    <div className="py-3 border-b border-slate-50 last:border-0">
      <div className="flex items-baseline gap-2 mb-2">
        <span className="text-[13px] font-bold text-slate-700">{title}</span>
        {hint && <span className="text-[11px] text-slate-400">{hint}</span>}
      </div>
      {children}
    </div>
  );
}

function ChipRow({
  options, selected, onToggle, wrap,
}: {
  options: { value: string; label: string }[];
  selected: string[];
  onToggle: (v: string) => void;
  wrap?: boolean;
}) {
  return (
    <div className={`flex gap-1.5 ${wrap ? 'flex-wrap' : 'flex-wrap'}`}>
      {options.map((o) => {
        const on = selected.includes(o.value);
        return (
          <button
            key={o.value}
            onClick={() => onToggle(o.value)}
            className={`px-2.5 py-1 rounded-full text-[12px] font-semibold border capitalize transition-colors ${
              on ? 'bg-brand text-white border-brand' : 'bg-white text-slate-600 border-slate-200 hover:border-brand'
            }`}
          >
            {o.label}
          </button>
        );
      })}
    </div>
  );
}

function Toggle({ label, checked, onChange }: { label: string; checked: boolean; onChange: (b: boolean) => void }) {
  return (
    <label className="flex items-center gap-2 text-[13px] text-slate-600 cursor-pointer">
      <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} className="accent-brand" />
      {label}
    </label>
  );
}
