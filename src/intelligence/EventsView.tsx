// Curated event-history + analyst-in-the-loop validation (T4, the moat).
import { useEffect, useState } from 'react';
import { Loader2, History, RefreshCw, Check, Pencil, Flag, ExternalLink } from 'lucide-react';
import { useAuth } from '../auth/AuthContext';
import { listEvents, buildEvents, validateEvent, type CuratedEvent } from './api';

const STATUS_STYLE: Record<string, string> = {
  unvalidated: 'bg-slate-100 text-slate-500',
  confirmed: 'bg-emerald-100 text-emerald-700',
  corrected: 'bg-amber-100 text-amber-700',
  flagged: 'bg-rose-100 text-rose-700',
};
const TYPE_STYLE: Record<string, string> = {
  signal: 'bg-sky-100 text-sky-700', trial_change: 'bg-slate-200 text-slate-700',
  trial_readout: 'bg-emerald-100 text-emerald-700', pdufa: 'bg-rose-100 text-rose-700',
  deal: 'bg-violet-100 text-violet-700', approval: 'bg-emerald-100 text-emerald-700',
};

export function EventsView({ indication }: { indication: string }) {
  const { isAdmin } = useAuth();
  const [events, setEvents] = useState<CuratedEvent[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [typeFilter, setTypeFilter] = useState('all');
  const [statusFilter, setStatusFilter] = useState('all');

  const load = async () => {
    setLoading(true);
    try { setEvents((await listEvents(indication)).events); setError(null); }
    catch (e) { setError((e as Error).message); }
    finally { setLoading(false); }
  };
  useEffect(() => { void load(); }, [indication]);

  const doBuild = async () => {
    setBusy(true); setError(null);
    try { await buildEvents(indication); await load(); } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  };

  const doValidate = async (id: string, action: string) => {
    try {
      const note = action === 'correct' || action === 'flag'
        ? (window.prompt(`Note for "${action}"?`) || undefined) : undefined;
      await validateEvent(id, action, note);
      await load();
    } catch (e) { setError((e as Error).message); }
  };

  const confirmedPct = events.length
    ? Math.round(100 * events.filter((e) => e.validation_status !== 'unvalidated').length / events.length) : 0;
  const types = Array.from(new Set(events.map((e) => e.event_type))).sort();
  const statusCounts = events.reduce<Record<string, number>>((a, e) => {
    a[e.validation_status] = (a[e.validation_status] || 0) + 1; return a;
  }, {});
  const shown = events.filter((e) =>
    (typeFilter === 'all' || e.event_type === typeFilter) &&
    (statusFilter === 'all' || e.validation_status === statusFilter));
  const STATUSES = ['unvalidated', 'confirmed', 'corrected', 'flagged'];

  return (
    <div data-testid="events-view">
      <div className="flex flex-wrap items-center justify-between gap-3 mb-4">
        <div className="flex items-center gap-2">
          <h2 className="text-sm font-bold text-slate-700 flex items-center gap-1.5">
            <History className="w-4 h-4 text-brand" /> Curated event history
          </h2>
          <span className="text-xs text-slate-400">
            the proprietary, analyst-validated record — {events.length} events · {confirmedPct}% validated
          </span>
        </div>
        <div className="flex items-center gap-2">
          {events.length > 0 && (
            <>
              <select value={typeFilter} onChange={(e) => setTypeFilter(e.target.value)} data-testid="events-type-filter"
                className="border border-slate-200 rounded-md px-2 py-1.5 text-xs text-slate-600 outline-none focus:border-brand bg-white">
                <option value="all">All types</option>
                {types.map((t) => <option key={t} value={t}>{t.replace('_', ' ')}</option>)}
              </select>
              <select value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)} data-testid="events-status-filter"
                className="border border-slate-200 rounded-md px-2 py-1.5 text-xs text-slate-600 outline-none focus:border-brand bg-white">
                <option value="all">All statuses</option>
                {STATUSES.map((s) => <option key={s} value={s}>{s}</option>)}
              </select>
            </>
          )}
          {isAdmin && (
            <button onClick={() => void doBuild()} disabled={busy} data-testid="events-build"
              className="flex items-center gap-1.5 px-3 py-2 rounded-md text-xs font-bold border border-brand-100 text-brand hover:bg-brand-50 disabled:opacity-50">
              <RefreshCw className={`w-3.5 h-3.5 ${busy ? 'animate-spin' : ''}`} /> {busy ? 'Building…' : 'Build / refresh'}
            </button>
          )}
        </div>
      </div>

      {/* validation-status breakdown — click a chip to triage that bucket */}
      {events.length > 0 && (
        <div className="flex flex-wrap items-center gap-1.5 mb-4" data-testid="events-breakdown">
          {STATUSES.map((s) => (
            <button key={s} onClick={() => setStatusFilter(statusFilter === s ? 'all' : s)}
              className={`text-[11px] font-semibold px-2 py-0.5 rounded border border-transparent ${STATUS_STYLE[s]} ${statusFilter === s ? 'ring-1 ring-brand' : ''} ${statusCounts[s] ? '' : 'opacity-40'}`}>
              {statusCounts[s] || 0} {s}
            </button>
          ))}
        </div>
      )}

      {error && <div className="text-xs text-red-600 bg-red-50 border border-red-200 rounded-md px-3 py-2 mb-4">{error}</div>}

      {loading ? (
        <div className="flex items-center justify-center py-16"><Loader2 className="w-6 h-6 animate-spin text-brand" /></div>
      ) : events.length === 0 ? (
        <div className="text-center text-sm text-slate-400 bg-white border border-slate-200 rounded-xl p-10">
          No curated events yet.{isAdmin ? ' Hit ' : ' '}{isAdmin && <span className="font-semibold text-slate-600">Build / refresh</span>}
          {isAdmin ? ' to assemble the timeline from signals, catalysts and trial changes.' : ''}
        </div>
      ) : shown.length === 0 ? (
        <div className="text-center text-sm text-slate-400 bg-white border border-slate-200 rounded-xl p-10" data-testid="events-nomatch">
          No events match this filter.{' '}
          <button onClick={() => { setTypeFilter('all'); setStatusFilter('all'); }} className="font-semibold text-brand">Clear filters</button>
        </div>
      ) : (
        <div className="bg-white border border-slate-200 rounded-xl divide-y divide-slate-100" data-testid="events-list">
          {shown.map((e) => (
            <div key={e.id} className="flex items-start gap-3 px-4 py-3">
              <div className="w-24 shrink-0 text-xs text-slate-500 pt-0.5">{e.event_date || '—'}</div>
              <span className={`shrink-0 text-[10px] uppercase tracking-wider font-bold px-1.5 py-0.5 rounded ${TYPE_STYLE[e.event_type] || 'bg-slate-100 text-slate-600'}`}>
                {e.event_type.replace('_', ' ')}
              </span>
              <div className="flex-1 min-w-0">
                <p className="text-sm font-semibold text-slate-800 leading-snug">
                  {e.url ? <a href={e.url} target="_blank" rel="noreferrer" className="hover:text-brand inline-flex items-start gap-1">{e.title}<ExternalLink className="w-3 h-3 text-slate-300 mt-0.5 shrink-0" /></a> : e.title}
                </p>
                <p className="text-xs text-slate-400 mt-0.5">
                  {[e.company, e.asset, e.indication, e.magnitude].filter(Boolean).join(' · ')}
                  {e.so_what ? ` — ${e.so_what}` : ''}
                </p>
                {e.validation_note && <p className="text-[11px] text-amber-600 mt-0.5">note: {e.validation_note}</p>}
              </div>
              <div className="shrink-0 flex items-center gap-1">
                <span className={`text-[10px] uppercase tracking-wider font-bold px-1.5 py-0.5 rounded ${STATUS_STYLE[e.validation_status] || STATUS_STYLE.unvalidated}`}>
                  {e.validation_status}
                </span>
                <button onClick={() => void doValidate(e.id, 'confirm')} title="Confirm" data-testid="event-confirm"
                  className="p-1 rounded text-slate-400 hover:text-emerald-600"><Check className="w-3.5 h-3.5" /></button>
                <button onClick={() => void doValidate(e.id, 'correct')} title="Correct"
                  className="p-1 rounded text-slate-400 hover:text-amber-600"><Pencil className="w-3.5 h-3.5" /></button>
                <button onClick={() => void doValidate(e.id, 'flag')} title="Flag"
                  className="p-1 rounded text-slate-400 hover:text-rose-600"><Flag className="w-3.5 h-3.5" /></button>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
