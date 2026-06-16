// Create-monitor modal (P038, slice 3.1) — preview-before-enable on every
// monitor: step 1 names the monitor + picks a cadence; "Preview" creates the
// monitor and immediately runs it so the user sees the baseline ("watching N")
// before committing. Enable keeps it; Cancel deletes the just-created monitor.
// Overlay reuses the app's modal idiom (SourcesView / ArticlePage): a fixed
// inset-0 slate scrim + centered white rounded-2xl card — no modal lib.
import { useState } from 'react';
import { Bell, Check, Loader2, X } from 'lucide-react';
import type { FilterGroup } from './api';
import {
  type Monitor, type MonitorCadence, type MonitorRunResult,
  createMonitor, deleteMonitor, runMonitorNow,
} from './monitorsApi';

const CADENCES: { id: MonitorCadence; label: string }[] = [
  { id: 'hourly', label: 'Hourly' },
  { id: '6h', label: 'Every 6 hours' },
  { id: 'daily', label: 'Daily' },
];

export function CreateMonitorModal({ entityType, filter, onClose, onCreated }: {
  entityType: string;
  /** The full effective filter the monitor will re-run on its cadence. */
  filter: FilterGroup | null;
  onClose: () => void;
  /** Fires when the user enables the previewed monitor. */
  onCreated?: (monitor: Monitor) => void;
}) {
  const [name, setName] = useState('');
  const [cadence, setCadence] = useState<MonitorCadence>('6h');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // step 2 state — the monitor exists on the server once these are set.
  const [created, setCreated] = useState<Monitor | null>(null);
  const [preview, setPreview] = useState<MonitorRunResult | null>(null);

  const noun = entityType === 'trial' ? 'trials' : `${entityType}s`;
  const conditionCount = filter?.children.length ?? 0;

  // Step 1 → 2: create the monitor, then run it immediately for the baseline.
  const doPreview = async () => {
    if (!name.trim() || busy) return;
    setBusy(true);
    setError(null);
    let m: Monitor | null = null;
    try {
      m = await createMonitor({
        name: name.trim(), entity_type: entityType, filter, cadence, channels: [],
      });
      const run = await runMonitorNow(m.id);
      setCreated(m);
      setPreview(run);
    } catch (e) {
      // If the baseline run failed after creation, don't leave an orphan behind.
      if (m) { try { await deleteMonitor(m.id); } catch { /* best effort */ } }
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  // Step 2 "Cancel" / X: the monitor was created for the preview — delete it.
  const discard = async () => {
    if (busy) return;
    if (!created) { onClose(); return; }
    setBusy(true);
    try { await deleteMonitor(created.id); } catch { /* best effort */ }
    setBusy(false);
    onClose();
  };

  const enable = () => {
    if (!created) return;
    onCreated?.(created);
    onClose();
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4" data-testid="create-monitor-modal">
      <div className="bg-white rounded-2xl shadow-2xl w-full max-w-md">
        <div className="border-b border-slate-100 px-5 py-4 flex justify-between items-center">
          <h3 className="font-bold text-slate-800 text-sm flex items-center gap-1.5">
            <Bell className="w-4 h-4 text-brand" /> {created ? 'Preview baseline' : 'Create monitor'}
          </h3>
          <button onClick={() => void discard()} title="Close" disabled={busy}
            className="p-1 text-slate-400 hover:text-slate-600 disabled:opacity-50">
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="p-5">
          {error && <div className="text-xs text-red-600 bg-red-50 border border-red-200 rounded-md px-3 py-2 mb-3">{error}</div>}

          {!created ? (
            <>
              <p className="text-xs text-slate-400 mb-3">
                Re-runs this screen ({conditionCount} condition{conditionCount === 1 ? '' : 's'}) on a cadence and
                alerts when {noun} enter, exit or change status. You will see the baseline before it goes live.
              </p>
              <label className="block text-[11px] uppercase tracking-wider text-slate-400 font-bold mb-1">Name</label>
              <input value={name} onChange={(e) => setName(e.target.value)} autoFocus
                onKeyDown={(e) => { if (e.key === 'Enter') void doPreview(); }}
                placeholder={`e.g. Late-stage ${entityType} watch`} data-testid="monitor-name"
                className="w-full bg-white border border-slate-200 rounded-md px-3 py-2 text-sm outline-none focus:ring-2 focus:ring-brand-100 mb-3" />
              <label className="block text-[11px] uppercase tracking-wider text-slate-400 font-bold mb-1">Cadence</label>
              <select value={cadence} onChange={(e) => setCadence(e.target.value as MonitorCadence)}
                className="w-full border border-slate-200 rounded-md px-2 py-2 text-sm text-slate-600 outline-none focus:border-brand bg-white mb-4">
                {CADENCES.map((c) => <option key={c.id} value={c.id}>{c.label}</option>)}
              </select>
              <div className="flex items-center justify-end gap-2">
                <button onClick={onClose} disabled={busy}
                  className="px-3 py-1.5 rounded-md text-xs font-semibold text-slate-400 hover:text-slate-600 disabled:opacity-50">
                  Cancel
                </button>
                <button onClick={() => void doPreview()} disabled={busy || !name.trim()} data-testid="monitor-preview"
                  className="flex items-center gap-1.5 px-3 py-1.5 rounded-md text-xs font-bold bg-brand text-white hover:bg-brand-dark disabled:opacity-50">
                  {busy ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Bell className="w-3.5 h-3.5" />}
                  {busy ? 'Running baseline…' : 'Preview'}
                </button>
              </div>
            </>
          ) : (
            <>
              <div className="bg-slate-50 border border-slate-200 rounded-xl px-4 py-3 mb-3" data-testid="monitor-baseline">
                <p className="text-sm font-bold text-slate-800">
                  Watching {(preview?.total ?? 0).toLocaleString()} {noun}
                </p>
                <p className="text-xs text-slate-500 mt-0.5">
                  Baseline captured — future runs alert on entries/exits/status flips.
                </p>
              </div>
              <p className="text-xs text-slate-400 mb-4">
                <span className="font-semibold text-slate-600">{created.name}</span> will re-run{' '}
                {cadence === 'hourly' ? 'hourly' : cadence === '6h' ? 'every 6 hours' : 'daily'} and surface changes
                in the Monitors tab. Cancel discards this monitor.
              </p>
              <div className="flex items-center justify-end gap-2">
                <button onClick={() => void discard()} disabled={busy} data-testid="monitor-discard"
                  className="px-3 py-1.5 rounded-md text-xs font-semibold text-slate-400 hover:text-slate-600 disabled:opacity-50">
                  {busy ? 'Discarding…' : 'Cancel'}
                </button>
                <button onClick={enable} disabled={busy} data-testid="monitor-enable"
                  className="flex items-center gap-1.5 px-3 py-1.5 rounded-md text-xs font-bold bg-brand text-white hover:bg-brand-dark disabled:opacity-50">
                  <Check className="w-3.5 h-3.5" /> Enable
                </button>
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
