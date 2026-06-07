// Muted shelf — the auditable list of what's currently suppressed on a feed.
// Non-destructive: un-mute restores the item. The "never blindsided" insurance.
import { useCallback, useEffect, useState } from 'react';
import { VolumeX, RotateCcw } from 'lucide-react';
import { newsApi, type FeedMute } from './api';
import { Loading, ErrorState, EmptyState } from './components';
import { Breadcrumb } from './RecipientsPage';

const KIND_LABEL: Record<string, string> = {
  article: 'Article', source: 'Source', event_type: 'Event type', entity: 'Entity',
};

export function MutedShelfPage({
  indication, onHome, onOpenFeed,
}: {
  indication: string;
  onHome: () => void;
  onOpenFeed: (indication: string) => void;
}) {
  const [mutes, setMutes] = useState<FeedMute[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    setLoading(true);
    setError(null);
    newsApi.feedMutes(indication)
      .then(setMutes)
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  }, [indication]);

  useEffect(() => { load(); }, [load]);

  const unmute = async (m: FeedMute) => {
    try {
      await newsApi.deleteFeedMute(indication, m.id);
      setMutes((prev) => prev.filter((x) => x.id !== m.id));
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not un-mute');
    }
  };

  return (
    <div className="flex-1 min-h-0 overflow-y-auto">
      <div className="max-w-3xl mx-auto px-8 py-8">
        <Breadcrumb indication={indication} onHome={onHome} onOpenFeed={onOpenFeed} crumb="Muted shelf" />
        <h1 className="text-2xl font-extrabold text-brand-dark tracking-tight mb-1 mt-1">Muted shelf — {indication}</h1>
        <p className="text-sm text-slate-500 mb-6 max-w-2xl">
          Everything currently suppressed from this feed. Muting is reversible and logged — nothing is ever
          deleted, so you can always prove what was hidden and why.
        </p>

        {loading && <Loading label="Loading muted items…" />}
        {error && <ErrorState message={error} />}
        {!loading && !error && mutes.length === 0 && (
          <EmptyState title="Nothing muted" hint="Mute items from the feed's ⋯ menu — they'll appear here." />
        )}
        {!loading && mutes.length > 0 && (
          <div className="bg-white border border-slate-200 rounded-xl divide-y divide-slate-50">
            {mutes.map((m) => (
              <div key={m.id} className="flex items-start gap-3 px-4 py-3">
                <VolumeX className="w-4 h-4 text-slate-400 mt-0.5 shrink-0" />
                <div className="flex-1 min-w-0">
                  <div className="flex items-center gap-2">
                    <span className="text-[10px] uppercase tracking-wider font-bold text-slate-400 bg-slate-100 px-1.5 py-0.5 rounded">
                      {KIND_LABEL[m.target_kind] ?? m.target_kind}
                    </span>
                    <span className="text-[13px] font-semibold text-slate-700 truncate">{m.target_value}</span>
                  </div>
                  {m.reason && <p className="text-[12px] text-slate-500 mt-0.5">{m.reason}</p>}
                  {m.created_by && <p className="text-[11px] text-slate-400 mt-0.5">muted by {m.created_by}</p>}
                </div>
                <button
                  onClick={() => unmute(m)}
                  className="flex items-center gap-1 text-[12px] font-semibold text-brand hover:text-brand-dark shrink-0"
                >
                  <RotateCcw className="w-3.5 h-3.5" /> Un-mute
                </button>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
