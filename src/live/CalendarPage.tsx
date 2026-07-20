// CI Scientists Live — calendar / list of scheduled captures (DOCS 10 §4).
// Upcoming list + indication/status filters + New Event. A month grid lands with
// the full Studio in Phase 1; the list is the primary Phase-0 surface.
import { useEffect, useMemo, useState } from 'react';
import { CalendarClock, Plus, RefreshCw, Radio, Video } from 'lucide-react';
import { useAuth } from '../auth/AuthContext';
import {
  liveApi, EVENT_TYPE_LABEL, STATUS_STYLE,
  type LiveConfig, type LiveEvent,
} from './api';
import { EventFormModal } from './EventFormModal';

export function CalendarPage({
  config, onOpenEvent,
}: {
  config: LiveConfig;
  onOpenEvent: (id: string) => void;
}) {
  const { can } = useAuth();
  const canManage = can('live.manage');
  const [events, setEvents] = useState<LiveEvent[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [feedFilter, setFeedFilter] = useState<string | null>(null);
  const [statusFilter, setStatusFilter] = useState<string>('');
  const [showForm, setShowForm] = useState(false);

  const load = () => {
    setLoading(true); setError(null);
    liveApi.listEvents({ feed_key: feedFilter ?? undefined, status: statusFilter || undefined })
      .then((r) => setEvents(r.items))
      .catch((e) => setError(e instanceof Error ? e.message : 'Failed to load events'))
      .finally(() => setLoading(false));
  };
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(load, [feedFilter, statusFilter]);

  const sorted = useMemo(
    () => [...events].sort((a, b) => a.starts_at.localeCompare(b.starts_at)),
    [events],
  );

  return (
    <div className="flex-1 min-h-0 overflow-y-auto bg-surface-raised">
      <div className="max-w-5xl mx-auto w-full p-6 md:p-8">
        {/* Header */}
        <div className="flex items-center justify-between mb-6">
          <div>
            <h1 className="text-xl font-bold text-text-primary flex items-center gap-2">
              <Radio className="w-5 h-5 text-brand" /> CI Scientists Live
            </h1>
            <p className="text-body text-text-secondary mt-0.5">
              Schedule and capture earnings calls, conferences and congress sessions — then ship them into the feed.
            </p>
          </div>
          <div className="flex items-center gap-2">
            <button onClick={load} title="Refresh"
                    className="p-2 rounded-lg border border-border-subtle text-text-secondary hover:text-text-primary hover:border-border-subtle">
              <RefreshCw className={`w-4 h-4 ${loading ? 'animate-spin' : ''}`} />
            </button>
            {canManage && (
              <button onClick={() => setShowForm(true)} data-testid="new-event-btn"
                      className="flex items-center gap-1.5 px-4 py-2 text-body font-bold rounded-lg bg-brand text-white hover:bg-brand-hover">
                <Plus className="w-4 h-4" /> New event
              </button>
            )}
          </div>
        </div>

        {/* Filters */}
        <div className="flex flex-wrap items-center gap-2 mb-5">
          <FilterChip label="All indications" active={feedFilter === null} onClick={() => setFeedFilter(null)} />
          {config.feed_keys.map((f) => (
            <FilterChip key={f.key} label={f.key} active={feedFilter === f.key} onClick={() => setFeedFilter(f.key)} />
          ))}
          <span className="flex-1" />
          <select value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)}
                  className="text-meta border border-border-subtle rounded-md px-2 py-1.5 bg-surface text-text-secondary outline-none focus:border-brand">
            <option value="">Any status</option>
            {['scheduled', 'live', 'processing', 'ready', 'shipped', 'cancelled'].map((s) => (
              <option key={s} value={s}>{STATUS_STYLE[s as keyof typeof STATUS_STYLE]?.label ?? s}</option>
            ))}
          </select>
        </div>

        {error && (
          <div className="text-body text-red-600 bg-red-50 border border-red-100 rounded-lg px-4 py-3 mb-4">{error}</div>
        )}

        {/* List */}
        {loading ? (
          <div className="text-center py-16 text-text-muted text-sm">Loading events…</div>
        ) : sorted.length === 0 ? (
          <EmptyState canManage={canManage} onNew={() => setShowForm(true)} />
        ) : (
          <div className="space-y-2" data-testid="event-list">
            {sorted.map((ev) => (
              <EventRow key={ev.id} ev={ev} onClick={() => onOpenEvent(ev.id)} />
            ))}
          </div>
        )}
      </div>

      {showForm && (
        <EventFormModal
          config={config}
          onClose={() => setShowForm(false)}
          onSaved={(ev) => { setShowForm(false); setEvents((prev) => [ev, ...prev]); onOpenEvent(ev.id); }}
        />
      )}
    </div>
  );
}

function EventRow({ ev, onClick }: { ev: LiveEvent; onClick: () => void }) {
  const st = STATUS_STYLE[ev.status];
  const when = new Date(ev.starts_at);
  return (
    <button onClick={onClick} data-testid="event-row"
            className="w-full text-left bg-surface border border-border-subtle rounded-xl px-5 py-4 hover:border-brand/40 hover:shadow-sm transition-all flex items-center gap-4">
      <div className="w-12 shrink-0 text-center">
        <div className="text-meta font-bold text-brand uppercase">{when.toLocaleString(undefined, { month: 'short' })}</div>
        <div className="text-xl font-bold text-text-primary leading-none">{when.getDate()}</div>
      </div>
      <div className="min-w-0 flex-1">
        <div className="flex items-center gap-2">
          <span className="text-body font-bold text-text-primary truncate">{ev.title}</span>
          <span className={`shrink-0 text-micro font-bold px-2 py-0.5 rounded-full ${st.cls}`}>{st.label}</span>
        </div>
        <div className="text-meta text-text-secondary mt-0.5 flex items-center gap-2 flex-wrap">
          <span>{EVENT_TYPE_LABEL[ev.event_type] ?? ev.event_type}</span>
          <span>·</span>
          <span>{when.toLocaleString(undefined, { hour: '2-digit', minute: '2-digit' })} ({ev.timezone})</span>
          {ev.feed_keys.map((k) => (
            <span key={k} className="text-micro font-semibold bg-surface-raised text-text-secondary px-1.5 py-0.5 rounded">{k}</span>
          ))}
        </div>
      </div>
      {ev.status === 'scheduled' && <Video className="w-4 h-4 text-text-muted shrink-0" />}
    </button>
  );
}

function FilterChip({ label, active, onClick }: { label: string; active: boolean; onClick: () => void }) {
  return (
    <button onClick={onClick}
            className={`px-3 py-1.5 rounded-full text-meta font-semibold border transition-colors ${
              active ? 'bg-brand text-white border-brand' : 'bg-surface text-text-secondary border-border-subtle hover:border-border-subtle'}`}>
      {label}
    </button>
  );
}

function EmptyState({ canManage, onNew }: { canManage: boolean; onNew: () => void }) {
  return (
    <div className="text-center py-20">
      <div className="w-16 h-16 bg-surface border border-border-subtle rounded-full shadow-sm flex items-center justify-center mx-auto mb-5">
        <CalendarClock className="w-8 h-8 text-text-muted" />
      </div>
      <h3 className="text-lg font-bold text-text-primary mb-1">Schedule your first live capture</h3>
      <p className="text-body text-text-muted max-w-sm mx-auto mb-5">
        Add an earnings call or conference session to the calendar. At call time you'll share the
        webcast and CI Scientists Live captures the transcript, slides and Q&amp;A.
      </p>
      {canManage && (
        <button onClick={onNew} className="inline-flex items-center gap-1.5 px-4 py-2 text-body font-bold rounded-lg bg-brand text-white hover:bg-brand-hover">
          <Plus className="w-4 h-4" /> New event
        </button>
      )}
    </div>
  );
}
