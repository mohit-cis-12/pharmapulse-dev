// Entity resolution review queue (P068-S011) — admin sub-view that lists
// ambiguous entity matches and lets an admin merge / keep-as-new / skip each.
// Backend is built in parallel; render the contract defensively.
import { useEffect, useState } from 'react';
import { GitMerge, Loader2, RefreshCw, SkipForward, Sparkles } from 'lucide-react';

import {
  type ResolutionAction,
  type ResolutionEntityType,
  type ResolutionQueueItem,
  type ResolveResult,
  decideResolution,
  listResolutionQueue,
  resolveEntity,
} from './resolutionApi';

const ENTITY_TYPES: ResolutionEntityType[] = ['company', 'asset', 'trial', 'person'];

/** Normalise a score (0–1 fraction or 0–100 percent) to a whole percent. */
function toPercent(score: number): number {
  return Math.round(score <= 1 ? score * 100 : score);
}

function scoreCls(pct: number): string {
  if (pct >= 90) return 'text-emerald-700 bg-emerald-50 border-emerald-200';
  if (pct >= 80) return 'text-amber-700 bg-amber-50 border-amber-200';
  return 'text-slate-600 bg-slate-50 border-slate-200';
}

/** Self-contained resolution-queue panel — embeds in the Admin panel. */
export function ResolutionQueue() {
  const [items, setItems] = useState<ResolutionQueueItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);

  const load = async () => {
    setError(null);
    setLoading(true);
    try {
      setItems(await listResolutionQueue('pending'));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void load();
  }, []);

  const decide = async (id: string, action: ResolutionAction, canonicalId?: string) => {
    setBusyId(id);
    setError(null);
    try {
      await decideResolution(id, action, canonicalId);
      setItems((list) => list.filter((it) => it.id !== id));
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
          Entity resolution queue
          <span className="text-[11px] font-bold text-brand bg-brand/10 px-1.5 py-0.5 rounded">
            {items.length}
          </span>
        </h2>
        <button
          onClick={() => void load()}
          className="p-2 text-slate-400 hover:text-brand transition-colors"
          title="Refresh"
        >
          <RefreshCw className="w-4 h-4" />
        </button>
      </div>

      <TestResolve />

      {error && (
        <div className="text-xs text-red-600 bg-red-50 border border-red-200 rounded-md px-3 py-2 mb-4">
          {error}
        </div>
      )}

      {loading ? (
        <div className="flex items-center justify-center py-16">
          <Loader2 className="w-6 h-6 animate-spin text-brand" />
        </div>
      ) : items.length === 0 ? (
        <p className="text-sm text-slate-400 bg-white border border-slate-200 rounded-xl p-5">
          No ambiguous matches waiting — resolution is keeping up.
        </p>
      ) : (
        <div className="space-y-3">
          {items.map((item) => (
            <QueueItemCard
              key={item.id}
              item={item}
              busy={busyId === item.id}
              onDecide={(action, canonicalId) => void decide(item.id, action, canonicalId)}
            />
          ))}
        </div>
      )}
    </div>
  );
}

// ── One queue item ──────────────────────────────────────────────────────────────

function QueueItemCard({
  item,
  busy,
  onDecide,
}: {
  item: ResolutionQueueItem;
  busy: boolean;
  onDecide: (action: ResolutionAction, canonicalId?: string) => void;
}) {
  return (
    <div className="bg-white border border-slate-200 rounded-xl shadow-sm p-5">
      <div className="flex items-start justify-between gap-3 mb-3">
        <div className="min-w-0">
          <p className="text-sm font-bold text-slate-800 flex items-center gap-2 flex-wrap">
            {item.mention}
            <span className="text-[10px] uppercase font-bold text-brand bg-brand/10 px-1.5 py-0.5 rounded">
              {item.entity_type}
            </span>
          </p>
          {item.context != null && (
            <p className="text-xs text-slate-500 mt-1 line-clamp-2">
              {typeof item.context === 'string' ? item.context : JSON.stringify(item.context)}
            </p>
          )}
        </div>
        <span className="text-[11px] text-slate-400 shrink-0">
          {item.created_at ? new Date(item.created_at).toLocaleString() : ''}
        </span>
      </div>

      {item.candidates.length === 0 ? (
        <p className="text-xs text-slate-400 bg-slate-50 border border-slate-100 rounded-lg p-3 mb-3">
          No candidates suggested.
        </p>
      ) : (
        <div className="bg-slate-50 border border-slate-100 rounded-lg divide-y divide-slate-100 mb-3">
          {item.candidates.map((c) => {
            const pct = toPercent(c.score);
            return (
              <div key={c.canonical_id} className="flex items-center gap-3 px-3 py-2">
                <span className="text-sm text-slate-700 flex-1 min-w-0 truncate">{c.name}</span>
                <span
                  className={`text-[11px] font-bold px-1.5 py-0.5 rounded border shrink-0 ${scoreCls(pct)}`}
                >
                  {pct}%
                </span>
                <button
                  onClick={() => onDecide('merge', c.canonical_id)}
                  disabled={busy}
                  className="flex items-center gap-1.5 text-xs font-semibold text-brand hover:text-brand-dark px-2 py-1 rounded border border-slate-200 bg-white disabled:opacity-50 shrink-0"
                >
                  <GitMerge className="w-3.5 h-3.5" /> Merge into this
                </button>
              </div>
            );
          })}
        </div>
      )}

      <div className="flex items-center justify-end gap-2">
        {busy && <Loader2 className="w-4 h-4 animate-spin text-brand" />}
        <button
          onClick={() => onDecide('new')}
          disabled={busy}
          className="text-xs font-semibold text-slate-600 hover:text-brand px-2 py-1.5 rounded border border-slate-200 disabled:opacity-50"
        >
          Keep as new entity
        </button>
        <button
          onClick={() => onDecide('skip')}
          disabled={busy}
          className="flex items-center gap-1.5 text-xs font-semibold text-slate-500 hover:text-slate-700 px-2 py-1.5 rounded border border-slate-200 disabled:opacity-50"
        >
          <SkipForward className="w-3.5 h-3.5" /> Skip
        </button>
      </div>
    </div>
  );
}

// ── Test resolve — try the resolver on any mention ─────────────────────────────

function TestResolve() {
  const [mention, setMention] = useState('');
  const [entityType, setEntityType] = useState<ResolutionEntityType>('company');
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<ResolveResult | null>(null);
  const [error, setError] = useState<string | null>(null);

  const run = async () => {
    setBusy(true);
    setError(null);
    setResult(null);
    try {
      setResult(await resolveEntity(mention.trim(), entityType));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="bg-white border border-slate-200 rounded-xl shadow-sm p-4 mb-4">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-[11px] font-bold uppercase tracking-wider text-slate-500 flex items-center gap-1.5">
          <Sparkles className="w-3.5 h-3.5 text-brand" /> Test resolve
        </span>
        <input
          type="text"
          value={mention}
          onChange={(e) => setMention(e.target.value)}
          placeholder="Mention, e.g. Pfizer Inc."
          className="flex-1 min-w-40 p-2 text-sm border border-slate-200 rounded-md outline-none focus:ring-2 focus:ring-brand-100 focus:border-brand"
        />
        <select
          value={entityType}
          onChange={(e) => setEntityType(e.target.value as ResolutionEntityType)}
          className="p-2 text-sm border border-slate-200 rounded-md outline-none focus:border-brand bg-white"
        >
          {ENTITY_TYPES.map((t) => (
            <option key={t} value={t}>{t}</option>
          ))}
        </select>
        <button
          onClick={() => void run()}
          disabled={busy || !mention.trim()}
          className="flex items-center gap-1.5 bg-brand text-white px-3 py-2 rounded-md text-sm font-semibold hover:bg-brand-dark transition-colors disabled:opacity-50"
        >
          {busy && <Loader2 className="w-4 h-4 animate-spin" />} Resolve
        </button>
      </div>

      {error && (
        <div className="text-xs text-red-600 bg-red-50 border border-red-200 rounded-md px-3 py-2 mt-3">
          {error}
        </div>
      )}

      {result && (
        <div className="flex flex-wrap items-center gap-3 text-xs text-slate-600 bg-slate-50 border border-slate-100 rounded-lg px-3 py-2 mt-3">
          <span>
            <span className="font-bold uppercase text-[10px] tracking-wider text-slate-400 mr-1">Entity</span>
            <span className="font-mono">{result.entity_id}</span>
          </span>
          <span>
            <span className="font-bold uppercase text-[10px] tracking-wider text-slate-400 mr-1">Confidence</span>
            {toPercent(result.confidence)}%
          </span>
          <span>
            <span className="font-bold uppercase text-[10px] tracking-wider text-slate-400 mr-1">Method</span>
            {result.method}
          </span>
        </div>
      )}
    </div>
  );
}
