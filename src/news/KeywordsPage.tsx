// Manage Keywords & Priorities — the per-feed keyword-rule table.
import { useCallback, useEffect, useRef, useState } from 'react';
import {
  ChevronDown, Download, Plus, RefreshCw, Trash2, Upload, X,
} from 'lucide-react';
import { newsApi, type FeedStats, type KeywordRule, type KeywordTab } from './api';
import { Loading, ErrorState, feedLabel } from './components';
import { Breadcrumb } from './RecipientsPage';

// Columns shown per tab. Each row ANDs its non-empty cells; rows OR together.
const TAB_COLUMNS: Record<KeywordTab, string[]> = {
  asset: ['asset', 'indication', 'trial_acronym', 'company', 'other'],
  company: ['company', 'asset', 'indication', 'trial_acronym', 'other'],
  trial_id: ['trial_id', 'other'],
};
const COLUMN_LABELS: Record<string, string> = {
  asset: 'Asset', indication: 'Indication', trial_acronym: 'Trial Acronym',
  company: 'Company', other: 'Other', trial_id: 'Trial Id',
};
const TAB_HINT: Record<KeywordTab, string> = {
  asset: 'Must include "Asset" and at least one other property.',
  company: 'Must include "Company" and at least one other property.',
  trial_id: 'Must include "Trial Id".',
};
const TABS: { id: KeywordTab; label: string }[] = [
  { id: 'asset', label: 'Asset' },
  { id: 'company', label: 'Company' },
  { id: 'trial_id', label: 'Trial ID' },
];

type Row = KeywordRule & { _key: string };

let _seq = 0;
const newKey = () => `r${++_seq}`;

function parseCsvLine(line: string): string[] {
  const result: string[] = [];
  let current = '';
  let inQuotes = false;
  for (let i = 0; i < line.length; i++) {
    const ch = line[i];
    if (ch === '"') {
      if (inQuotes && line[i + 1] === '"') { current += '"'; i++; }
      else inQuotes = !inQuotes;
    } else if (ch === ',' && !inQuotes) {
      result.push(current); current = '';
    } else {
      current += ch;
    }
  }
  result.push(current);
  return result;
}

function blankRow(columns: string[], position: number): Row {
  const terms: Record<string, string[]> = {};
  for (const c of columns) terms[c] = [];
  return { _key: newKey(), terms, priority: 'medium', group_no: 1, position };
}

export function KeywordsPage({
  indication, onHome, onOpenFeed,
}: {
  indication: string;
  onHome: () => void;
  onOpenFeed: (indication: string) => void;
}) {
  const [tab, setTab] = useState<KeywordTab>('asset');
  const [rows, setRows] = useState<Row[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const [showHelp, setShowHelp] = useState(false);
  const [stats, setStats] = useState<FeedStats | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const [refreshNotice, setRefreshNotice] = useState<string | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  const columns = TAB_COLUMNS[tab];

  const load = useCallback(() => {
    setLoading(true);
    setError(null);
    setSaved(false);
    newsApi.keywordRules(indication, tab)
      .then((d) => {
        setRows(d.rules.length
          ? d.rules.map((r) => ({ ...r, _key: newKey() }))
          : [blankRow(TAB_COLUMNS[tab], 0)]);
      })
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  }, [indication, tab]);

  useEffect(() => { load(); }, [load]);

  const loadStats = useCallback(() => {
    newsApi.feedStats(indication).then(setStats).catch(() => setStats(null));
  }, [indication]);
  useEffect(() => {
    loadStats();
    // Refresh counts every 15s so the user sees the gate processing live.
    const t = setInterval(loadStats, 15000);
    return () => clearInterval(t);
  }, [loadStats]);

  const triggerRefresh = async () => {
    setRefreshing(true);
    setRefreshNotice(null);
    try {
      await newsApi.fetchFeed(indication);
      setRefreshNotice('Fetch queued — new items will appear within a minute.');
      // Poll stats a few times so the user sees fetched/kept counters move.
      setTimeout(loadStats, 4000);
      setTimeout(loadStats, 12000);
      setTimeout(loadStats, 25000);
    } catch (e) {
      setRefreshNotice(`Fetch failed: ${(e as Error).message}`);
    } finally {
      setRefreshing(false);
      setTimeout(() => setRefreshNotice(null), 6000);
    }
  };

  const updateCell = (key: string, col: string, values: string[]) => {
    setRows((rs) => rs.map((r) =>
      r._key === key ? { ...r, terms: { ...r.terms, [col]: values } } : r));
    setSaved(false);
  };
  const updateField = (key: string, field: 'priority' | 'group_no', value: string | number) => {
    setRows((rs) => rs.map((r) => (r._key === key ? { ...r, [field]: value } : r)));
    setSaved(false);
  };
  const addRow = () => {
    setRows((rs) => [...rs, blankRow(columns, rs.length)]);
    setSaved(false);
  };
  const removeRow = (key: string) => {
    setRows((rs) => rs.filter((r) => r._key !== key));
    setSaved(false);
  };

  const save = async () => {
    setSaving(true);
    setError(null);
    try {
      // Drop fully-empty rows.
      //
      // `slug` and `discovery_eligible` are round-tripped, NOT rebuilt. This map used to list
      // only the four fields the form edits, and because the save is a full replace of the tab,
      // every field it omitted was reset server-side on every "Save changes":
      //
      //  * slug — the server preserves whatever it receives and mints a content-derived one only
      //    for a row that arrives without one. A row loaded from the API always HAS one, so
      //    dropping it here made the mint fire on every existing row. That is not harmless: an
      //    indication pack mints its slugs from the ASSET NAME
      //    (`load_keyword_rules_from_assets._slugify`) while the server mints from the TERMS
      //    PAYLOAD, so the two disagree by construction — one unrelated save and every
      //    pack-owned row in the tab is re-slugged and the pack no longer owns it. Rollback by
      //    slug-set difference is exactly what that would break.
      //  * discovery_eligible — a narrowed discovery set would silently re-open to the full
      //    roster, putting every rule back into the paced Google sweep.
      //
      // A row the analyst just added has neither, which is correct: the server mints the slug and
      // defaults discovery to on.
      const payload = rows
        .filter((r) => Object.values(r.terms).some((v) => v.length > 0))
        .map((r, i) => ({
          terms: r.terms, priority: r.priority, group_no: r.group_no, position: i,
          slug: r.slug, discovery_eligible: r.discovery_eligible,
        }));
      const res = await newsApi.saveKeywordRules(indication, tab, payload);
      setRows(res.rules.length
        ? res.rules.map((r) => ({ ...r, _key: newKey() }))
        : [blankRow(columns, 0)]);
      setSaved(true);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not save');
    } finally {
      setSaving(false);
    }
  };

  const exportTable = () => {
    const header = [
      ...columns.map((c) => COLUMN_LABELS[c].toUpperCase()),
      'PRIORITY', 'GROUP',
    ].join(',');
    const csvRows = rows
      .filter((r) => Object.values(r.terms).some((v) => v.length > 0))
      .map((r) => {
        const cells = columns.map((c) => {
          const val = (r.terms[c] ?? []).join(';');
          return val.includes(',') ? `"${val}"` : val;
        });
        cells.push(r.priority, String(r.group_no));
        return cells.join(',');
      });
    const csv = [header, ...csvRows].join('\n');
    const blob = new Blob([csv], { type: 'text/csv' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = `keywords-${indication}-${tab}.csv`;
    a.click();
    URL.revokeObjectURL(a.href);
  };

  const importTable = (file: File) => {
    const reader = new FileReader();
    reader.onload = () => {
      try {
        const lines = String(reader.result).trim().split(/\r?\n/);
        if (lines.length < 2) throw new Error('CSV has no data rows');
        const headers = parseCsvLine(lines[0]).map((h) =>
          h.toLowerCase().replace(/\s+/g, '_'),
        );
        const imported = lines.slice(1).map((line, i) => {
          const cells = parseCsvLine(line);
          const terms: Record<string, string[]> = {};
          for (const c of columns) {
            const idx = headers.indexOf(c);
            const raw = idx >= 0 ? (cells[idx] ?? '') : '';
            terms[c] = raw ? raw.split(';').map((s) => s.trim()).filter(Boolean) : [];
          }
          const priIdx = headers.indexOf('priority');
          const grpIdx = headers.indexOf('group');
          return {
            _key: newKey(), terms,
            priority: priIdx >= 0 ? (cells[priIdx] ?? 'medium').toLowerCase() : 'medium',
            group_no: grpIdx >= 0 ? (Number(cells[grpIdx]) || 1) : 1,
            position: i,
          };
        });
        setRows(imported);
        setSaved(false);
      } catch (e) {
        setError(e instanceof Error ? e.message : 'Invalid CSV file');
      }
    };
    reader.readAsText(file);
  };

  return (
    <div className="flex-1 min-h-0 overflow-y-auto">
      <div className="max-w-7xl mx-auto px-8 py-8">
        <Breadcrumb indication={indication} onHome={onHome} onOpenFeed={onOpenFeed} crumb="Manage keywords" />

      <div className="flex items-start justify-between gap-4 mt-3">
        <div>
          <h1 className="text-[22px] font-extrabold text-brand-dark tracking-tight">
            Manage Keywords & Priorities
          </h1>
          <p className="text-sm text-slate-500 mt-1">
            Create groups of keywords and prioritise them to manage what content
            shows on {feedLabel(indication)}.
          </p>
        </div>
        <div className="flex items-center gap-2 shrink-0">
          <input
            ref={fileRef} type="file" accept=".csv,text/csv" className="hidden"
            onChange={(e) => e.target.files?.[0] && importTable(e.target.files[0])}
          />
          <button
            onClick={() => fileRef.current?.click()}
            className="flex items-center gap-1.5 px-3 py-2 text-[13px] font-semibold rounded-lg border border-slate-200 text-slate-600 hover:bg-white"
          >
            <Upload className="w-3.5 h-3.5" /> Import file
          </button>
          <button
            onClick={exportTable}
            className="flex items-center gap-1.5 px-3 py-2 text-[13px] font-semibold rounded-lg border border-slate-200 text-slate-600 hover:bg-white"
          >
            <Download className="w-3.5 h-3.5" /> Export table
          </button>
        </div>
      </div>

      {/* Pipeline stats — fetched / kept / filtered for this feed */}
      <StatsPanel
        stats={stats}
        refreshing={refreshing}
        onRefresh={triggerRefresh}
        notice={refreshNotice}
      />

      {/* How keywords work */}
      <button
        onClick={() => setShowHelp((v) => !v)}
        className="flex items-center gap-1.5 mt-4 px-3 py-2 text-[13px] font-semibold rounded-lg border border-brand-100 text-brand hover:bg-brand-50"
      >
        How our keywords work
        <ChevronDown className={`w-3.5 h-3.5 transition-transform ${showHelp ? 'rotate-180' : ''}`} />
      </button>
      {showHelp && (
        <div className="mt-2 p-4 bg-brand-50 border border-brand-100 rounded-lg text-[13px] text-slate-600 leading-relaxed">
          Each row's columns are combined with <b>AND</b> — every term in a row is
          required together. Multiple rows act as <b>OR</b> — each row is an
          alternative search string. <span className="font-semibold text-brand-dark">Keyword
          expansion:</span> common variations (dashes, spacing, case) are handled
          automatically — you don't need to enter them.
        </div>
      )}

      {/* Tabs */}
      <div className="flex items-center gap-1 mt-5 bg-slate-100 rounded-lg p-1 w-fit">
        {TABS.map((t) => (
          <button
            key={t.id}
            onClick={() => setTab(t.id)}
            className={`px-4 py-1.5 text-[13px] font-semibold rounded-md transition-colors ${
              tab === t.id ? 'bg-white text-brand shadow-sm' : 'text-slate-500 hover:text-slate-700'
            }`}
          >
            {t.label}
          </button>
        ))}
      </div>
      <p className="text-[12px] text-slate-400 mt-2">{TAB_HINT[tab]}</p>

      {error && <ErrorState message={error} />}

      {/* Table */}
      {loading ? (
        <Loading label="Loading keyword rules…" />
      ) : (
        <div className="mt-3 bg-white border border-slate-200 rounded-xl overflow-x-auto">
          <table className="w-full border-collapse">
            <thead>
              <tr className="bg-brand-50">
                {columns.map((c, i) => (
                  <th key={c} className="text-left px-3 py-2.5 text-[12px] font-bold text-brand-dark uppercase tracking-wide border-b border-slate-200 min-w-[180px]">
                    {COLUMN_LABELS[c]}
                    {i < columns.length - 1 && (
                      <span className="ml-2 text-[9px] font-bold text-brand bg-white border border-brand-100 px-1 py-0.5 rounded">AND</span>
                    )}
                  </th>
                ))}
                <th className="text-left px-3 py-2.5 text-[12px] font-bold text-brand-dark uppercase border-b border-slate-200">Priority</th>
                <th className="text-left px-3 py-2.5 text-[12px] font-bold text-brand-dark uppercase border-b border-slate-200">Group</th>
                <th className="border-b border-slate-200 w-10" />
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row._key} className="border-b border-slate-100 last:border-0">
                  {columns.map((c) => (
                    <td key={c} className="px-3 py-2 align-top">
                      <ChipCell
                        values={row.terms[c] ?? []}
                        onChange={(v) => updateCell(row._key, c, v)}
                      />
                    </td>
                  ))}
                  <td className="px-3 py-2 align-top">
                    <select
                      value={row.priority}
                      onChange={(e) => updateField(row._key, 'priority', e.target.value)}
                      className="text-[12px] font-semibold border border-slate-200 rounded-md px-2 py-1.5 outline-none focus:border-brand"
                    >
                      <option value="high">High</option>
                      <option value="medium">Medium</option>
                      <option value="low">Low</option>
                    </select>
                  </td>
                  <td className="px-3 py-2 align-top">
                    <input
                      type="number" min={1} max={4} value={row.group_no}
                      onChange={(e) => updateField(row._key, 'group_no', Number(e.target.value) || 1)}
                      className="w-14 text-[13px] border border-slate-200 rounded-md px-2 py-1.5 outline-none focus:border-brand"
                    />
                  </td>
                  <td className="px-2 py-2 align-top">
                    <button
                      onClick={() => removeRow(row._key)}
                      className="text-slate-300 hover:text-red-500 p-1"
                      title="Delete row"
                    >
                      <Trash2 className="w-4 h-4" />
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <button
            onClick={addRow}
            className="w-full flex items-center justify-center gap-1.5 py-3 text-[13px] font-semibold text-brand hover:bg-brand-50 border-t border-slate-100"
          >
            <Plus className="w-4 h-4" /> Add row
          </button>
        </div>
      )}

      {/* Save bar */}
      <div className="flex items-center justify-end gap-3 mt-4">
        {saved && <span className="text-[13px] text-emerald-600 font-medium">Saved ✓</span>}
        <button
          onClick={save} disabled={saving || loading}
          className="px-5 py-2.5 text-[13px] font-bold rounded-lg bg-brand text-white hover:bg-brand-hover disabled:opacity-40"
        >
          {saving ? 'Saving…' : 'Save changes'}
        </button>
      </div>
      </div>
    </div>
  );
}

/** Pipeline visibility — what the relevance gate is doing for this feed. */
function StatsPanel({
  stats, refreshing, onRefresh, notice,
}: {
  stats: FeedStats | null;
  refreshing: boolean;
  onRefresh: () => void;
  notice: string | null;
}) {
  const fmtAge = (iso: string | null): string => {
    if (!iso) return 'never';
    const ageMs = Date.now() - new Date(iso).getTime();
    const m = Math.floor(ageMs / 60000);
    if (m < 1) return 'just now';
    if (m < 60) return `${m}m ago`;
    const h = Math.floor(m / 60);
    if (h < 24) return `${h}h ago`;
    return `${Math.floor(h / 24)}d ago`;
  };
  const fetched = stats?.fetched ?? 0;
  const kept = stats?.kept ?? 0;
  const filtered = stats?.filtered ?? 0;
  const keepRate = fetched > 0 ? Math.round((kept / fetched) * 100) : 0;
  return (
    <div className="mt-4 p-4 bg-white border border-slate-200 rounded-lg">
      <div className="flex items-start justify-between gap-4 flex-wrap">
        <div className="flex items-center gap-6 flex-wrap">
          <Counter label="Fetched" value={fetched} tone="slate" />
          <Counter label="Kept on feed" value={kept} tone="emerald" />
          <Counter label="Filtered (off-topic)" value={filtered} tone="amber" />
          {fetched > 0 && (
            <div className="text-[12px] text-slate-500">
              <span className="font-semibold text-slate-700">{keepRate}%</span> kept
            </div>
          )}
          <div className="text-[12px] text-slate-500">
            Last fetch: <span className="font-medium text-slate-700">
              {fmtAge(stats?.last_fetch_at ?? null)}
            </span>
          </div>
        </div>
        <button
          onClick={onRefresh}
          disabled={refreshing}
          className="flex items-center gap-1.5 px-3 py-2 text-[13px] font-semibold rounded-lg border border-brand-100 text-brand hover:bg-brand-50 disabled:opacity-50"
        >
          <RefreshCw className={`w-3.5 h-3.5 ${refreshing ? 'animate-spin' : ''}`} />
          {refreshing ? 'Queuing…' : 'Run fetch now'}
        </button>
      </div>
      {notice && (
        <div className="mt-3 px-3 py-2 text-[13px] bg-brand-50 border border-brand-100 text-brand-dark rounded">
          {notice}
        </div>
      )}
      <p className="mt-3 text-[12px] text-slate-500 leading-relaxed">
        Each fetch pulls fresh items from Google News for every keyword row you
        saved. An AI relevance check then hides items that aren't genuinely about
        the indication (e.g. pure stock-price stories) — only "Kept" articles
        appear on the main feed.
      </p>
    </div>
  );
}

function Counter({
  label, value, tone,
}: { label: string; value: number; tone: 'slate' | 'emerald' | 'amber' }) {
  const toneCls = {
    slate: 'text-slate-700',
    emerald: 'text-emerald-600',
    amber: 'text-amber-600',
  }[tone];
  return (
    <div>
      <div className={`text-[22px] font-extrabold leading-none ${toneCls}`}>{value}</div>
      <div className="text-[11px] uppercase font-semibold text-slate-400 tracking-wide mt-1">
        {label}
      </div>
    </div>
  );
}

/** A tag-style multi-keyword cell. */
function ChipCell({
  values, onChange,
}: { values: string[]; onChange: (v: string[]) => void }) {
  const [draft, setDraft] = useState('');
  const commit = () => {
    const v = draft.trim();
    if (v && !values.includes(v)) onChange([...values, v]);
    setDraft('');
  };
  return (
    <div className="min-h-[34px] max-h-[120px] overflow-y-auto border border-slate-200 rounded-md focus-within:border-brand">
      <div className="flex flex-wrap gap-1 items-start px-1.5 py-1">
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
            if (e.key === 'Enter' || e.key === ',') { e.preventDefault(); commit(); }
            if (e.key === 'Backspace' && !draft && values.length) {
              onChange(values.slice(0, -1));
            }
          }}
          onBlur={commit}
          placeholder={values.length ? '' : 'Add…'}
          className="flex-1 min-w-[60px] text-[12px] outline-none bg-transparent py-0.5"
        />
      </div>
    </div>
  );
}
