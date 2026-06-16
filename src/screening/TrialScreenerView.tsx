// Trial screener (P019) — the generic Screener wired for trials. Default view
// is "next readouts": live trials sorted by soonest primary completion.
// Slice 3.1 adds the header actions: save the current screen (P022), reload a
// saved screen, and turn the screen into a change monitor (P038).
// Slice 4.4 adds the PQL bar: type a query, Enter compiles it server-side
// (POST /pql) and reseeds the screener with the compiled predicates.
import { useState } from 'react';
import { Bookmark, ChevronDown, Loader2, Terminal, Trash2 } from 'lucide-react';
import { Screener } from './Screener';
import { CreateMonitorModal } from './CreateMonitorModal';
import { TRIAL_COLUMNS, TRIAL_DEFAULT_SORT } from './configs/trial';
import { compilePql, pqlTopLevelPredicates, type FilterGroup, type Predicate, type ScreenRow, type SortSpec } from './api';
import { type SavedScreen, createScreen, deleteScreen, listScreens } from './monitorsApi';

// Live (non-terminal) statuses — the "next readouts" default screen.
const NEXT_READOUT_STATUSES = [
  'RECRUITING', 'ACTIVE_NOT_RECRUITING', 'NOT_YET_RECRUITING', 'ENROLLING_BY_INVITATION',
];

export function TrialScreenerView({ indication, onOpenTrial, initialFilters }: {
  indication: string;
  /** P026: open the in-app trial page. When absent, falls back to row.url. */
  onOpenTrial?: (nct: string) => void;
  /** P028-S010: seed editable filters from a cross-tab jump (matrix cell →
   *  screener). Replaces the "next readouts" default so halted trials show. */
  initialFilters?: Predicate[];
}) {
  const fixed: Predicate[] | undefined = indication && indication !== 'ALL'
    ? [{ field: 'indication', op: 'eq', value: indication }]
    : undefined;

  // P022 save flow: the Screener hands us its live filter/sort at click time;
  // we hold them while the name popover is open, then POST /screens.
  const [savePending, setSavePending] = useState<{ filter: FilterGroup | null; sort: SortSpec | null } | null>(null);
  const [saveName, setSaveName] = useState('');
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [savedName, setSavedName] = useState<string | null>(null); // brief confirmation

  // P038 monitor flow: undefined = modal closed (null is a valid empty filter).
  const [monitorFilter, setMonitorFilter] = useState<FilterGroup | null | undefined>(undefined);

  // Loading a saved screen: Screener owns its filter state (defaultFilters only
  // seeds useState), so we remount it with a fresh key + the saved predicates.
  const [loaded, setLoaded] = useState<{ key: number; name: string; filters: Predicate[]; sort: SortSpec | null } | null>(null);

  // Slice 4.4 PQL bar — collapsed by default; Enter compiles via POST /pql and
  // reuses the saved-screen remount path to apply the compiled predicates.
  const [pqlOpen, setPqlOpen] = useState(false);
  const [pqlText, setPqlText] = useState('');
  const [pqlBusy, setPqlBusy] = useState(false);
  const [pqlError, setPqlError] = useState<string | null>(null);
  const [pqlInfo, setPqlInfo] = useState<string | null>(null);

  const runPql = async () => {
    const query = pqlText.trim();
    if (!query || pqlBusy) return;
    setPqlBusy(true);
    setPqlError(null);
    setPqlInfo(null);
    try {
      const r = await compilePql(query);
      if (r.request.entity_type && r.request.entity_type !== 'trial') {
        setPqlError(`Query compiled to entity type "${r.request.entity_type}" — this screener shows trials.`);
        return;
      }
      const preds = pqlTopLevelPredicates(r.request.filter);
      // Same rule as applyScreen below: the locked indication context is
      // re-applied as a fixed predicate on every query, so drop indication
      // children to avoid doubling (or contradicting) it.
      const editable = fixed ? preds.filter((p) => p.field !== 'indication') : preds;
      setLoaded((prev) => ({
        key: (prev?.key ?? 0) + 1,
        name: 'PQL',
        filters: editable,
        sort: r.request.sort && r.request.sort.length > 0 ? r.request.sort[0] : null,
      }));
      setPqlInfo(`${r.result.total} result${r.result.total === 1 ? '' : 's'} · compiled`);
    } catch (e) {
      setPqlError((e as Error).message);
    } finally {
      setPqlBusy(false);
    }
  };

  const openTrial = (row: ScreenRow) => {
    if (onOpenTrial && typeof row.nct_id === 'string' && row.nct_id) { onOpenTrial(row.nct_id); return; }
    if (typeof row.url === 'string' && row.url) window.open(row.url, '_blank', 'noopener,noreferrer');
  };

  const startSave = (filter: FilterGroup | null, sort: SortSpec | null) => {
    setSavePending({ filter, sort });
    setSaveName('');
    setSaveError(null);
  };

  const doSave = async () => {
    if (!savePending || !saveName.trim() || saving) return;
    setSaving(true);
    setSaveError(null);
    try {
      const s = await createScreen({
        name: saveName.trim(),
        entity_type: 'trial',
        filter: savePending.filter,
        sort: savePending.sort ? [savePending.sort] : undefined,
      });
      setSavePending(null);
      setSavedName(s.name);
      setTimeout(() => setSavedName(null), 2500);
    } catch (e) {
      setSaveError((e as Error).message);
    } finally {
      setSaving(false);
    }
  };

  // Applying a saved screen: its filter stores the full effective set (fixed +
  // user chips). The current indication context is re-applied as a fixed
  // predicate on every query, so drop saved indication children to avoid
  // doubling (or contradicting) the locked context.
  const applyScreen = (s: SavedScreen) => {
    const children = s.filter?.children ?? [];
    const editable = fixed ? children.filter((p) => p.field !== 'indication') : children;
    setLoaded((prev) => ({
      key: (prev?.key ?? 0) + 1,
      name: s.name,
      filters: editable,
      sort: s.sort && s.sort.length > 0 ? s.sort[0] : null,
    }));
  };

  const screenerKey = loaded ? `saved-${loaded.key}` : 'default';
  const defaultFilters = loaded
    ? loaded.filters
    : initialFilters ?? [{ field: 'status', op: 'in', value: NEXT_READOUT_STATUSES }];
  const defaultSort = loaded?.sort ?? TRIAL_DEFAULT_SORT;

  return (
    <div className="relative">
      {/* Slim toolbar above the screener — saved-screen load + save feedback. */}
      <div className="flex items-center justify-end gap-2 mb-2">
        {savedName && (
          <span className="text-xs text-emerald-600 font-semibold" data-testid="screen-saved-tick">
            Saved “{savedName}”
          </span>
        )}
        {loaded && (
          <span className="text-xs text-slate-400">
            loaded <span className="font-semibold text-slate-600">{loaded.name}</span>
          </span>
        )}
        <button onClick={() => setPqlOpen((v) => !v)} data-testid="pql-toggle" title="Query trials with PQL"
          className={`flex items-center gap-1.5 px-2.5 py-1.5 rounded-md text-xs font-semibold border bg-white ${
            pqlOpen ? 'border-brand-100 text-brand' : 'border-slate-200 text-slate-500 hover:text-brand hover:border-brand-100'}`}>
          <Terminal className="w-3.5 h-3.5" /> PQL
        </button>
        <SavedScreensDropdown onPick={applyScreen} />
      </div>

      {/* Slice 4.4 — collapsible PQL input row. Enter compiles + reseeds. */}
      {pqlOpen && (
        <div className="mb-2" data-testid="pql-bar">
          <div className="flex items-center gap-2">
            <input value={pqlText} onChange={(e) => setPqlText(e.target.value)} autoFocus
              onKeyDown={(e) => { if (e.key === 'Enter') void runPql(); }}
              placeholder="phase>=2 and indication=MASH and status=RECRUITING"
              data-testid="pql-input"
              className="flex-1 bg-white border border-slate-200 rounded-md px-3 py-1.5 font-mono text-[13px] text-slate-700 outline-none focus:ring-2 focus:ring-brand-100 placeholder:text-slate-300" />
            <button onClick={() => void runPql()} disabled={pqlBusy || !pqlText.trim()} data-testid="pql-run"
              className="flex items-center gap-1.5 px-3 py-1.5 rounded-md text-xs font-bold bg-brand text-white hover:bg-brand-dark disabled:opacity-50">
              {pqlBusy ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Terminal className="w-3.5 h-3.5" />} Run
            </button>
          </div>
          {pqlError && (
            <p className="text-xs text-rose-600 mt-1" data-testid="pql-error">{pqlError}</p>
          )}
          {!pqlError && pqlInfo && (
            <p className="text-xs text-slate-400 mt-1" data-testid="pql-info">{pqlInfo}</p>
          )}
        </div>
      )}

      {/* Save-screen name popover (inline, not window.prompt) — anchored to the
          top-right toolbar, right under the Screener's "Save screen" button. */}
      {savePending && (
        <div className="absolute right-0 top-10 z-20 bg-white border border-slate-200 rounded-xl shadow-lg p-3 w-72" data-testid="save-screen-popover">
          <p className="text-[11px] uppercase tracking-wider text-slate-400 font-bold mb-1.5">Save screen</p>
          {saveError && <div className="text-xs text-red-600 bg-red-50 border border-red-200 rounded-md px-2 py-1.5 mb-2">{saveError}</div>}
          <input value={saveName} onChange={(e) => setSaveName(e.target.value)} autoFocus
            onKeyDown={(e) => { if (e.key === 'Enter') void doSave(); if (e.key === 'Escape') setSavePending(null); }}
            placeholder="Screen name" data-testid="save-screen-name"
            className="w-full bg-white border border-slate-200 rounded-md px-2 py-1.5 text-sm outline-none focus:ring-2 focus:ring-brand-100 mb-2" />
          <div className="flex items-center justify-end gap-1.5">
            <button onClick={() => setSavePending(null)} disabled={saving}
              className="px-2.5 py-1 rounded-md text-xs font-semibold text-slate-400 hover:text-slate-600 disabled:opacity-50">
              Cancel
            </button>
            <button onClick={() => void doSave()} disabled={saving || !saveName.trim()} data-testid="save-screen-confirm"
              className="flex items-center gap-1.5 px-2.5 py-1 rounded-md text-xs font-bold bg-brand text-white hover:bg-brand-dark disabled:opacity-50">
              {saving && <Loader2 className="w-3 h-3 animate-spin" />} Save
            </button>
          </div>
        </div>
      )}

      <Screener
        key={screenerKey}
        entityType="trial"
        title="Trial screener"
        columns={TRIAL_COLUMNS}
        fixedPredicates={fixed}
        defaultFilters={defaultFilters}
        defaultSort={defaultSort}
        facets={['status', 'phase']}
        onRowClick={openTrial}
        onSaveScreen={startSave}
        onCreateMonitor={(filter) => setMonitorFilter(filter)}
      />

      {monitorFilter !== undefined && (
        <CreateMonitorModal
          entityType="trial"
          filter={monitorFilter}
          onClose={() => setMonitorFilter(undefined)}
        />
      )}
    </div>
  );
}

// ── Saved screens dropdown (P022) — load on open, pick to apply, inline delete ─
function SavedScreensDropdown({ onPick }: { onPick: (s: SavedScreen) => void }) {
  const [open, setOpen] = useState(false);
  const [items, setItems] = useState<SavedScreen[] | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [confirmId, setConfirmId] = useState<string | null>(null);

  const toggle = () => {
    const next = !open;
    setOpen(next);
    setConfirmId(null);
    if (next) {
      setLoading(true);
      setError(null);
      listScreens('trial')
        .then((s) => { setItems(s); setLoading(false); })
        .catch((e) => { setError((e as Error).message); setLoading(false); });
    }
  };

  const remove = async (id: string) => {
    try {
      await deleteScreen(id);
      setItems((list) => (list ?? []).filter((s) => s.id !== id));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setConfirmId(null);
    }
  };

  return (
    <div className="relative">
      <button onClick={toggle} data-testid="saved-screens-toggle"
        className="flex items-center gap-1.5 px-2.5 py-1.5 rounded-md text-xs font-semibold border border-slate-200 text-slate-500 hover:text-brand hover:border-brand-100 bg-white">
        <Bookmark className="w-3.5 h-3.5" /> Saved screens <ChevronDown className="w-3 h-3" />
      </button>
      {open && (
        <>
          {/* click-away scrim (same idiom as TopNav/FeedPage menus) */}
          <span className="fixed inset-0 z-10" onClick={() => setOpen(false)} />
          <div className="absolute right-0 top-9 z-20 w-72 bg-white border border-slate-200 rounded-xl shadow-lg p-2" data-testid="saved-screens-menu">
            {error && <div className="text-xs text-red-600 bg-red-50 border border-red-200 rounded-md px-2 py-1.5 mb-1">{error}</div>}
            {loading ? (
              <div className="flex items-center gap-2 text-xs text-slate-400 px-2 py-2">
                <Loader2 className="w-3.5 h-3.5 animate-spin text-brand" /> Loading…
              </div>
            ) : !items || items.length === 0 ? (
              <p className="text-xs text-slate-400 px-2 py-2">
                No saved screens yet — build filters and hit <span className="font-semibold text-slate-600">Save screen</span>.
              </p>
            ) : (
              <div className="max-h-64 overflow-y-auto">
                {items.map((s) => {
                  const n = s.filter?.children.length ?? 0;
                  return (
                    <div key={s.id} className="flex items-center gap-1.5 rounded-lg px-2 py-1.5 hover:bg-slate-50 group">
                      <button onClick={() => { onPick(s); setOpen(false); }} data-testid="saved-screen-item"
                        className="flex-1 min-w-0 text-left">
                        <span className="block text-[13px] font-semibold text-slate-700 truncate">{s.name}</span>
                        <span className="block text-[11px] text-slate-400">{n} condition{n === 1 ? '' : 's'}</span>
                      </button>
                      {confirmId === s.id ? (
                        <button onClick={() => void remove(s.id)} data-testid="saved-screen-delete-confirm"
                          className="text-[11px] font-bold text-rose-600 bg-rose-50 border border-rose-200 rounded px-1.5 py-0.5 shrink-0">
                          Delete?
                        </button>
                      ) : (
                        <button onClick={() => setConfirmId(s.id)} title={`Delete ${s.name}`} data-testid="saved-screen-delete"
                          className="p-1 rounded text-slate-300 hover:text-rose-600 shrink-0">
                          <Trash2 className="w-3.5 h-3.5" />
                        </button>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        </>
      )}
    </div>
  );
}
