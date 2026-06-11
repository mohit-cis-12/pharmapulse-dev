// Monitors (P038, slice 3.1) — Intelligence sub-view listing every change
// monitor: cadence, status, last-run baseline ("watching N") and the recent
// entry/exit/field-change events each run emitted. Monitors are created from
// the Trials screener ("Monitor" header action → preview-before-enable).
import { useEffect, useState } from 'react';
import {
  Bell, ChevronDown, ChevronUp, Loader2, Pause, Play, RefreshCw, Trash2,
} from 'lucide-react';
import {
  type Monitor, type MonitorEvent,
  deleteMonitor, listMonitors, pauseMonitor, resumeMonitor, runMonitorNow,
} from '../screening/monitorsApi';

// Relative "when" for run/event timestamps (same shape as the signals view).
function timeAgo(iso: string | null): string {
  if (!iso) return '';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  const s = Math.floor((Date.now() - d.getTime()) / 1000);
  if (s < 60) return 'just now';
  if (s < 3600) return `${Math.floor(s / 60)}m ago`;
  if (s < 86400) return `${Math.floor(s / 3600)}h ago`;
  const days = Math.floor(s / 86400);
  if (days < 30) return `${days}d ago`;
  return d.toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' });
}

const CADENCE_LABEL: Record<string, string> = { hourly: 'hourly', '6h': 'every 6h', daily: 'daily' };

// Terminal status flips (the high-value competitive tell) get the loudest
// treatment — same rose vocabulary as the screener's status pills.
const TERMINAL_RE = /TERMINATED|SUSPENDED|WITHDRAWN/i;

function eventBadge(e: MonitorEvent): { label: string; cls: string } {
  if (e.kind === 'added') return { label: 'added', cls: 'bg-emerald-100 text-emerald-700' };
  if (e.kind === 'removed') return { label: 'removed', cls: 'bg-slate-200 text-slate-600' };
  if (e.detail && TERMINAL_RE.test(e.detail)) return { label: 'status flip', cls: 'bg-rose-100 text-rose-700' };
  return { label: 'change', cls: 'bg-amber-100 text-amber-700' };
}

export function MonitorsView() {
  const [items, setItems] = useState<Monitor[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  const [runningId, setRunningId] = useState<string | null>(null);
  const [togglingId, setTogglingId] = useState<string | null>(null);
  const [confirmId, setConfirmId] = useState<string | null>(null);

  const load = async () => {
    try {
      setItems(await listMonitors());
      setError(null);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  };
  useEffect(() => { void load(); }, []);

  const toggleExpand = (id: string) => {
    setExpanded((s) => {
      const next = new Set(s);
      if (next.has(id)) next.delete(id); else next.add(id);
      return next;
    });
  };

  const runNow = async (m: Monitor) => {
    setRunningId(m.id);
    try { await runMonitorNow(m.id); await load(); }
    catch (e) { setError((e as Error).message); }
    finally { setRunningId(null); }
  };

  const togglePause = async (m: Monitor) => {
    setTogglingId(m.id);
    try {
      if (m.status === 'active') await pauseMonitor(m.id); else await resumeMonitor(m.id);
      await load();
    } catch (e) { setError((e as Error).message); }
    finally { setTogglingId(null); }
  };

  const remove = async (m: Monitor) => {
    try {
      await deleteMonitor(m.id);
      setItems((list) => list.filter((x) => x.id !== m.id));
    } catch (e) { setError((e as Error).message); }
    finally { setConfirmId(null); }
  };

  return (
    <>
      <div className="flex items-center gap-2 mb-4">
        <h2 className="text-sm font-bold text-slate-700 flex items-center gap-1.5">
          <Bell className="w-4 h-4 text-brand" /> Monitors
        </h2>
        <span className="text-xs text-slate-400">
          {items.length} monitor{items.length === 1 ? '' : 's'}
          {(() => {
            const paused = items.filter((m) => m.status === 'paused').length;
            return paused > 0 ? ` · ${paused} paused` : '';
          })()}
        </span>
      </div>

      {error && <div className="text-xs text-red-600 bg-red-50 border border-red-200 rounded-md px-3 py-2 mb-4">{error}</div>}

      {loading ? (
        <div className="flex items-center justify-center py-16"><Loader2 className="w-6 h-6 animate-spin text-brand" /></div>
      ) : items.length === 0 ? (
        <div className="text-center text-sm text-slate-400 bg-white border border-slate-200 rounded-xl p-10" data-testid="monitors-empty">
          No monitors yet — build a screen in <span className="font-semibold text-slate-600">Trials</span> and
          click <span className="font-semibold text-slate-600">Monitor</span>.
        </div>
      ) : (
        <div className="space-y-2">
          {items.map((m) => {
            const isOpen = expanded.has(m.id);
            const events = m.recent_events ?? [];
            const noun = m.entity_type === 'trial' ? 'trials' : `${m.entity_type}s`;
            return (
              <div key={m.id} className="bg-white border border-slate-200 rounded-xl px-4 py-3" data-testid="monitor-card">
                <div className="flex items-center gap-2 flex-wrap">
                  <span title={m.status === 'active' ? 'Active' : 'Paused'}
                    className={`w-2 h-2 rounded-full shrink-0 ${m.status === 'active' ? 'bg-emerald-500' : 'bg-slate-300'}`} />
                  <span className={`text-sm font-bold ${m.status === 'active' ? 'text-slate-800' : 'text-slate-400'}`}>{m.name}</span>
                  <span className="text-[10px] uppercase tracking-wider font-bold text-slate-500 bg-slate-100 px-1.5 py-0.5 rounded">{m.entity_type}</span>
                  <span className="text-[10px] uppercase tracking-wider font-bold text-slate-500 bg-slate-100 px-1.5 py-0.5 rounded">{CADENCE_LABEL[m.cadence] ?? m.cadence}</span>
                  {m.status === 'paused' && (
                    <span className="text-[10px] uppercase tracking-wider font-bold text-slate-400">paused</span>
                  )}
                  <span className="text-[11px] text-slate-400">
                    {m.last_run_at ? `last run ${timeAgo(m.last_run_at)}` : 'never run'}
                    {m.last_state ? ` · watching ${m.last_state.total.toLocaleString()} ${noun}` : ''}
                  </span>
                  <span className="flex-1" />
                  <div className="flex items-center gap-1 shrink-0">
                    <button onClick={() => void runNow(m)} disabled={runningId === m.id} title="Run now" data-testid="monitor-run-now"
                      className="flex items-center gap-1 px-2 py-1 rounded-md text-[11px] font-semibold border border-slate-200 text-slate-500 hover:text-brand disabled:opacity-50">
                      {runningId === m.id ? <Loader2 className="w-3 h-3 animate-spin" /> : <RefreshCw className="w-3 h-3" />} Run now
                    </button>
                    <button onClick={() => void togglePause(m)} disabled={togglingId === m.id}
                      title={m.status === 'active' ? 'Pause' : 'Resume'} data-testid="monitor-pause-resume"
                      className="flex items-center gap-1 px-2 py-1 rounded-md text-[11px] font-semibold border border-slate-200 text-slate-500 hover:text-brand disabled:opacity-50">
                      {m.status === 'active' ? <Pause className="w-3 h-3" /> : <Play className="w-3 h-3" />}
                      {m.status === 'active' ? 'Pause' : 'Resume'}
                    </button>
                    {confirmId === m.id ? (
                      <button onClick={() => void remove(m)} data-testid="monitor-delete-confirm"
                        className="px-2 py-1 rounded-md text-[11px] font-bold text-rose-600 bg-rose-50 border border-rose-200">
                        Delete?
                      </button>
                    ) : (
                      <button onClick={() => setConfirmId(m.id)} title="Delete monitor" data-testid="monitor-delete"
                        className="p-1 rounded text-slate-300 hover:text-rose-600">
                        <Trash2 className="w-3.5 h-3.5" />
                      </button>
                    )}
                    <button onClick={() => toggleExpand(m.id)} disabled={events.length === 0}
                      title={events.length === 0 ? 'No events yet' : isOpen ? 'Hide events' : `${events.length} recent events`}
                      data-testid="monitor-expand"
                      className="flex items-center gap-1 px-2 py-1 rounded-md text-[11px] font-semibold text-slate-400 hover:text-brand disabled:opacity-40">
                      {events.length} event{events.length === 1 ? '' : 's'}
                      {isOpen ? <ChevronUp className="w-3 h-3" /> : <ChevronDown className="w-3 h-3" />}
                    </button>
                  </div>
                </div>

                {isOpen && events.length > 0 && (
                  <div className="mt-2.5 pt-2.5 border-t border-slate-100 space-y-1" data-testid="monitor-events">
                    {events.map((e) => {
                      const b = eventBadge(e);
                      return (
                        <div key={e.id} className="flex items-center gap-2 text-xs rounded-lg px-2 py-1 hover:bg-slate-50">
                          <span className={`text-[9px] uppercase tracking-wider font-bold px-1.5 py-0.5 rounded shrink-0 ${b.cls}`}>{b.label}</span>
                          <span className="font-mono text-[11px] text-slate-600 shrink-0">{e.entity_key}</span>
                          <span className="flex-1 min-w-0 truncate text-slate-500" title={e.detail ?? undefined}>{e.detail || '—'}</span>
                          <span className="text-[11px] text-slate-400 shrink-0">{timeAgo(e.run_at)}</span>
                        </div>
                      );
                    })}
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
