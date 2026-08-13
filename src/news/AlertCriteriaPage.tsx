// Alert criteria — the Key-Intelligence-Topics × Priority-band matrix.
// Ticking a cell says: alert me on this topic WHEN IT ARRIVES AT THIS BAND. Both conditions
// must hold, so the same story alerts or not depending on the band its keyword row gave it.
import { useCallback, useEffect, useState } from 'react';
import { ChevronDown, Plus, X } from 'lucide-react';
import { newsApi, type AlertCriteriaState, type AlertTopic, type CompetitionGroup } from './api';
import { Loading, ErrorState, feedLabel } from './components';
import { Breadcrumb } from './RecipientsPage';

const BANDS = ['high', 'medium', 'low'] as const;
type Band = (typeof BANDS)[number];
const BAND_LABEL: Record<Band, string> = { high: 'High', medium: 'Medium', low: 'Low' };
const FILTER_FIELDS: { key: string; label: string }[] = [
  { key: 'asset', label: 'Asset' },
  { key: 'indication', label: 'Indication' },
  { key: 'company', label: 'Company' },
  { key: 'trial_id', label: 'Trial Id' },
  { key: 'trial_acronym', label: 'Trial acronym' },
  { key: 'category', label: 'Category' },
  { key: 'news_source_type', label: 'News source type' },
  { key: 'news_source', label: 'News source' },
];

const cellKey = (topicId: string, band: Band) => `${topicId}:${band}`;

export function AlertCriteriaPage({
  indication, onHome, onOpenFeed,
}: {
  indication: string;
  onHome: () => void;
  onOpenFeed: (indication: string) => void;
}) {
  const [topics, setTopics] = useState<AlertTopic[]>([]);
  const [checked, setChecked] = useState<Set<string>>(new Set());
  const [filters, setFilters] = useState<Record<string, string[]>>({});
  const [groups, setGroups] = useState<CompetitionGroup[]>([]);
  const [showGroups, setShowGroups] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const [showFilters, setShowFilters] = useState(false);
  const [addingTopic, setAddingTopic] = useState(false);
  const [newSection, setNewSection] = useState('');
  const [newLabel, setNewLabel] = useState('');

  const apply = useCallback((d: AlertCriteriaState) => {
    setTopics(d.topics);
    setChecked(new Set(d.selections.map((s) => cellKey(s.topic_id, s.band))));
    setFilters(d.filters ?? {});
    setGroups(
      [1, 2, 3, 4].map((n) =>
        d.groups?.find((g) => g.group_no === n) ?? { group_no: n, name: null, companies: [] },
      ),
    );
  }, []);

  const load = useCallback(() => {
    setLoading(true);
    setError(null);
    setSaved(false);
    newsApi.alertCriteria(indication)
      .then(apply)
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  }, [indication, apply]);

  useEffect(() => { load(); }, [load]);

  const toggle = (topicId: string, band: Band) => {
    setChecked((prev) => {
      const next = new Set(prev);
      const k = cellKey(topicId, band);
      next.has(k) ? next.delete(k) : next.add(k);
      return next;
    });
    setSaved(false);
  };

  const save = async () => {
    setSaving(true);
    setError(null);
    try {
      const selections = [...checked].map((k) => {
        const [topic_id, band] = k.split(':');
        return { topic_id, band: band as Band };
      });
      const res = await newsApi.saveAlertCriteria(indication, { selections, filters, groups });
      apply(res);
      setSaved(true);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not save');
    } finally {
      setSaving(false);
    }
  };

  const addTopic = async () => {
    if (!newLabel.trim()) return;
    try {
      await newsApi.addAlertTopic(indication, {
        section: newSection.trim() || 'Custom', label: newLabel.trim(),
      });
      setNewSection(''); setNewLabel(''); setAddingTopic(false);
      load();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not add topic');
    }
  };

  // Group topics by section, preserving order.
  const sections: { name: string; items: AlertTopic[] }[] = [];
  for (const t of topics) {
    let s = sections.find((x) => x.name === t.section);
    if (!s) { s = { name: t.section, items: [] }; sections.push(s); }
    s.items.push(t);
  }

  return (
    <div className="flex-1 min-h-0 overflow-y-auto">
      <div className="max-w-6xl mx-auto px-8 py-8">
      <Breadcrumb indication={indication} onHome={onHome} onOpenFeed={onOpenFeed} crumb="Set alert criteria" />

      <div className="flex items-start justify-between gap-4 mt-3">
        <div>
          <h1 className="text-[22px] font-extrabold text-brand-dark tracking-tight">
            Alert criteria for {feedLabel(indication)}
          </h1>
          <p className="text-sm text-slate-500 mt-1">
            Choose what topics to send alerts or assess with the team.
          </p>
        </div>
        <button
          onClick={() => setAddingTopic((v) => !v)}
          className="flex items-center gap-1.5 px-3 py-2 text-[13px] font-semibold rounded-lg border border-brand-100 text-brand hover:bg-brand-50 shrink-0"
        >
          <Plus className="w-3.5 h-3.5" /> Add Topic and Question
        </button>
      </div>

      {error && <ErrorState message={error} />}

      {addingTopic && (
        <div className="mt-4 flex items-center gap-2 p-3 bg-white border border-slate-200 rounded-lg">
          <input
            value={newSection} onChange={(e) => setNewSection(e.target.value)}
            placeholder="Section (e.g. Commercial)"
            className="w-56 text-sm border border-slate-200 rounded-md px-3 py-2 outline-none focus:border-brand"
          />
          <input
            value={newLabel} onChange={(e) => setNewLabel(e.target.value)}
            onKeyDown={(e) => e.key === 'Enter' && addTopic()}
            placeholder="Topic / question"
            className="flex-1 text-sm border border-slate-200 rounded-md px-3 py-2 outline-none focus:border-brand"
          />
          <button onClick={addTopic} className="px-3 py-2 text-[13px] font-semibold rounded-md bg-brand text-white hover:bg-brand-hover">
            Add
          </button>
        </div>
      )}

      {loading ? (
        <Loading label="Loading alert criteria…" />
      ) : (
        <div className="mt-5 bg-white border border-slate-200 rounded-xl overflow-hidden">
          <table className="w-full border-collapse">
            <thead>
              <tr>
                <th className="text-left px-4 py-3 bg-brand-50 text-[13px] font-bold text-brand-dark border-b border-slate-200">
                  Key Intelligence Topics
                </th>
                <th colSpan={BANDS.length} className="px-4 py-2 bg-brand-50 text-center text-[13px] font-bold text-brand-dark border-b border-l border-slate-200">
                  Priority
                </th>
              </tr>
              <tr>
                <th className="bg-brand-50/50 border-b border-slate-200" />
                {BANDS.map((b) => (
                  <th key={b} className="px-3 py-2 bg-brand-50/50 text-center text-[11px] font-semibold text-slate-600 border-b border-l border-slate-200 w-28">
                    {BAND_LABEL[b]}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {sections.map((section) => (
                <SectionRows
                  key={section.name}
                  section={section}
                  checked={checked}
                  onToggle={toggle}
                />
              ))}
            </tbody>
          </table>
        </div>
      )}

      <div className="flex items-center justify-end gap-3 mt-4">
        {saved && <span className="text-[13px] text-emerald-600 font-medium">Saved ✓</span>}
        <button
          onClick={save} disabled={saving || loading}
          className="px-5 py-2.5 text-[13px] font-bold rounded-lg bg-brand text-white hover:bg-brand-hover disabled:opacity-40"
        >
          {saving ? 'Saving…' : 'Save Changes'}
        </button>
      </div>

      {/* Competition Groups — define which companies each matrix column means */}
      <div className="mt-6">
        <button
          onClick={() => setShowGroups((v) => !v)}
          className="flex items-center gap-1.5 px-3 py-2 text-[13px] font-semibold rounded-lg border border-brand-100 text-brand hover:bg-brand-50"
        >
          Define Competition Groups (matrix columns)
          <ChevronDown className={`w-3.5 h-3.5 transition-transform ${showGroups ? 'rotate-180' : ''}`} />
        </button>
        {showGroups && (
          <div className="mt-2 p-5 bg-white border border-slate-200 rounded-xl">
            <p className="text-[13px] text-slate-500 mb-4">
              Name each group and list its companies. A ticked cell alerts only when the
              article's company is in that group. Leave every group empty to ignore groups
              (a ticked topic then matches any company).
            </p>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              {groups.map((g) => (
                <div key={g.group_no} className="border border-slate-200 rounded-lg p-3">
                  <div className="flex items-center gap-2 mb-2">
                    <span className="text-[11px] font-bold text-slate-400 shrink-0">Group {g.group_no}</span>
                    <input
                      value={g.name ?? ''}
                      onChange={(e) => {
                        setGroups((p) => p.map((x) => x.group_no === g.group_no ? { ...x, name: e.target.value } : x));
                        setSaved(false);
                      }}
                      placeholder="Group name (e.g. Key competitors)"
                      className="flex-1 text-[13px] font-semibold border border-slate-200 rounded-md px-2 py-1.5 outline-none focus:border-brand"
                    />
                  </div>
                  <FilterChips
                    values={g.companies}
                    onChange={(v) => {
                      setGroups((p) => p.map((x) => x.group_no === g.group_no ? { ...x, companies: v } : x));
                      setSaved(false);
                    }}
                  />
                </div>
              ))}
            </div>
            <div className="flex justify-end mt-4">
              <button
                onClick={save} disabled={saving}
                className="px-4 py-2 text-[13px] font-bold rounded-lg bg-brand text-white hover:bg-brand-hover disabled:opacity-40"
              >
                Save Groups
              </button>
            </div>
          </div>
        )}
      </div>

      {/* Additional filters */}
      <div className="mt-6">
        <button
          onClick={() => setShowFilters((v) => !v)}
          className="flex items-center gap-1.5 px-3 py-2 text-[13px] font-semibold rounded-lg border border-brand-100 text-brand hover:bg-brand-50"
        >
          Additional alert criteria configuration
          <ChevronDown className={`w-3.5 h-3.5 transition-transform ${showFilters ? 'rotate-180' : ''}`} />
        </button>
        {showFilters && (
          <div className="mt-2 p-5 bg-white border border-slate-200 rounded-xl">
            <p className="text-[13px] text-slate-500 mb-4">
              Restrict alerts to selected items only. Leave a field empty for “All”.
            </p>
            <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
              {FILTER_FIELDS.map((f) => (
                <div key={f.key}>
                  <label className="text-[12px] font-semibold text-slate-500">{f.label}</label>
                  <FilterChips
                    values={filters[f.key] ?? []}
                    onChange={(v) => { setFilters((p) => ({ ...p, [f.key]: v })); setSaved(false); }}
                  />
                </div>
              ))}
            </div>
            <div className="flex justify-end mt-4">
              <button
                onClick={save} disabled={saving}
                className="px-4 py-2 text-[13px] font-bold rounded-lg bg-brand text-white hover:bg-brand-hover disabled:opacity-40"
              >
                Set Parameters
              </button>
            </div>
          </div>
        )}
      </div>
      </div>
    </div>
  );
}

function SectionRows({
  section, checked, onToggle,
}: {
  section: { name: string; items: AlertTopic[] };
  checked: Set<string>;
  onToggle: (topicId: string, band: Band) => void;
}) {
  return (
    <>
      <tr>
        <td colSpan={5} className="px-4 py-2 bg-slate-50 text-[13px] font-bold text-slate-700 border-b border-slate-200">
          {section.name}
        </td>
      </tr>
      {section.items.map((t) => (
        <tr key={t.id} className="border-b border-slate-100 hover:bg-brand-50/30">
          <td className="px-4 py-2.5 text-[13px] text-slate-700">
            <div className="font-medium">{t.label}</div>
            {t.trigger && (
              <div className="text-[11.5px] text-slate-500 mt-0.5 leading-snug max-w-2xl">
                {t.trigger}
              </div>
            )}
          </td>
          {BANDS.map((b) => (
            <td key={b} className="text-center border-l border-slate-100">
              <input
                type="checkbox"
                aria-label={`${t.label} at ${BAND_LABEL[b]} priority`}
                checked={checked.has(cellKey(t.id, b))}
                onChange={() => onToggle(t.id, b)}
                className="w-4 h-4 accent-brand cursor-pointer"
              />
            </td>
          ))}
        </tr>
      ))}
    </>
  );
}

function FilterChips({
  values, onChange,
}: { values: string[]; onChange: (v: string[]) => void }) {
  const [draft, setDraft] = useState('');
  return (
    <div className="flex flex-wrap gap-1 items-center min-h-[38px] border border-slate-200 rounded-md px-2 py-1.5 mt-1 focus-within:border-brand">
      {values.length === 0 && (
        <span className="text-[12px] text-slate-300">All</span>
      )}
      {values.map((v) => (
        <span key={v} className="inline-flex items-center gap-1 bg-brand-50 text-brand-700 text-[11px] font-medium px-1.5 py-0.5 rounded">
          {v}
          <button onClick={() => onChange(values.filter((x) => x !== v))} className="hover:text-red-500">
            <X className="w-3 h-3" />
          </button>
        </span>
      ))}
      <input
        value={draft}
        onChange={(e) => setDraft(e.target.value)}
        onKeyDown={(e) => {
          if ((e.key === 'Enter' || e.key === ',') && draft.trim()) {
            e.preventDefault();
            if (!values.includes(draft.trim())) onChange([...values, draft.trim()]);
            setDraft('');
          }
        }}
        placeholder={values.length ? '' : ''}
        className="flex-1 min-w-[50px] text-[12px] outline-none bg-transparent"
      />
    </div>
  );
}
