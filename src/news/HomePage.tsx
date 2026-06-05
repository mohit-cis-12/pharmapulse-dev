// Home — a card per indication feed with a few preview items.
import { useEffect, useState } from 'react';
import { ChevronRight } from 'lucide-react';
import { newsApi, type FeedHome, type FeedSummary, type FeedNewsItem } from './api';
import {
  Loading, ErrorState, EmptyState, PriorityPill, CategoryTag,
  prettyEvent, fmtDate,
} from './components';

export function HomePage({
  onOpenFeed, onOpenArticle,
}: {
  onOpenFeed: (indication: string) => void;
  onOpenArticle: (indication: string, articleId: string) => void;
}) {
  const [data, setData] = useState<FeedHome | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    newsApi.feedHome()
      .then((d) => active && setData(d))
      .catch((e) => active && setError(e.message))
      .finally(() => active && setLoading(false));
    return () => { active = false; };
  }, []);

  return (
    <div className="flex-1 min-h-0 overflow-y-auto">
      <div className="max-w-7xl mx-auto px-8 py-10">
        <h1 className="text-[28px] leading-tight font-extrabold text-brand-dark tracking-tight">
          Welcome, Dikshant
        </h1>
        <p className="text-slate-400 mt-1 mb-8">Select a news feed to explore</p>

        {loading && <Loading label="Loading your feeds…" />}
        {error && <ErrorState message={error} />}

        {data && (
          <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-6">
            {data.feeds.map((f) => (
              <FeedCard
                key={f.indication}
                feed={f}
                onOpenFeed={onOpenFeed}
                onOpenArticle={onOpenArticle}
              />
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

function FeedCard({
  feed, onOpenFeed, onOpenArticle,
}: {
  feed: FeedSummary;
  onOpenFeed: (indication: string) => void;
  onOpenArticle: (indication: string, articleId: string) => void;
}) {
  return (
    <div className="bg-white rounded-xl border border-slate-200 hover:border-brand-200 hover:shadow-md transition-all flex flex-col">
      {/* Header */}
      <button
        onClick={() => onOpenFeed(feed.indication)}
        className="flex items-center justify-between gap-3 px-5 pt-5 pb-4 text-left group"
      >
        <div className="min-w-0">
          <p className="text-[11px] uppercase tracking-wider text-brand font-semibold">
            Intelligence Feed
          </p>
          <h3 className="text-[15px] font-bold text-slate-800 truncate">
            {feed.label}
          </h3>
        </div>
        <span className="shrink-0 w-7 h-7 rounded-full bg-brand-50 group-hover:bg-brand group-hover:text-white text-brand flex items-center justify-center transition-colors">
          <ChevronRight className="w-4 h-4" />
        </span>
      </button>

      <div className="h-px bg-slate-100" />

      {/* Preview items */}
      <div className="flex-1 px-5 py-2">
        {feed.items.length === 0 ? (
          <EmptyState
            title="No news yet"
            hint="Items appear here as the pipeline enriches articles for this indication."
          />
        ) : (
          feed.items.slice(0, 3).map((item, i) => (
            <div key={item.article_id}>
              {i > 0 && <div className="h-px bg-slate-100" />}
              <PreviewRow
                item={item}
                onClick={() => onOpenArticle(feed.indication, item.article_id)}
              />
            </div>
          ))
        )}
      </div>

      {feed.total > 3 && (
        <button
          onClick={() => onOpenFeed(feed.indication)}
          className="px-5 py-3 text-xs font-semibold text-brand hover:bg-brand-50 rounded-b-xl border-t border-slate-100 transition-colors text-left"
        >
          View all {feed.total} items →
        </button>
      )}
    </div>
  );
}

function PreviewRow({ item, onClick }: { item: FeedNewsItem; onClick: () => void }) {
  return (
    <button onClick={onClick} className="w-full text-left py-3 group">
      <p className="text-[13px] font-semibold text-slate-800 leading-snug line-clamp-2 group-hover:text-brand transition-colors">
        {item.headline || item.title}
      </p>
      <div className="flex items-center gap-2 mt-1.5 flex-wrap">
        <span className="text-[11px] text-slate-400">{fmtDate(item.scraped_at)}</span>
        <span className="text-slate-300">•</span>
        <CategoryTag>{prettyEvent(item.event_type)}</CategoryTag>
        <PriorityPill priority={item.priority} isAlert={item.is_alert} />
      </div>
      {item.source_name && (
        <p className="text-[11px] text-brand/70 mt-1 truncate">{item.source_name}</p>
      )}
    </button>
  );
}
