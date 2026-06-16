// Alert rules (P039) — admin sub-view managing alert rules with conditions and
// the preview-before-enable flow: a new rule can only be created after a dry-run
// preview showed how often it would have fired. Backend is built in parallel;
// render the contract defensively.
import { useEffect, useState } from 'react';
import {
  BellRing,
  ChevronDown,
  ChevronUp,
  Loader2,
  Plus,
  RefreshCw,
  Send,
  Trash2,
  Zap,
} from 'lucide-react';
import { useAuth } from './AuthContext';
import {
  type AlertConditions,
  type AlertPreview,
  type AlertRule,
  type AlertSource,
  type AlertUrgency,
  type FlushDigestResult,
  type SweepResult,
  createAlertRule,
  deleteAlertRule,
  flushAlertDigest,
  listAlertRules,
  previewAlertRule,
  sweepAlertRules,
  updateAlertRule,
} from './alertRulesApi';

const SOURCES: { value: AlertSource; label: string }[] = [
  { value: 'trial_change', label: 'trial change' },
  { value: 'monitor_hit', label: 'monitor hit' },
  { value: 'catalyst_slip', label: 'catalyst slip' },
];

const sourceLabel = (s: string): string =>
  SOURCES.find((x) => x.value === s)?.label ?? s;

// Relative "when" for the last-swept timestamp (same shape as the monitors view).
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

/** One-line human summary of a rule's conditions, e.g. "materiality ≥ 50 · any field". */
function conditionsSummary(c: AlertConditions | null | undefined): string {
  const parts: string[] = [];
  if (c?.min_materiality != null) parts.push(`materiality ≥ ${c.min_materiality}`);
  if (c?.terminal_only) parts.push('terminal only');
  if (c?.indications && c.indications.length > 0) {
    parts.push(
      c.indications.length <= 2
        ? c.indications.join(', ')
        : `${c.indications.slice(0, 2).join(', ')} +${c.indications.length - 2}`,
    );
  }
  parts.push(c?.fields && c.fields.length > 0 ? c.fields.join(', ') : 'any field');
  return parts.join(' · ');
}

/** Self-contained alert-rules panel — embeds in the Admin panel. */
export function AlertRules() {
  const { user: me } = useAuth();
  const [rules, setRules] = useState<AlertRule[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [showForm, setShowForm] = useState(false);

  const load = async () => {
    setError(null);
    setLoading(true);
    try {
      setRules(await listAlertRules());
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void load();
  }, []);

  const toggleEnabled = async (rule: AlertRule) => {
    setBusyId(rule.id);
    setError(null);
    try {
      const updated = await updateAlertRule(rule.id, { enabled: !rule.enabled });
      setRules((list) => list.map((r) => (r.id === rule.id ? { ...r, ...updated } : r)));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusyId(null);
    }
  };

  const remove = async (rule: AlertRule) => {
    setBusyId(rule.id);
    setError(null);
    try {
      await deleteAlertRule(rule.id);
      setRules((list) => list.filter((r) => r.id !== rule.id));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusyId(null);
    }
  };

  return (
    <div>
      <div className="flex items-center justify-between mb-4">
        <h2 className="text-sm font-bold text-slate-800 flex items-center gap-2">
          Alert rules
          <span className="text-[11px] font-bold text-brand bg-brand/10 px-1.5 py-0.5 rounded">
            {rules.length}
          </span>
        </h2>
        <div className="flex items-center gap-2">
          <button
            onClick={() => void load()}
            className="p-2 text-slate-400 hover:text-brand transition-colors"
            title="Refresh"
          >
            <RefreshCw className="w-4 h-4" />
          </button>
          <button
            onClick={() => setShowForm((v) => !v)}
            className="flex items-center gap-1.5 bg-brand text-white px-3 py-2 rounded-md text-sm font-semibold hover:bg-brand-dark transition-colors"
          >
            {showForm ? <ChevronUp className="w-4 h-4" /> : <Plus className="w-4 h-4" />} New rule
          </button>
        </div>
      </div>

      {error && (
        <div className="text-xs text-red-600 bg-red-50 border border-red-200 rounded-md px-3 py-2 mb-4">
          {error}
        </div>
      )}

      {showForm && (
        <NewRuleForm
          onClose={() => setShowForm(false)}
          onCreated={(rule) => {
            setShowForm(false);
            setRules((list) => [rule, ...list]);
          }}
        />
      )}

      {loading ? (
        <div className="flex items-center justify-center py-16">
          <Loader2 className="w-6 h-6 animate-spin text-brand" />
        </div>
      ) : rules.length === 0 ? (
        <p className="text-sm text-slate-400 bg-white border border-slate-200 rounded-xl p-5">
          No alert rules yet — create one to get notified about pipeline changes.
        </p>
      ) : (
        <div className="space-y-3">
          {rules.map((rule) => (
            <RuleCard
              key={rule.id}
              rule={rule}
              isOwn={rule.owner_user_id != null && rule.owner_user_id === me?.id}
              busy={busyId === rule.id}
              onToggle={() => void toggleEnabled(rule)}
              onDelete={() => void remove(rule)}
            />
          ))}
        </div>
      )}

      <OpsRow />
    </div>
  );
}

// ── One rule ────────────────────────────────────────────────────────────────────

function RuleCard({
  rule,
  isOwn,
  busy,
  onToggle,
  onDelete,
}: {
  rule: AlertRule;
  isOwn: boolean;
  busy: boolean;
  onToggle: () => void;
  onDelete: () => void;
}) {
  const [confirming, setConfirming] = useState(false);
  const immediate = rule.urgency === 'immediate';

  return (
    <div className="bg-white border border-slate-200 rounded-xl shadow-sm p-4">
      <div className="flex items-center gap-3 flex-wrap">
        <div className="flex-1 min-w-0">
          <p className="text-sm font-bold text-slate-800 flex items-center gap-2 flex-wrap">
            <span className="truncate">{rule.name}</span>
            {rule.owner_user_id == null && (
              <span className="text-[10px] uppercase font-bold text-slate-500 bg-slate-100 px-1.5 py-0.5 rounded shrink-0">
                System
              </span>
            )}
            <span className="text-[10px] uppercase font-bold text-brand bg-brand/10 px-1.5 py-0.5 rounded shrink-0">
              {sourceLabel(rule.source)}
            </span>
            <span
              className={`text-[10px] uppercase font-bold px-1.5 py-0.5 rounded shrink-0 ${
                immediate ? 'text-rose-700 bg-rose-100' : 'text-slate-600 bg-slate-200'
              }`}
            >
              {rule.urgency}
            </span>
          </p>
          <p className="text-xs text-slate-500 mt-1 truncate">{conditionsSummary(rule.conditions)}</p>
        </div>

        <span className="text-[11px] text-slate-400 shrink-0">
          {rule.last_swept_at ? `swept ${timeAgo(rule.last_swept_at)}` : 'never swept'}
        </span>

        {busy && <Loader2 className="w-4 h-4 animate-spin text-brand shrink-0" />}

        {/* Enabled toggle — PATCH {enabled} */}
        <button
          onClick={onToggle}
          disabled={busy}
          role="switch"
          aria-checked={rule.enabled}
          title={rule.enabled ? 'Disable rule' : 'Enable rule'}
          className={`relative w-9 h-5 rounded-full transition-colors shrink-0 disabled:opacity-50 ${
            rule.enabled ? 'bg-brand' : 'bg-slate-300'
          }`}
        >
          <span
            className={`absolute top-0.5 w-4 h-4 rounded-full bg-white shadow transition-all ${
              rule.enabled ? 'left-[18px]' : 'left-0.5'
            }`}
          />
        </button>

        {isOwn &&
          (confirming ? (
            <span className="flex items-center gap-1.5 shrink-0">
              <button
                onClick={() => {
                  setConfirming(false);
                  onDelete();
                }}
                disabled={busy}
                className="text-xs font-semibold text-red-600 hover:text-red-700 px-2 py-1 rounded border border-red-200 bg-red-50 disabled:opacity-50"
              >
                Delete
              </button>
              <button
                onClick={() => setConfirming(false)}
                className="text-xs font-semibold text-slate-500 hover:text-slate-700 px-2 py-1 rounded border border-slate-200"
              >
                Cancel
              </button>
            </span>
          ) : (
            <button
              onClick={() => setConfirming(true)}
              disabled={busy}
              className="text-slate-400 hover:text-red-500 p-1.5 rounded disabled:opacity-50 shrink-0"
              title="Delete rule"
            >
              <Trash2 className="w-4 h-4" />
            </button>
          ))}
      </div>
    </div>
  );
}

// ── New rule form (collapsible) — preview-before-enable ─────────────────────────

function NewRuleForm({
  onClose,
  onCreated,
}: {
  onClose: () => void;
  onCreated: (rule: AlertRule) => void;
}) {
  const [name, setName] = useState('');
  const [source, setSource] = useState<AlertSource>('trial_change');
  const [minMateriality, setMinMateriality] = useState('50');
  const [terminalOnly, setTerminalOnly] = useState(false);
  const [urgency, setUrgency] = useState<AlertUrgency>('digest');
  const [preview, setPreview] = useState<AlertPreview | null>(null);
  const [previewing, setPreviewing] = useState(false);
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const conditions = (): AlertConditions => {
    const c: AlertConditions = {};
    const n = Number(minMateriality);
    if (minMateriality.trim() !== '' && Number.isFinite(n)) c.min_materiality = n;
    if (terminalOnly) c.terminal_only = true;
    return c;
  };

  // The preview is only valid for the source/conditions it ran against —
  // changing either invalidates it (the preview-before-enable decision).
  const invalidatePreview = () => setPreview(null);

  const runPreview = async () => {
    setPreviewing(true);
    setError(null);
    try {
      setPreview(await previewAlertRule(source, conditions(), 30));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setPreviewing(false);
    }
  };

  const create = async () => {
    setCreating(true);
    setError(null);
    try {
      const rule = await createAlertRule({
        name: name.trim(),
        source,
        conditions: conditions(),
        urgency,
      });
      onCreated(rule);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setCreating(false);
    }
  };

  const selectCls =
    'p-2 text-sm border border-slate-200 rounded-md outline-none focus:border-brand bg-white w-full';

  return (
    <div className="bg-white border border-slate-200 rounded-xl shadow-sm p-5 mb-4">
      <div className="flex items-center justify-between mb-4">
        <h3 className="text-sm font-bold text-slate-800 flex items-center gap-2">
          <BellRing className="w-4 h-4 text-brand" /> New alert rule
        </h3>
        <button onClick={onClose} className="text-slate-400 hover:text-slate-600">
          <ChevronUp className="w-4 h-4" />
        </button>
      </div>

      {error && (
        <div className="text-xs text-red-600 bg-red-50 border border-red-200 rounded-md px-3 py-2 mb-3">
          {error}
        </div>
      )}

      <div className="grid grid-cols-1 sm:grid-cols-4 gap-3 mb-3">
        <div>
          <label className="block text-[11px] font-bold uppercase tracking-wider text-slate-500 mb-1">
            Name
          </label>
          <input
            type="text"
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="e.g. Terminal flips in NSCLC"
            className="w-full p-2 text-sm border border-slate-200 rounded-md outline-none focus:ring-2 focus:ring-brand-100 focus:border-brand"
          />
        </div>
        <div>
          <label className="block text-[11px] font-bold uppercase tracking-wider text-slate-500 mb-1">
            Source
          </label>
          <select
            value={source}
            onChange={(e) => {
              setSource(e.target.value as AlertSource);
              invalidatePreview();
            }}
            className={selectCls}
          >
            {SOURCES.map((s) => (
              <option key={s.value} value={s.value}>{s.label}</option>
            ))}
          </select>
        </div>
        <div>
          <label className="block text-[11px] font-bold uppercase tracking-wider text-slate-500 mb-1">
            Min materiality
          </label>
          <input
            type="number"
            value={minMateriality}
            onChange={(e) => {
              setMinMateriality(e.target.value);
              invalidatePreview();
            }}
            min={0}
            max={100}
            className="w-full p-2 text-sm border border-slate-200 rounded-md outline-none focus:ring-2 focus:ring-brand-100 focus:border-brand"
          />
        </div>
        <div>
          <label className="block text-[11px] font-bold uppercase tracking-wider text-slate-500 mb-1">
            Urgency
          </label>
          <select
            value={urgency}
            onChange={(e) => setUrgency(e.target.value as AlertUrgency)}
            className={selectCls}
          >
            <option value="digest">digest</option>
            <option value="immediate">immediate</option>
          </select>
        </div>
      </div>

      <label className="flex items-center gap-2 text-sm text-slate-700 cursor-pointer mb-4">
        <input
          type="checkbox"
          checked={terminalOnly}
          onChange={(e) => {
            setTerminalOnly(e.target.checked);
            invalidatePreview();
          }}
          className="accent-brand"
        />
        Terminal status changes only (terminated / suspended / withdrawn)
      </label>

      {preview && (
        <div className="bg-slate-50 border border-slate-100 rounded-lg px-3 py-2.5 mb-4">
          <p className="text-sm font-semibold text-slate-700">
            Would have fired {preview.count} time{preview.count === 1 ? '' : 's'} in the last 30 days
          </p>
          {preview.sample.length > 0 && (
            <ul className="mt-1.5 space-y-0.5">
              {preview.sample.slice(0, 5).map((line, i) => (
                <li key={i} className="text-xs text-slate-500 truncate">· {line}</li>
              ))}
            </ul>
          )}
        </div>
      )}

      <div className="flex flex-wrap items-center justify-end gap-2">
        {!preview && (
          <span className="text-[11px] text-slate-400 mr-auto">
            Run a preview before you can create the rule.
          </span>
        )}
        <button
          onClick={() => void runPreview()}
          disabled={previewing}
          className="flex items-center gap-1.5 text-sm font-semibold text-brand hover:text-brand-dark px-3 py-2 rounded-md border border-slate-200 bg-white disabled:opacity-50"
        >
          {previewing ? <Loader2 className="w-4 h-4 animate-spin" /> : <ChevronDown className="w-4 h-4" />}
          Preview
        </button>
        <button
          onClick={() => void create()}
          disabled={creating || !preview || !name.trim()}
          title={!preview ? 'Run a preview first' : undefined}
          className="flex items-center gap-1.5 bg-brand text-white px-4 py-2 rounded-md text-sm font-bold hover:bg-brand-dark transition-colors disabled:opacity-40"
        >
          {creating && <Loader2 className="w-4 h-4 animate-spin" />} Create rule
        </button>
      </div>
    </div>
  );
}

// ── Ops row — manual sweep / digest flush (admin) ───────────────────────────────

function OpsRow() {
  const [sweeping, setSweeping] = useState(false);
  const [flushing, setFlushing] = useState(false);
  const [sweep, setSweep] = useState<SweepResult | null>(null);
  const [flush, setFlush] = useState<FlushDigestResult | null>(null);
  const [error, setError] = useState<string | null>(null);

  const runSweep = async () => {
    setSweeping(true);
    setError(null);
    try {
      setSweep(await sweepAlertRules());
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSweeping(false);
    }
  };

  const runFlush = async () => {
    setFlushing(true);
    setError(null);
    try {
      setFlush(await flushAlertDigest());
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setFlushing(false);
    }
  };

  return (
    <div className="mt-6">
      <div className="flex flex-wrap items-center gap-2 text-xs text-slate-500">
        <span className="text-[11px] font-bold uppercase tracking-wider text-slate-500">Ops</span>
        <button
          onClick={() => void runSweep()}
          disabled={sweeping}
          className="flex items-center gap-1.5 text-xs font-semibold text-slate-600 hover:text-brand px-2 py-1.5 rounded border border-slate-200 bg-white disabled:opacity-50"
        >
          {sweeping ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Zap className="w-3.5 h-3.5" />}
          Sweep now
        </button>
        {sweep && (
          <span className="text-[11px] text-slate-500">
            {sweep.rules} rules · {sweep.candidates} candidates · {sweep.fired_immediate} fired · {sweep.queued_digest} queued
          </span>
        )}
        <button
          onClick={() => void runFlush()}
          disabled={flushing}
          className="flex items-center gap-1.5 text-xs font-semibold text-slate-600 hover:text-brand px-2 py-1.5 rounded border border-slate-200 bg-white disabled:opacity-50"
        >
          {flushing ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Send className="w-3.5 h-3.5" />}
          Flush digest
        </button>
        {flush && (
          <span className="text-[11px] text-slate-500">
            {flush.digests_created} digests · {flush.items} items
          </span>
        )}
      </div>
      {error && (
        <div className="text-xs text-red-600 bg-red-50 border border-red-200 rounded-md px-3 py-2 mt-2">
          {error}
        </div>
      )}
    </div>
  );
}
