// CI Scientists Live — event detail (DOCS 10 §2 EventPage). Phase 0: details,
// edit, cancel + a Go-Live entry point (the Capture Studio lands in Phase 1).
import { useEffect, useState } from 'react';
import { ArrowLeft, Pencil, Ban, Radio, ExternalLink, Clock, FileText, Loader2 } from 'lucide-react';
import { useAuth } from '../auth/AuthContext';
import {
  liveApi, EVENT_TYPE_LABEL, STATUS_STYLE,
  type LiveConfig, type LiveEvent, type LiveEventDetail,
} from './api';
import { EventFormModal } from './EventFormModal';

export function EventPage({
  config, eventId, onBack, onChanged, onGoLive, onOpenProcessing, onOpenReview,
}: {
  config: LiveConfig;
  eventId: string;
  onBack: () => void;
  onChanged: () => void;
  onGoLive?: (ev: LiveEvent) => void;
  onOpenProcessing?: (id: string) => void;
  onOpenReview?: (id: string) => void;
}) {
  const { can } = useAuth();
  const canManage = can('live.manage');
  const [detail, setDetail] = useState<LiveEventDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [editing, setEditing] = useState(false);

  const load = () => {
    setLoading(true); setError(null);
    liveApi.getEvent(eventId)
      .then(setDetail)
      .catch((e) => setError(e instanceof Error ? e.message : 'Failed to load event'))
      .finally(() => setLoading(false));
  };
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(load, [eventId]);

  const cancel = async () => {
    if (!detail) return;
    if (!window.confirm('Cancel this event? Its calendar catalyst will be marked cancelled.')) return;
    try { await liveApi.cancelEvent(eventId); load(); onChanged(); }
    catch (e) { setError(e instanceof Error ? e.message : 'Could not cancel'); }
  };

  if (loading) return <Shell onBack={onBack}><div className="text-center py-16 text-slate-400 text-sm">Loading…</div></Shell>;
  if (error || !detail) return <Shell onBack={onBack}><div className="text-[13px] text-red-600 bg-red-50 border border-red-100 rounded-lg px-4 py-3">{error ?? 'Not found'}</div></Shell>;

  const ev = detail.event;
  const st = STATUS_STYLE[ev.status];
  const when = new Date(ev.starts_at);
  const canGoLive = ['scheduled', 'live'].includes(ev.status);

  return (
    <Shell onBack={onBack}>
      <div className="bg-white border border-slate-200 rounded-2xl overflow-hidden">
        <div className="px-6 py-5 border-b border-slate-100">
          <div className="flex items-start justify-between gap-4">
            <div className="min-w-0">
              <div className="flex items-center gap-2 mb-1">
                <span className={`text-[10px] font-bold px-2 py-0.5 rounded-full ${st.cls}`}>{st.label}</span>
                <span className="text-[12px] text-slate-500">{EVENT_TYPE_LABEL[ev.event_type] ?? ev.event_type}</span>
              </div>
              <h1 className="text-xl font-bold text-slate-800">{ev.title}</h1>
              <div className="text-[13px] text-slate-500 mt-1 flex items-center gap-2 flex-wrap">
                {ev.company && <span className="font-semibold text-slate-600">{ev.company}{ev.ticker ? ` (${ev.ticker})` : ''}</span>}
                <span className="flex items-center gap-1"><Clock className="w-3.5 h-3.5" />
                  {when.toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })} · {ev.timezone}
                </span>
                <span>· {ev.duration_min} min</span>
              </div>
              <div className="flex items-center gap-1.5 mt-2">
                {ev.feed_keys.map((k) => (
                  <span key={k} className="text-[11px] font-semibold bg-brand-50 text-brand px-2 py-0.5 rounded">{k}</span>
                ))}
              </div>
            </div>
            <div className="flex flex-col gap-2 shrink-0">
              {canGoLive && (
                <button data-testid="go-live-btn"
                        onClick={() => onGoLive?.(ev)}
                        className="flex items-center gap-1.5 px-4 py-2 text-[13px] font-bold rounded-lg bg-red-600 text-white hover:bg-red-700">
                  <Radio className="w-4 h-4" /> Go Live
                </button>
              )}
              {ev.status === 'processing' && (
                <button data-testid="view-processing-btn"
                        onClick={() => onOpenProcessing?.(ev.id)}
                        className="flex items-center gap-1.5 px-4 py-2 text-[13px] font-bold rounded-lg bg-amber-500 text-white hover:bg-amber-600">
                  <Loader2 className="w-4 h-4" /> View processing
                </button>
              )}
              {(ev.status === 'ready' || ev.status === 'shipped') && (
                <button data-testid="review-ship-btn"
                        onClick={() => onOpenReview?.(ev.id)}
                        className="flex items-center gap-1.5 px-4 py-2 text-[13px] font-bold rounded-lg bg-indigo-600 text-white hover:bg-indigo-700">
                  <FileText className="w-4 h-4" /> {ev.status === 'shipped' ? 'Review' : 'Review & Ship'}
                </button>
              )}
              {canManage && ev.status !== 'shipped' && ev.status !== 'cancelled' && (
                <>
                  <button onClick={() => setEditing(true)} data-testid="edit-event-btn"
                          className="flex items-center gap-1.5 px-4 py-2 text-[13px] font-semibold rounded-lg border border-slate-200 text-slate-600 hover:border-slate-300">
                    <Pencil className="w-3.5 h-3.5" /> Edit
                  </button>
                  <button onClick={cancel} data-testid="cancel-event-btn"
                          className="flex items-center gap-1.5 px-4 py-2 text-[13px] font-semibold rounded-lg border border-red-200 text-red-600 hover:bg-red-50">
                    <Ban className="w-3.5 h-3.5" /> Cancel
                  </button>
                </>
              )}
            </div>
          </div>
        </div>

        <div className="px-6 py-5 grid grid-cols-2 gap-x-8 gap-y-3 text-[13px]">
          {ev.webcast_url && (
            <Row label="Webcast">
              <a href={ev.webcast_url} target="_blank" rel="noreferrer"
                 className="text-brand hover:underline inline-flex items-center gap-1 break-all">
                {ev.webcast_url} <ExternalLink className="w-3 h-3 shrink-0" />
              </a>
            </Row>
          )}
          {ev.notes && <Row label="Notes"><span className="text-slate-600">{ev.notes}</span></Row>}
          {ev.config.vocabulary && (
            <Row label="Terms to watch for">
              <span className="text-slate-600 whitespace-pre-wrap text-[12px]">{String(ev.config.vocabulary)}</span>
            </Row>
          )}
          <Row label="Slide capture"><span className="text-slate-600">{ev.config.slide_capture !== false ? 'On' : 'Off'}</span></Row>
          <Row label="Keep video"><span className="text-slate-600">{ev.config.keep_video ? 'Yes' : 'No'}</span></Row>
          <Row label="On the calendar"><span className="text-slate-600">{ev.catalyst_id ? 'Synced ✓' : '—'}</span></Row>
          {detail.latest_artifact && (
            <Row label="Artifact">
              <span className="text-slate-600">v{detail.latest_artifact.version} ({detail.latest_artifact.status}) · {detail.latest_artifact.qa_count} Q&amp;A</span>
            </Row>
          )}
          {ev.article_id && <Row label="Shipped article"><span className="font-mono text-[11px] text-slate-500">{ev.article_id}</span></Row>}
        </div>
      </div>

      {editing && (
        <EventFormModal config={config} existing={ev}
                        onClose={() => setEditing(false)}
                        onSaved={() => { setEditing(false); load(); onChanged(); }} />
      )}
    </Shell>
  );
}

function Shell({ onBack, children }: { onBack: () => void; children: React.ReactNode }) {
  return (
    <div className="flex-1 min-h-0 overflow-y-auto bg-slate-50">
      <div className="max-w-4xl mx-auto w-full p-6 md:p-8">
        <button onClick={onBack} data-testid="back-to-calendar"
                className="flex items-center gap-1.5 text-[13px] font-semibold text-slate-500 hover:text-slate-700 mb-4">
          <ArrowLeft className="w-4 h-4" /> Back to calendar
        </button>
        {children}
      </div>
    </div>
  );
}

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div>
      <div className="text-[11px] font-semibold text-slate-400 uppercase tracking-wide">{label}</div>
      <div className="mt-0.5">{children}</div>
    </div>
  );
}
