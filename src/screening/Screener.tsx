// Generic schema-driven screener (P017 engine; first surface is P019 trials).
// Filter builder (AND-only v1) + facet bar + server-sorted, paginated grid —
// entity-agnostic: everything is driven by /screen/schema/{entity_type}.
import { useEffect, useRef, useState, type ReactNode } from 'react';
import { Bell, ChevronLeft, ChevronRight, ListFilter, Loader2, Plus, Save, X } from 'lucide-react';
import {
  type FilterGroup, type Predicate, type ScreenField, type ScreenResult, type ScreenRow, type ScreenSchema, type SortSpec,
  runScreen, screenSchema,
} from './api';

export interface ColumnConfig {
  field: string;
  label: string;
  align?: 'left' | 'right' | 'center';
  /** Extra classes on the header cell (e.g. a min-width for wide columns). */
  widthClass?: string;
  render?: (row: ScreenRow) => ReactNode;
}

interface ScreenerProps {
  entityType: string;
  columns: ColumnConfig[];
  /** Always ANDed into every query; rendered as locked context, never removable. */
  fixedPredicates?: Predicate[];
  title?: string;
  onRowClick?: (row: ScreenRow) => void;
  /** Initial user-editable filters — shown as chips, removable. */
  defaultFilters?: Predicate[];
  defaultSort?: SortSpec;
  /** Facet fields to request (must be facetable per the schema). */
  facets?: string[];
  /** P022: "Save screen" header action — receives the full effective filter
   *  (fixed + user predicates) and the current sort at click time. */
  onSaveScreen?: (filter: FilterGroup | null, sort: SortSpec | null) => void;
  /** P038: "Monitor" header action — receives the full effective filter. */
  onCreateMonitor?: (filter: FilterGroup | null) => void;
}

const PAGE_SIZE = 50;
const OP_LABEL: Record<string, string> = {
  contains: 'contains', eq: '=', ne: '≠', neq: '≠', gte: '≥', lte: '≤', between: 'between', in: 'in',
};
// Ordinal fields (phase) may ship no vocab — ranks 1..4 per the trial contract.
const ORDINAL_FALLBACK = ['1', '2', '3', '4'];

// "ACTIVE_NOT_RECRUITING" → "Active not recruiting"
function prettyEnum(v: string): string {
  if (!v) return v;
  const s = v.replaceAll('_', ' ');
  return s.charAt(0).toUpperCase() + s.slice(1).toLowerCase();
}

function opLabel(op: string): string { return OP_LABEL[op] ?? op; }

function valueOptions(f: ScreenField): string[] {
  return f.values && f.values.length > 0 ? f.values : f.type === 'ordinal' ? ORDINAL_FALLBACK : [];
}

// Display label for one predicate value (chips).
function valueLabel(f: ScreenField | undefined, p: Predicate): string {
  const one = (v: unknown) => (f?.type === 'enum' ? prettyEnum(String(v)) : String(v));
  if (Array.isArray(p.value)) {
    if (p.op === 'between') return `${p.value[0]} – ${p.value[1]}`;
    return p.value.map(one).join(', ');
  }
  return one(p.value);
}

// ── Inline draft-filter editor state ──────────────────────────────────────────
interface DraftFilter {
  field: string;
  op: string;
  text: string;     // string value
  lo: string;       // number/date value (and lower bound of between)
  hi: string;       // upper bound of between
  picked: string[]; // enum/ordinal selections (raw schema values)
}

function emptyDraft(f: ScreenField): DraftFilter {
  return { field: f.name, op: f.ops[0] ?? 'eq', text: '', lo: '', hi: '', picked: [] };
}

function buildPredicate(d: DraftFilter, f: ScreenField): Predicate | null {
  if (f.type === 'string') {
    const v = d.text.trim();
    return v ? { field: f.name, op: d.op, value: v } : null;
  }
  if (f.type === 'number' || f.type === 'date') {
    const parse = (s: string): number | string | null => {
      if (!s.trim()) return null;
      if (f.type === 'date') return s;
      const n = Number(s);
      return Number.isFinite(n) ? n : null;
    };
    if (d.op === 'between') {
      const lo = parse(d.lo), hi = parse(d.hi);
      return lo !== null && hi !== null ? { field: f.name, op: 'between', value: [lo, hi] } : null;
    }
    const v = parse(d.lo);
    return v !== null ? { field: f.name, op: d.op, value: v } : null;
  }
  // enum / ordinal — ordinal values are numeric (phase_rank 1..4) on the wire.
  const typed: unknown[] = f.type === 'ordinal' ? d.picked.map(Number) : d.picked.slice();
  if (typed.length === 0) return null;
  if (d.op === 'in') return { field: f.name, op: 'in', value: typed };
  return { field: f.name, op: d.op, value: typed[0] };
}

export function Screener({
  entityType, columns, fixedPredicates, title, onRowClick, defaultFilters, defaultSort, facets,
  onSaveScreen, onCreateMonitor,
}: ScreenerProps) {
  const [schema, setSchema] = useState<ScreenSchema | null>(null);
  const [filters, setFilters] = useState<Predicate[]>(defaultFilters ?? []);
  const [sort, setSort] = useState<SortSpec | null>(defaultSort ?? null);
  const [offset, setOffset] = useState(0);
  const [result, setResult] = useState<ScreenResult | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [draft, setDraft] = useState<DraftFilter | null>(null);
  const seq = useRef(0);

  const fieldByName = (name: string): ScreenField | undefined => schema?.fields.find((f) => f.name === name);
  const fieldLabel = (name: string): string => fieldByName(name)?.label ?? name;

  // Stable dependency keys — array props get a fresh identity every render.
  const fixedKey = JSON.stringify(fixedPredicates ?? []);
  const facetsKey = JSON.stringify(facets ?? []);

  useEffect(() => {
    let alive = true;
    screenSchema(entityType)
      .then((s) => { if (alive) setSchema(s); })
      .catch((e) => { if (alive) setError((e as Error).message); });
    return () => { alive = false; };
  }, [entityType]);

  // Context switch (e.g. indication) — back to page 1.
  useEffect(() => { setOffset(0); }, [fixedKey]);

  // Auto-run on mount and whenever filters/sort/page change (debounced 250ms).
  useEffect(() => {
    const t = setTimeout(() => {
      const id = ++seq.current;
      setLoading(true);
      const children = [...(fixedPredicates ?? []), ...filters];
      runScreen({
        entity_type: entityType,
        filter: children.length > 0 ? { op: 'and', children } : null,
        sort: sort ? [sort] : [],
        limit: PAGE_SIZE,
        offset,
        facets: facets ?? [],
      })
        .then((res) => { if (seq.current === id) { setResult(res); setError(null); setLoading(false); } })
        .catch((e) => { if (seq.current === id) { setError((e as Error).message); setLoading(false); } });
    }, 250);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [entityType, filters, sort, offset, fixedKey, facetsKey]);

  const applyFilters = (next: Predicate[]) => { setFilters(next); setOffset(0); };
  const removeFilter = (idx: number) => applyFilters(filters.filter((_, i) => i !== idx));

  const onSort = (field: string) => {
    setOffset(0);
    setSort((s) => (s && s.field === field
      ? { field, dir: s.dir === 'asc' ? 'desc' : 'asc' }
      : { field, dir: 'asc' }));
  };

  // Facet click → toggle the value inside an eq/in predicate on that field.
  const facetPredicateIdx = (field: string) =>
    filters.findIndex((p) => p.field === field && (p.op === 'in' || p.op === 'eq'));
  const facetValues = (field: string): unknown[] => {
    const i = facetPredicateIdx(field);
    if (i < 0) return [];
    const p = filters[i];
    return Array.isArray(p.value) ? p.value : [p.value];
  };
  const facetActive = (field: string, raw: string): boolean => {
    const f = fieldByName(field);
    const typed: unknown = f?.type === 'ordinal' ? Number(raw) : raw;
    return facetValues(field).includes(typed);
  };
  const toggleFacet = (field: string, raw: string) => {
    const f = fieldByName(field);
    const typed: unknown = f?.type === 'ordinal' ? Number(raw) : raw;
    const i = facetPredicateIdx(field);
    const current = facetValues(field);
    const next = current.includes(typed) ? current.filter((v) => v !== typed) : [...current, typed];
    const rest = filters.filter((_, j) => j !== i);
    applyFilters(next.length > 0 ? [...rest, { field, op: 'in', value: next }] : rest);
  };

  // ── Draft editor helpers ────────────────────────────────────────────────────
  const startDraft = () => {
    if (!schema || schema.fields.length === 0) return;
    setDraft(emptyDraft(schema.fields[0]));
  };
  const setDraftField = (name: string) => {
    const f = fieldByName(name);
    if (f) setDraft(emptyDraft(f));
  };
  const togglePick = (v: string, single: boolean) => {
    setDraft((d) => {
      if (!d) return d;
      if (single) return { ...d, picked: d.picked.includes(v) ? [] : [v] };
      return { ...d, picked: d.picked.includes(v) ? d.picked.filter((x) => x !== v) : [...d.picked, v] };
    });
  };
  const applyDraft = () => {
    if (!draft) return;
    const f = fieldByName(draft.field);
    if (!f) return;
    const p = buildPredicate(draft, f);
    if (!p) return;
    applyFilters([...filters, p]);
    setDraft(null);
  };

  const draftField = draft ? fieldByName(draft.field) : undefined;
  const draftValid = draft && draftField ? buildPredicate(draft, draftField) !== null : false;
  const singlePick = draft ? draft.op !== 'in' : false;

  // The filter exactly as the grid runs it — fixed context + user chips.
  const effectiveFilter = (): FilterGroup | null => {
    const children = [...(fixedPredicates ?? []), ...filters];
    return children.length > 0 ? { op: 'and', children } : null;
  };

  const total = result?.total ?? 0;
  const rows = result?.rows ?? [];
  const from = total === 0 ? 0 : offset + 1;
  const to = Math.min(offset + PAGE_SIZE, total);
  const alignCls = (a?: 'left' | 'right' | 'center') =>
    a === 'right' ? 'text-right' : a === 'center' ? 'text-center' : 'text-left';
  const facetOrder = (facets ?? []).filter((f) => (result?.facets?.[f] ?? []).length > 0);

  return (
    <div data-testid="screener">
      <div className="flex flex-wrap items-center justify-between gap-3 mb-3">
        <div className="flex items-center gap-2">
          <h2 className="text-sm font-bold text-slate-700 flex items-center gap-1.5">
            <ListFilter className="w-4 h-4 text-brand" /> {title ?? 'Screener'}
          </h2>
          {result && (
            <span className="text-xs text-slate-400">{total.toLocaleString()} match{total === 1 ? '' : 'es'}</span>
          )}
          {loading && result && <Loader2 className="w-3.5 h-3.5 animate-spin text-brand" />}
        </div>
        {(onSaveScreen || onCreateMonitor) && (
          <div className="flex items-center gap-1.5">
            {onSaveScreen && (
              <button onClick={() => onSaveScreen(effectiveFilter(), sort)} data-testid="screener-save"
                title="Save this screen — name the current filters so you can reload them later"
                className="flex items-center gap-1.5 px-2.5 py-1.5 rounded-md text-xs font-semibold border border-slate-200 text-slate-500 hover:text-brand hover:border-brand-100">
                <Save className="w-3.5 h-3.5" /> Save screen
              </button>
            )}
            {onCreateMonitor && (
              <button onClick={() => onCreateMonitor(effectiveFilter())} data-testid="screener-monitor"
                title="Monitor this screen — get alerted when entries, exits or status flips happen"
                className="flex items-center gap-1.5 px-2.5 py-1.5 rounded-md text-xs font-semibold border border-slate-200 text-slate-500 hover:text-brand hover:border-brand-100">
                <Bell className="w-3.5 h-3.5" /> Monitor
              </button>
            )}
          </div>
        )}
      </div>

      {/* Filter chips + add */}
      <div className="flex flex-wrap items-center gap-1.5 mb-3" data-testid="screener-filters">
        {(fixedPredicates ?? []).map((p, i) => (
          <span key={`fixed-${i}`} title="Set by the current view"
            className="inline-flex items-center gap-1 bg-slate-100 border border-slate-200 text-slate-500 rounded-full px-2.5 py-0.5 text-xs">
            <span className="font-semibold">{fieldLabel(p.field)}</span> {opLabel(p.op)}{' '}
            <span className="font-semibold">{valueLabel(fieldByName(p.field), p)}</span>
          </span>
        ))}
        {filters.map((p, i) => (
          <span key={`${p.field}-${i}`}
            className="inline-flex items-center gap-1 bg-brand-50/60 border border-brand-100 text-slate-700 rounded-full pl-2.5 pr-1.5 py-0.5 text-xs">
            <span className="font-semibold">{fieldLabel(p.field)}</span> {opLabel(p.op)}{' '}
            <span className="font-semibold">{valueLabel(fieldByName(p.field), p)}</span>
            <button onClick={() => removeFilter(i)} title="Remove filter"
              className="text-slate-400 hover:text-rose-600"><X className="w-3 h-3" /></button>
          </span>
        ))}
        <button onClick={() => (draft ? setDraft(null) : startDraft())} disabled={!schema} data-testid="screener-add-filter"
          className="inline-flex items-center gap-1 border border-dashed border-slate-300 text-slate-500 hover:text-brand hover:border-brand rounded-full px-2.5 py-0.5 text-xs font-semibold disabled:opacity-50">
          <Plus className="w-3 h-3" /> Add filter
        </button>
      </div>

      {/* Inline draft-filter editor */}
      {draft && draftField && (
        <div className="bg-white border border-slate-200 rounded-xl p-3 mb-3 flex flex-wrap items-start gap-2" data-testid="screener-draft">
          <select value={draft.field} onChange={(e) => setDraftField(e.target.value)}
            className="border border-slate-200 rounded-md px-2 py-1.5 text-xs text-slate-600 outline-none focus:border-brand bg-white">
            {(schema?.fields ?? []).map((f) => <option key={f.name} value={f.name}>{f.label}</option>)}
          </select>
          <select value={draft.op}
            onChange={(e) => setDraft({ ...draft, op: e.target.value, picked: e.target.value === 'in' ? draft.picked : draft.picked.slice(0, 1) })}
            className="border border-slate-200 rounded-md px-2 py-1.5 text-xs text-slate-600 outline-none focus:border-brand bg-white">
            {draftField.ops.map((op) => <option key={op} value={op}>{opLabel(op)}</option>)}
          </select>

          {draftField.type === 'string' && (
            <input value={draft.text} onChange={(e) => setDraft({ ...draft, text: e.target.value })}
              onKeyDown={(e) => { if (e.key === 'Enter') applyDraft(); }} placeholder="value" autoFocus
              className="w-48 bg-white border border-slate-200 rounded-md px-2 py-1.5 text-xs outline-none focus:ring-2 focus:ring-brand-100" />
          )}
          {(draftField.type === 'number' || draftField.type === 'date') && (
            <>
              <input type={draftField.type === 'date' ? 'date' : 'number'} value={draft.lo}
                onChange={(e) => setDraft({ ...draft, lo: e.target.value })}
                className="w-36 bg-white border border-slate-200 rounded-md px-2 py-1.5 text-xs outline-none focus:ring-2 focus:ring-brand-100" />
              {draft.op === 'between' && (
                <>
                  <span className="text-xs text-slate-400 pt-2">and</span>
                  <input type={draftField.type === 'date' ? 'date' : 'number'} value={draft.hi}
                    onChange={(e) => setDraft({ ...draft, hi: e.target.value })}
                    className="w-36 bg-white border border-slate-200 rounded-md px-2 py-1.5 text-xs outline-none focus:ring-2 focus:ring-brand-100" />
                </>
              )}
            </>
          )}
          {(draftField.type === 'enum' || draftField.type === 'ordinal') && (
            <div className="max-h-40 overflow-y-auto border border-slate-200 rounded-md px-2.5 py-1.5 bg-white min-w-[200px]">
              {valueOptions(draftField).map((v) => (
                <label key={v} className="flex items-center gap-1.5 text-xs text-slate-600 py-0.5 cursor-pointer">
                  <input type="checkbox" checked={draft.picked.includes(v)} onChange={() => togglePick(v, singlePick)}
                    className="accent-brand" />
                  {draftField.type === 'ordinal' ? `${draftField.label} ${v}` : prettyEnum(v)}
                </label>
              ))}
            </div>
          )}

          <button onClick={applyDraft} disabled={!draftValid} data-testid="screener-draft-apply"
            className="flex items-center gap-1.5 px-3 py-1.5 rounded-md text-xs font-bold bg-brand text-white hover:bg-brand-dark disabled:opacity-50">
            <Plus className="w-3.5 h-3.5" /> Add
          </button>
          <button onClick={() => setDraft(null)}
            className="px-3 py-1.5 rounded-md text-xs font-semibold text-slate-400 hover:text-slate-600">
            Cancel
          </button>
        </div>
      )}

      {/* Facet bar */}
      {facetOrder.length > 0 && (
        <div className="flex flex-wrap items-center gap-x-5 gap-y-1.5 mb-3" data-testid="screener-facets">
          {facetOrder.map((fname) => (
            <div key={fname} className="flex flex-wrap items-center gap-1">
              <span className="text-[10px] uppercase tracking-wider text-slate-400 font-bold mr-0.5">{fieldLabel(fname)}</span>
              {(result?.facets?.[fname] ?? []).map((b) => {
                const active = facetActive(fname, b.value);
                return (
                  <button key={b.value} onClick={() => toggleFacet(fname, b.value)}
                    className={`text-[11px] font-semibold px-2 py-0.5 rounded-full border transition-colors ${
                      active ? 'bg-brand text-white border-brand' : 'bg-white border-slate-200 text-slate-600 hover:text-brand hover:border-brand-100'}`}>
                    {fieldByName(fname)?.type === 'enum' ? prettyEnum(b.value) : b.value}
                    <span className={`ml-1 ${active ? 'text-white/70' : 'text-slate-400'}`}>{b.count}</span>
                  </button>
                );
              })}
            </div>
          ))}
        </div>
      )}

      {error && <div className="text-xs text-red-600 bg-red-50 border border-red-200 rounded-md px-3 py-2 mb-4">{error}</div>}

      {loading && !result ? (
        <div className="flex items-center justify-center py-16"><Loader2 className="w-6 h-6 animate-spin text-brand" /></div>
      ) : !result ? null : rows.length === 0 ? (
        <div className="text-center text-sm text-slate-400 bg-white border border-slate-200 rounded-xl p-10" data-testid="screener-empty">
          No rows match this screen.{filters.length > 0 && (
            <> <button onClick={() => applyFilters([])} className="font-semibold text-brand">Clear filters</button></>
          )}
        </div>
      ) : (
        <div className="bg-white border border-slate-200 rounded-xl overflow-hidden" data-testid="screener-grid">
          <div className="overflow-auto max-h-[640px]">
            <table className="w-full text-sm">
              <thead className="sticky top-0 z-10 bg-slate-50">
                <tr className="text-[11px] uppercase tracking-wider text-slate-400 font-bold">
                  {columns.map((c) => {
                    const sortable = fieldByName(c.field)?.sortable ?? false;
                    const active = sort?.field === c.field;
                    return (
                      <th key={c.field} onClick={sortable ? () => onSort(c.field) : undefined}
                        className={`py-2.5 px-3 whitespace-nowrap bg-slate-50 ${alignCls(c.align)} ${c.widthClass ?? ''} ${
                          sortable ? 'cursor-pointer select-none hover:text-brand' : ''} ${active ? 'text-brand' : ''}`}>
                        {c.label}{active ? (sort?.dir === 'asc' ? ' ▲' : ' ▼') : ''}
                      </th>
                    );
                  })}
                </tr>
              </thead>
              <tbody>
                {rows.map((row, i) => (
                  <tr key={`${offset}-${i}`} onClick={onRowClick ? () => onRowClick(row) : undefined}
                    className={`border-t border-slate-100 hover:bg-slate-50/60 ${onRowClick ? 'cursor-pointer' : ''}`}>
                    {columns.map((c) => (
                      <td key={c.field} className={`py-2 px-3 align-top ${alignCls(c.align)}`}>
                        {c.render ? c.render(row) : (
                          row[c.field] == null || row[c.field] === ''
                            ? <span className="text-slate-300">—</span>
                            : <span className="text-[13px] text-slate-600">{String(row[c.field])}</span>
                        )}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="flex items-center justify-between px-4 py-2 border-t border-slate-100">
            <span className="text-xs text-slate-400">{from.toLocaleString()}–{to.toLocaleString()} of {total.toLocaleString()}</span>
            <div className="flex items-center gap-1">
              <button onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))} disabled={offset === 0}
                className="flex items-center gap-1 px-2.5 py-1 rounded-md text-xs font-semibold border border-slate-200 text-slate-500 hover:text-brand disabled:opacity-40">
                <ChevronLeft className="w-3.5 h-3.5" /> Prev
              </button>
              <button onClick={() => setOffset(offset + PAGE_SIZE)} disabled={offset + PAGE_SIZE >= total}
                className="flex items-center gap-1 px-2.5 py-1 rounded-md text-xs font-semibold border border-slate-200 text-slate-500 hover:text-brand disabled:opacity-40">
                Next <ChevronRight className="w-3.5 h-3.5" />
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
