// Workflows — configure automated, recurring intelligence deliverables.
// v1: scheduled digests (scope + schedule + delivery, review-first or auto-send).
import { useEffect, useState, type ReactNode } from 'react';

import { useFeedKeys } from '../hooks/useFeedKeys';
import {
  Workflow as WorkflowIcon,
  Plus, Play, Pencil, Trash2, Loader2, X, RefreshCw, Clock,
} from 'lucide-react';

import {
  type Workflow, type WorkflowInput,
  createWorkflow, deleteWorkflow, listWorkflows, runWorkflow, updateWorkflow,
} from './api';

const WEEKDAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
const PRIORITIES = [
  { v: 'any', label: 'Any priority' },
  { v: 'low', label: 'Low and above' },
  { v: 'medium', label: 'Medium and above' },
  { v: 'high', label: 'High only' },
];
const WINDOWS = [
  { v: 24, label: 'Last 24 hours' },
  { v: 72, label: 'Last 3 days' },
  { v: 168, label: 'Last 7 days' },
];
// Friendly groups → the raw enrichment event_type values they cover.
const EVENT_GROUPS: { label: string; types: string[] }[] = [
  { label: 'Regulatory', types: ['regulatory_approval', 'regulatory_action', 'safety_signal'] },
  { label: 'Clinical trials', types: ['clinical_readout', 'trial_update'] },
  { label: 'Competitor moves', types: ['ma_licensing', 'pipeline_update'] },
  { label: 'Commercial / market access', types: ['commercial_launch'] },
];

const pad = (n: number) => String(n).padStart(2, '0');

function scheduleSummary(wf: Workflow): string {
  if (wf.trigger_type === 'event') return 'Real-time · on match';
  const time = `${pad(wf.hour)}:${pad(wf.minute)} UTC`;
  if (wf.frequency === 'weekly') {
    const d = wf.day_of_week == null ? 'Mon' : WEEKDAYS[wf.day_of_week] ?? 'Mon';
    return `Weekly · ${d} at ${time}`;
  }
  return `Daily at ${time}`;
}

function scopeSummary(wf: Workflow): string {
  const s = wf.scope || ({} as Workflow['scope']);
  const inds = s.indications?.length ? s.indications.join(', ') : 'All indications';
  const pr = (s.min_priority && s.min_priority !== 'any') ? `, ${s.min_priority}+` : '';
  const win = s.window_hours === 168 ? '7d' : s.window_hours === 72 ? '3d' : '24h';
  const ev = s.event_types?.length ? `, ${s.event_types.length} event types` : '';
  const wl = s.watchlist ? ', ★ my watchlist' : '';
  return `${inds}${pr}, ${win}${ev}${wl}`;
}

export function WorkflowsApp() {
  const [workflows, setWorkflows] = useState<Workflow[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);
  const [editingId, setEditingId] = useState<string | null>(null);

  const load = async () => {
    setError(null);
    try {
      setWorkflows(await listWorkflows());
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  if (loading) {
    return (
      <div className="flex-1 flex items-center justify-center">
        <Loader2 className="w-6 h-6 animate-spin text-brand" />
      </div>
    );
  }

  return (
    <div className="flex-1 min-h-0 overflow-y-auto bg-slate-50">
      <div className="max-w-4xl mx-auto w-full p-6 md:p-8">
        <div className="flex items-center justify-between mb-6">
          <div className="flex items-center gap-2.5">
            <div className="w-9 h-9 rounded-lg bg-brand/10 flex items-center justify-center">
              <WorkflowIcon className="w-5 h-5 text-brand" />
            </div>
            <div>
              <h1 className="text-lg font-bold text-slate-800">Workflows</h1>
              <p className="text-xs text-slate-400">
                Automated digests — pick what to watch, when, and where it goes.
              </p>
            </div>
          </div>
          <div className="flex items-center gap-2">
            <button onClick={() => void load()} className="p-2 text-slate-400 hover:text-brand" title="Refresh">
              <RefreshCw className="w-4 h-4" />
            </button>
            <button
              onClick={() => { setCreating(true); setEditingId(null); }}
              className="flex items-center gap-1.5 bg-brand text-white px-3 py-2 rounded-md text-sm font-semibold hover:bg-brand-dark transition-colors"
            >
              <Plus className="w-4 h-4" /> New workflow
            </button>
          </div>
        </div>

        {error && (
          <div className="text-xs text-red-600 bg-red-50 border border-red-200 rounded-md px-3 py-2 mb-4">
            {error}
          </div>
        )}

        {creating && (
          <WorkflowForm
            onCancel={() => setCreating(false)}
            onSaved={async () => { setCreating(false); await load(); }}
          />
        )}

        {workflows.length === 0 && !creating ? (
          <div className="text-center text-sm text-slate-400 bg-white border border-slate-200 rounded-xl p-10">
            No workflows yet. Click <span className="font-semibold text-slate-600">New workflow</span> to schedule your first digest.
          </div>
        ) : (
          <div className="space-y-3">
            {workflows.map((wf) =>
              editingId === wf.id ? (
                <WorkflowForm
                  key={wf.id}
                  initial={wf}
                  onCancel={() => setEditingId(null)}
                  onSaved={async () => { setEditingId(null); await load(); }}
                />
              ) : (
                <WorkflowCard
                  key={wf.id}
                  wf={wf}
                  onEdit={() => { setEditingId(wf.id); setCreating(false); }}
                  onChanged={load}
                />
              ),
            )}
          </div>
        )}
      </div>
    </div>
  );
}

// ── Card ────────────────────────────────────────────────────────────────────

function WorkflowCard({
  wf, onEdit, onChanged,
}: {
  wf: Workflow;
  onEdit: () => void;
  onChanged: () => void | Promise<void>;
}) {
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);

  const run = async (fn: () => Promise<unknown>) => {
    setBusy(true);
    setNote(null);
    try {
      await fn();
      await onChanged();
    } catch (e) {
      setNote((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const runNow = async () => {
    setBusy(true);
    setNote(null);
    try {
      const r = await runWorkflow(wf.id);
      setNote(
        r.status === 'empty'
          ? 'Ran — no matching items in the window.'
          : `Ran — ${r.item_count} item(s), ${r.detail || r.status}.`,
      );
      await onChanged();
    } catch (e) {
      setNote((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const mode = wf.delivery?.mode === 'auto_send' ? 'Auto-send' : 'Review-first';
  const channels = [
    wf.delivery?.email_recipients?.length ? `${wf.delivery.email_recipients.length} email` : null,
    wf.delivery?.slack ? 'Slack' : null,
  ].filter(Boolean).join(' · ') || 'no recipients';

  return (
    <div className="bg-white border border-slate-200 rounded-xl shadow-sm p-5">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="text-sm font-bold text-slate-800 flex items-center gap-2">
            {wf.name}
            {!wf.enabled && (
              <span className="text-[10px] uppercase font-bold text-slate-500 bg-slate-100 px-1.5 py-0.5 rounded">
                Paused
              </span>
            )}
            <span className="text-[10px] uppercase font-bold text-brand bg-brand/10 px-1.5 py-0.5 rounded">
              {mode}
            </span>
          </p>
          <p className="text-xs text-slate-500 mt-1 flex items-center gap-1.5">
            <Clock className="w-3.5 h-3.5" /> {scheduleSummary(wf)}
          </p>
          <p className="text-xs text-slate-400 mt-0.5">{scopeSummary(wf)} → {channels}</p>
          {wf.last_run_at && (
            <p className="text-[11px] text-slate-400 mt-0.5">
              Last run: {new Date(wf.last_run_at).toLocaleString()}
            </p>
          )}
          {note && <p className="text-[11px] text-slate-600 mt-2 bg-slate-50 border border-slate-100 rounded px-2 py-1">{note}</p>}
        </div>
        <div className="flex items-center gap-1.5 shrink-0">
          <button
            onClick={() => void run(() => updateWorkflow(wf.id, { enabled: !wf.enabled }))}
            disabled={busy}
            className="text-xs font-semibold text-slate-500 hover:text-slate-800 px-2 py-1 rounded border border-slate-200 disabled:opacity-50"
          >
            {wf.enabled ? 'Pause' : 'Enable'}
          </button>
          <button
            onClick={() => void runNow()}
            disabled={busy}
            className="flex items-center gap-1 text-xs font-semibold text-brand hover:text-brand-dark px-2 py-1 rounded border border-brand-100 disabled:opacity-50"
            title="Run now"
          >
            {busy ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Play className="w-3.5 h-3.5" />} Run now
          </button>
          <button onClick={onEdit} disabled={busy} className="text-slate-400 hover:text-brand p-1.5 rounded" title="Edit">
            <Pencil className="w-4 h-4" />
          </button>
          <button
            onClick={() => { if (confirm(`Delete workflow "${wf.name}"?`)) void run(() => deleteWorkflow(wf.id)); }}
            disabled={busy}
            className="text-slate-400 hover:text-red-500 p-1.5 rounded"
            title="Delete"
          >
            <Trash2 className="w-4 h-4" />
          </button>
        </div>
      </div>
    </div>
  );
}

// ── Create / edit form ────────────────────────────────────────────────────────

function selectedGroups(eventTypes: string[]): string[] {
  return EVENT_GROUPS.filter((g) => g.types.some((t) => eventTypes.includes(t))).map((g) => g.label);
}

function WorkflowForm({
  initial, onCancel, onSaved,
}: {
  initial?: Workflow;
  onCancel: () => void;
  onSaved: () => void | Promise<void>;
}) {
  const [name, setName] = useState(initial?.name ?? '');
  const [triggerType, setTriggerType] = useState(initial?.trigger_type ?? 'schedule');
  const [frequency, setFrequency] = useState(initial?.frequency ?? 'daily');
  const [dayOfWeek, setDayOfWeek] = useState<number>(initial?.day_of_week ?? 0);
  const [hour, setHour] = useState<number>(initial?.hour ?? 7);
  const [minute, setMinute] = useState<number>(initial?.minute ?? 0);
  const [indications, setIndications] = useState<string[]>(initial?.scope?.indications ?? []);
  const feedKeys = useFeedKeys();
  const [minPriority, setMinPriority] = useState(initial?.scope?.min_priority ?? 'any');
  const [windowHours, setWindowHours] = useState<number>(initial?.scope?.window_hours ?? 24);
  const [watchlist, setWatchlist] = useState<boolean>(initial?.scope?.watchlist ?? false);
  const [groups, setGroups] = useState<string[]>(selectedGroups(initial?.scope?.event_types ?? []));
  const [recipients, setRecipients] = useState((initial?.delivery?.email_recipients ?? []).join(', '));
  const [slack, setSlack] = useState(initial?.delivery?.slack ?? false);
  const [mode, setMode] = useState(initial?.delivery?.mode ?? 'review');
  const [enabled, setEnabled] = useState(initial?.enabled ?? true);
  const [action, setAction] = useState(initial?.action ?? 'digest');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const toggle = (arr: string[], v: string, set: (a: string[]) => void) =>
    set(arr.includes(v) ? arr.filter((x) => x !== v) : [...arr, v]);

  const submit = async () => {
    setBusy(true);
    setError(null);
    const event_types = EVENT_GROUPS.filter((g) => groups.includes(g.label)).flatMap((g) => g.types);
    const body: WorkflowInput = {
      name: name.trim(),
      enabled,
      trigger_type: triggerType,
      frequency,
      day_of_week: frequency === 'weekly' ? dayOfWeek : null,
      hour, minute,
      action,
      scope: { indications, min_priority: minPriority, event_types, window_hours: windowHours, watchlist },
      delivery: {
        email_recipients: recipients.split(/[,\n]/).map((s) => s.trim()).filter(Boolean),
        slack,
        mode,
      },
    };
    try {
      if (initial) await updateWorkflow(initial.id, body);
      else await createWorkflow(body);
      await onSaved();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="bg-white border border-slate-200 rounded-xl shadow-sm p-5 mb-4">
      <div className="flex items-center justify-between mb-4">
        <h2 className="text-sm font-bold text-slate-800">{initial ? 'Edit workflow' : 'New workflow'}</h2>
        <button onClick={onCancel} className="text-slate-400 hover:text-slate-600"><X className="w-4 h-4" /></button>
      </div>

      {error && (
        <div className="text-xs text-red-600 bg-red-50 border border-red-200 rounded-md px-3 py-2 mb-3">{error}</div>
      )}

      <Field label="Name">
        <input value={name} onChange={(e) => setName(e.target.value)} className={inputCls} placeholder="e.g. MASH weekly digest" />
      </Field>

      {/* Content type (A12) */}
      <SectionLabel>Content</SectionLabel>
      <div className="flex flex-wrap items-center gap-4 mb-4">
        <label className="flex items-center gap-1.5 text-sm text-slate-700">
          <input type="radio" checked={action === 'digest'} onChange={() => setAction('digest')} /> News digest (article roundup)
        </label>
        <label className="flex items-center gap-1.5 text-sm text-slate-700">
          <input type="radio" checked={action === 'intel_digest'} onChange={() => setAction('intel_digest')} /> Intelligence digest (what changed / what&apos;s coming)
        </label>
      </div>

      {/* Trigger */}
      <SectionLabel>Trigger</SectionLabel>
      <div className="flex flex-wrap items-center gap-4 mb-4">
        <label className="flex items-center gap-1.5 text-sm text-slate-700">
          <input type="radio" checked={triggerType === 'schedule'} onChange={() => setTriggerType('schedule')} /> On a schedule
        </label>
        <label className="flex items-center gap-1.5 text-sm text-slate-700">
          <input type="radio" checked={triggerType === 'event'} onChange={() => setTriggerType('event')} /> Real-time (when a matching item appears)
        </label>
      </div>

      {/* Schedule (only for scheduled trigger) */}
      {triggerType === 'schedule' ? (
        <>
          <SectionLabel>Schedule (UTC)</SectionLabel>
          <div className="flex flex-wrap items-center gap-2 mb-4">
            <select value={frequency} onChange={(e) => setFrequency(e.target.value)} className={selectCls}>
              <option value="daily">Daily</option>
              <option value="weekly">Weekly</option>
            </select>
            {frequency === 'weekly' && (
              <select value={dayOfWeek} onChange={(e) => setDayOfWeek(Number(e.target.value))} className={selectCls}>
                {WEEKDAYS.map((d, i) => <option key={d} value={i}>{d}</option>)}
              </select>
            )}
            <span className="text-sm text-slate-500">at</span>
            <select value={hour} onChange={(e) => setHour(Number(e.target.value))} className={selectCls}>
              {Array.from({ length: 24 }, (_, h) => <option key={h} value={h}>{pad(h)}</option>)}
            </select>
            <span className="text-sm text-slate-500">:</span>
            <select value={minute} onChange={(e) => setMinute(Number(e.target.value))} className={selectCls}>
              {[0, 15, 30, 45].map((m) => <option key={m} value={m}>{pad(m)}</option>)}
            </select>
            <span className="text-xs text-slate-400">UTC</span>
          </div>
        </>
      ) : (
        <p className="text-xs text-slate-500 bg-slate-50 border border-slate-100 rounded-lg p-3 mb-4">
          Fires the moment a newly-enriched article matches the scope below — no schedule.
        </p>
      )}

      {/* Scope */}
      <SectionLabel>What to include</SectionLabel>
      <div className="bg-slate-50 border border-slate-100 rounded-lg p-3 mb-4 space-y-3">
        <div>
          <p className="text-[11px] font-bold uppercase tracking-wider text-slate-500 mb-1.5">Indications (none = all)</p>
          <div className="flex flex-wrap gap-3">
            {feedKeys.map((ind) => (
              <label key={ind} className="flex items-center gap-1.5 text-sm text-slate-700">
                <input type="checkbox" className="accent-brand" checked={indications.includes(ind)}
                  onChange={() => toggle(indications, ind, setIndications)} />
                {ind}
              </label>
            ))}
          </div>
        </div>
        <div>
          <p className="text-[11px] font-bold uppercase tracking-wider text-slate-500 mb-1.5">Event types (none = all)</p>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-1.5">
            {EVENT_GROUPS.map((g) => (
              <label key={g.label} className="flex items-center gap-2 text-sm text-slate-700">
                <input type="checkbox" className="accent-brand" checked={groups.includes(g.label)}
                  onChange={() => toggle(groups, g.label, setGroups)} />
                {g.label}
              </label>
            ))}
          </div>
        </div>
        <div className="flex flex-wrap gap-3">
          <div>
            <p className="text-[11px] font-bold uppercase tracking-wider text-slate-500 mb-1">Min priority</p>
            <select value={minPriority} onChange={(e) => setMinPriority(e.target.value)} className={selectCls}>
              {PRIORITIES.map((p) => <option key={p.v} value={p.v}>{p.label}</option>)}
            </select>
          </div>
          <div>
            <p className="text-[11px] font-bold uppercase tracking-wider text-slate-500 mb-1">Time window</p>
            <select value={windowHours} onChange={(e) => setWindowHours(Number(e.target.value))} className={selectCls}>
              {WINDOWS.map((w) => <option key={w.v} value={w.v}>{w.label}</option>)}
            </select>
          </div>
        </div>
        <label className="flex items-center gap-2 text-sm text-slate-700">
          <input type="checkbox" className="accent-brand" checked={watchlist} onChange={(e) => setWatchlist(e.target.checked)} />
          Only entities I follow (my watchlist)
        </label>
      </div>

      {/* Delivery */}
      <SectionLabel>Delivery</SectionLabel>
      <div className="bg-slate-50 border border-slate-100 rounded-lg p-3 mb-4 space-y-3">
        <Field label="Email recipients (comma-separated)">
          <input value={recipients} onChange={(e) => setRecipients(e.target.value)} className={inputCls}
            placeholder="alice@co.com, bob@co.com" />
        </Field>
        <label className="flex items-center gap-2 text-sm text-slate-700">
          <input type="checkbox" className="accent-brand" checked={slack} onChange={(e) => setSlack(e.target.checked)} />
          Also post to Slack (uses the configured webhook)
        </label>
        <div className="flex items-center gap-4">
          <span className="text-[11px] font-bold uppercase tracking-wider text-slate-500">Send mode</span>
          <label className="flex items-center gap-1.5 text-sm text-slate-700">
            <input type="radio" checked={mode === 'review'} onChange={() => setMode('review')} /> Review first
          </label>
          <label className="flex items-center gap-1.5 text-sm text-slate-700">
            <input type="radio" checked={mode === 'auto_send'} onChange={() => setMode('auto_send')} /> Auto-send
          </label>
        </div>
      </div>

      <div className="flex items-center justify-between">
        <label className="flex items-center gap-2 text-sm text-slate-700">
          <input type="checkbox" className="accent-brand" checked={enabled} onChange={(e) => setEnabled(e.target.checked)} />
          Enabled
        </label>
        <div className="flex items-center gap-2">
          <button onClick={onCancel} className="px-3 py-2 text-sm font-semibold text-slate-500 hover:text-slate-700">Cancel</button>
          <button onClick={() => void submit()} disabled={busy || !name.trim()}
            className="flex items-center gap-1.5 bg-brand text-white px-4 py-2 rounded-md text-sm font-bold hover:bg-brand-dark transition-colors disabled:opacity-50">
            {busy && <Loader2 className="w-4 h-4 animate-spin" />} {initial ? 'Save changes' : 'Create workflow'}
          </button>
        </div>
      </div>
    </div>
  );
}

const inputCls =
  'w-full p-2 text-sm border border-slate-200 rounded-md outline-none focus:ring-2 focus:ring-brand-100 focus:border-brand';
const selectCls =
  'p-2 text-sm border border-slate-200 rounded-md outline-none focus:ring-2 focus:ring-brand-100 bg-white';

function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div>
      <label className="block text-[11px] font-bold uppercase tracking-wider text-slate-500 mb-1">{label}</label>
      {children}
    </div>
  );
}

function SectionLabel({ children }: { children: ReactNode }) {
  return <p className="text-[11px] font-bold uppercase tracking-wider text-slate-500 mb-2">{children}</p>;
}
