// Review queue — the human gate every alert passes before it can be sent.
import { useCallback, useEffect, useState } from 'react';
import {
  ArrowUpCircle, Check, Pencil, RefreshCw, X,
} from 'lucide-react';
import {
  api, Paginated, ReviewActionType, ReviewQueueItem,
} from '../api';
import {
  EmptyState, ErrorBanner, Pagination, SectionCard, Spinner, StatusBadge,
  Tag, fmtDate,
} from '../components';

const PAGE = 20;

export function ReviewQueueView() {
  const [data, setData] = useState<Paginated<ReviewQueueItem> | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [offset, setOffset] = useState(0);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [editId, setEditId] = useState<string | null>(null);
  const [editSubject, setEditSubject] = useState('');
  const [editBody, setEditBody] = useState('');
  const [selected, setSelected] = useState<Set<string>>(new Set());

  const toggleSel = (id: string) =>
    setSelected((s) => { const n = new Set(s); n.has(id) ? n.delete(id) : n.add(id); return n; });

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setData(await api.reviewQueue({ limit: PAGE, offset }));
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to load review queue');
    } finally {
      setLoading(false);
    }
  }, [offset]);

  useEffect(() => { load(); }, [load]);

  const act = async (
    item: ReviewQueueItem,
    action: ReviewActionType,
    extra?: { edited_subject?: string; edited_body?: string },
  ) => {
    setBusyId(item.alert.id);
    setError(null);
    try {
      await api.submitReviewAction(item.alert.id, { action, ...extra });
      setEditId(null);
      // Approve/reject leave the queue; edit/escalate stay — simplest is a reload.
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Action failed');
    } finally {
      setBusyId(null);
    }
  };

  const startEdit = (item: ReviewQueueItem) => {
    setEditId(item.alert.id);
    setEditSubject(item.alert.subject ?? '');
    setEditBody(item.alert.body_text ?? '');
  };

  const bulkAct = async (action: ReviewActionType) => {
    const ids = [...selected];
    if (ids.length === 0) return;
    setBusyId('bulk');
    setError(null);
    try {
      for (const id of ids) await api.submitReviewAction(id, { action });
      setSelected(new Set());
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Bulk action failed');
    } finally {
      setBusyId(null);
    }
  };

  return (
    <div className="flex flex-col gap-6">
      <div className="flex items-center justify-between">
        <div>
          <h2 className="text-xl font-bold text-slate-800 tracking-tight">Review Queue</h2>
          <p className="text-sm text-slate-400">
            {data ? `${data.total} alerts awaiting sign-off` : 'Loading…'} · no alert is sent without human approval
          </p>
        </div>
        <button
          onClick={load}
          className="flex items-center gap-2 px-3 py-2 text-xs font-semibold rounded-lg border border-slate-200 text-slate-600 hover:bg-white"
        >
          <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
          Refresh
        </button>
      </div>

      {error && <ErrorBanner message={error} />}

      {selected.size > 0 && (
        <div className="flex items-center gap-3 bg-brand-50 border border-brand-100 rounded-lg px-4 py-2.5">
          <span className="text-sm font-bold text-slate-700">{selected.size} selected</span>
          <button onClick={() => bulkAct('approve')} disabled={busyId === 'bulk'}
            className="px-3 py-1.5 text-xs font-bold rounded-md bg-emerald-600 text-white hover:bg-emerald-700 disabled:opacity-50">
            Approve selected
          </button>
          <button onClick={() => bulkAct('reject')} disabled={busyId === 'bulk'}
            className="px-3 py-1.5 text-xs font-bold rounded-md bg-rose-600 text-white hover:bg-rose-700 disabled:opacity-50">
            Reject selected
          </button>
          <button onClick={() => setSelected(new Set())} className="text-xs font-semibold text-slate-400 hover:text-slate-600 ml-auto">Clear</button>
        </div>
      )}

      <SectionCard title="Pending Alerts">
        {loading && !data ? (
          <Spinner label="Loading review queue…" />
        ) : data && data.items.length === 0 ? (
          <EmptyState
            title="Review queue is empty"
            hint="High-priority enriched articles are promoted to alerts and land here for sign-off."
          />
        ) : data ? (
          <>
            <div className="divide-y divide-slate-100">
              {data.items.map((item) => {
                const editing = editId === item.alert.id;
                const busy = busyId === item.alert.id;
                return (
                  <div key={item.alert.id} className="p-6">
                    <div className="flex items-start justify-between gap-4">
                      <input type="checkbox" aria-label="select alert"
                        checked={selected.has(item.alert.id)}
                        onChange={() => toggleSel(item.alert.id)}
                        className="mt-1.5 w-4 h-4 shrink-0 accent-brand" />
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-2 mb-1">
                          {item.priority && <StatusBadge value={item.priority} />}
                          {item.priority_score != null && (
                            <span className="text-xs font-bold text-slate-500">
                              score {item.priority_score}
                            </span>
                          )}
                          {item.alert.alert_type && <Tag>{item.alert.alert_type}</Tag>}
                        </div>
                        <p className="font-bold text-slate-800 leading-snug">
                          {item.alert.subject || item.article_title || 'Untitled alert'}
                        </p>
                        {item.article_url && (
                          <a
                            href={item.article_url} target="_blank" rel="noreferrer"
                            className="text-[11px] text-pharma-accent break-all hover:underline"
                          >
                            {item.article_url}
                          </a>
                        )}
                      </div>
                      <span className="text-[11px] text-slate-400 shrink-0">
                        {fmtDate(item.alert.created_at)}
                      </span>
                    </div>

                    {item.summary && (
                      <p className="text-sm text-slate-600 mt-2">{item.summary}</p>
                    )}
                    {item.competitive_implications && (
                      <p className="text-sm text-slate-500 mt-2">
                        <span className="font-semibold text-slate-600">Implications: </span>
                        {item.competitive_implications}
                      </p>
                    )}
                    {item.recommended_action && (
                      <p className="text-sm text-slate-500 mt-1">
                        <span className="font-semibold text-slate-600">Recommended: </span>
                        {item.recommended_action}
                      </p>
                    )}

                    {editing && (
                      <div className="mt-3 flex flex-col gap-2 p-3 bg-slate-50 rounded-lg border border-slate-100">
                        <input
                          value={editSubject}
                          onChange={(e) => setEditSubject(e.target.value)}
                          placeholder="Alert subject"
                          className="text-sm border border-slate-200 rounded px-3 py-2 outline-none focus:border-pharma-accent"
                        />
                        <textarea
                          value={editBody}
                          onChange={(e) => setEditBody(e.target.value)}
                          placeholder="Alert body"
                          rows={4}
                          className="text-sm border border-slate-200 rounded px-3 py-2 outline-none focus:border-pharma-accent resize-y"
                        />
                        <div className="flex gap-2">
                          <button
                            disabled={busy}
                            onClick={() => act(item, 'edit', {
                              edited_subject: editSubject,
                              edited_body: editBody,
                            })}
                            className="px-3 py-1.5 text-xs font-semibold rounded bg-pharma-accent text-white hover:opacity-90 disabled:opacity-40"
                          >
                            Save edit
                          </button>
                          <button
                            onClick={() => setEditId(null)}
                            className="px-3 py-1.5 text-xs font-semibold rounded border border-slate-200 text-slate-600"
                          >
                            Cancel
                          </button>
                        </div>
                      </div>
                    )}

                    <div className="flex flex-wrap gap-2 mt-3">
                      <ActionBtn
                        tone="green" disabled={busy}
                        onClick={() => act(item, 'approve')}
                        icon={<Check className="w-3.5 h-3.5" />} label="Approve"
                      />
                      <ActionBtn
                        tone="red" disabled={busy}
                        onClick={() => act(item, 'reject')}
                        icon={<X className="w-3.5 h-3.5" />} label="Reject"
                      />
                      <ActionBtn
                        tone="slate" disabled={busy || editing}
                        onClick={() => startEdit(item)}
                        icon={<Pencil className="w-3.5 h-3.5" />} label="Edit"
                      />
                      <ActionBtn
                        tone="amber" disabled={busy}
                        onClick={() => act(item, 'escalate')}
                        icon={<ArrowUpCircle className="w-3.5 h-3.5" />} label="Escalate"
                      />
                    </div>
                  </div>
                );
              })}
            </div>
            <Pagination total={data.total} limit={PAGE} offset={offset} onChange={setOffset} />
          </>
        ) : null}
      </SectionCard>
    </div>
  );
}

function ActionBtn({
  tone, label, icon, onClick, disabled,
}: {
  tone: 'green' | 'red' | 'amber' | 'slate';
  label: string;
  icon: React.ReactNode;
  onClick: () => void;
  disabled?: boolean;
}) {
  const tones: Record<string, string> = {
    green: 'bg-emerald-600 text-white hover:bg-emerald-700',
    red: 'bg-red-600 text-white hover:bg-red-700',
    amber: 'bg-amber-500 text-white hover:bg-amber-600',
    slate: 'border border-slate-200 text-slate-600 hover:bg-slate-50',
  };
  return (
    <button
      onClick={onClick}
      disabled={disabled}
      className={`flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold rounded-lg disabled:opacity-40 ${tones[tone]}`}
    >
      {icon}
      {label}
    </button>
  );
}
