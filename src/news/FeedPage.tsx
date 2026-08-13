// Feed detail — the full news list for one indication feed.
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Search, SlidersHorizontal, Settings, ChevronDown, ArrowLeft,
  KeyRound, Bell, Users, RefreshCw, Trash2, Funnel, ShieldCheck, Database,
  VolumeX, Activity, CalendarDays, Tags, X,
} from 'lucide-react';
import { newsApi, type FeedNewsList, type FeedNewsItem, type FeedView, type Priority } from './api';
import { listCatalysts, type Catalyst } from '../intelligence/api';
import {
  Loading, ErrorState, EmptyState, PriorityPill, CategoryTag,
  prettyEvent, fmtDate, toStringList,
} from './components';
import { useScrollToTop, ScrollToTopButton } from './ScrollToTop';
import { useAuth } from '../auth/AuthContext';
import { SETTINGS_PERMISSION, type SettingsScreen } from './NewsApp';
import { TrialChangeFieldRow, ChangeProvenance } from './TrialChangeDiff';
import { CategoryFilter } from './CategoryFilter';
import { categoriesParam, summarizeCategories } from './categories';

// "1 Jan – 3 Feb" / "From 1 Jan" / "Until 3 Feb" — the active date-range chip's
// label. Dates are 'YYYY-MM-DD'; parse as local midnight so the day never shifts.
function fmtRangeLabel(from: string, to: string): string {
  const f = from ? fmtDate(`${from}T00:00:00`) : '';
  const t = to ? fmtDate(`${to}T00:00:00`) : '';
  if (f && t) return `${f} – ${t}`;
  if (f) return `From ${f}`;
  return `Until ${t}`;
}

//: Rows per request. The API caps at 200; 100 keeps the first paint fast and the rest is
//: one click away.
const PAGE_SIZE = 100;

export function FeedPage({
  indication, onOpenArticle, onHome, onSettings,
}: {
  indication: string;
  onOpenArticle: (indication: string, articleId: string) => void;
  onHome: () => void;
  onSettings: (screen: 'keywords' | 'criteria' | 'recipients' | 'filter' | 'allowlist' | 'sources' | 'coverage' | 'muted' | 'trialchanges') => void;
}) {
  // `data.items` ACCUMULATES across pages; `data.total` is the true match count.
  const [data, setData] = useState<FeedNewsList | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [search, setSearch] = useState('');
  const [priority, setPriority] = useState<Priority | ''>('');
  // Absolute date-range filter (inclusive). 'YYYY-MM-DD' from the native pickers,
  // '' when unset. Filters on the same event date the feed sorts and shows.
  const [dateFrom, setDateFrom] = useState('');
  const [dateTo, setDateTo] = useState('');
  // Content-category buckets to include. Empty = all (feed identical to today);
  // a non-empty set narrows to those buckets (see ./categories + CategoryFilter).
  const [categories, setCategories] = useState<Set<string>>(new Set());
  const [showFilters, setShowFilters] = useState(false);
  // Saved-view lenses (Deep monitoring / Leadership brief / custom).
  const [views, setViews] = useState<FeedView[]>([]);
  const [viewId, setViewId] = useState<string>('');
  // Transient "Fetching…" / "Queued" toast banner shown beneath the header.
  const [fetchNotice, setFetchNotice] = useState<string | null>(null);
  // Back-to-top FAB — tracks the feed scroll container (the page scrolls inside
  // this div, not the window).
  const { ref: scrollRef, visible: showTop, scrollToTop } = useScrollToTop();

  // Load the feed's views once per indication; default-select the default view.
  useEffect(() => {
    let alive = true;
    newsApi.feedViews(indication)
      .then((vs) => {
        if (!alive) return;
        setViews(vs);
        const def = vs.find((v) => v.is_default) ?? vs[0];
        setViewId(def ? def.id : '');
      })
      .catch(() => { if (alive) setViews([]); });
    return () => { alive = false; };
  }, [indication]);

  // One page. The API pages on a deterministic total order (event date + a unique id
  // tiebreaker), so every row is reachable at exactly one offset.
  const params = useMemo(() => ({
    search: search || undefined,
    priority: priority || undefined,
    view: viewId || undefined,
    categories: categoriesParam(categories),
    date_from: dateFrom || undefined,
    date_to: dateTo || undefined,
  }), [search, priority, viewId, categories, dateFrom, dateTo]);

  const load = useCallback(() => {
    setLoading(true);
    setError(null);
    newsApi.feed(indication, { ...params, limit: PAGE_SIZE, offset: 0 })
      .then(setData)
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  }, [indication, params]);

  // Append the next page. Until this existed the feed sent no offset at all, so a feed
  // truthfully reporting "800 items" could only ever display the newest 100 and the other
  // 700 were unreachable from the UI — captured, banded, and invisible.
  const loadMore = useCallback(() => {
    setData((cur) => {
      if (!cur || loadingMore || cur.items.length >= cur.total) return cur;
      setLoadingMore(true);
      newsApi.feed(indication, { ...params, limit: PAGE_SIZE, offset: cur.items.length })
        .then((next) => setData((prev) => {
          if (!prev) return next;
          // De-dupe on append: a new article arriving between two page fetches shifts the
          // window by one, which would otherwise repeat a row and collide on the React key.
          const seen = new Set(prev.items.map((i) => i.article_id));
          return { ...next, items: [...prev.items, ...next.items.filter((i) => !seen.has(i.article_id))] };
        }))
        .catch((e) => setError(e.message))
        .finally(() => setLoadingMore(false));
      return cur;
    });
  }, [indication, params, loadingMore]);

  // Debounce search; react immediately to indication / priority changes.
  const first = useRef(true);
  useEffect(() => {
    if (first.current) { first.current = false; load(); return; }
    const t = setTimeout(load, 350);
    return () => clearTimeout(t);
  }, [load]);

  // Mute an article / source / event-type to the muted shelf, then refresh.
  const muteAndReload = async (kind: string, value: string, label: string) => {
    const reason = window.prompt(`Mute ${label}? Add an optional reason for the audit trail:`, '');
    if (reason === null) return; // cancelled
    try {
      await newsApi.createFeedMute(indication, { target_kind: kind, target_value: value, reason: reason || undefined });
      load();
    } catch (e) {
      setFetchNotice(`Could not mute: ${(e as Error).message}`);
      setTimeout(() => setFetchNotice(null), 4000);
    }
  };

  return (
    <div ref={scrollRef} className="flex-1 min-h-0 overflow-y-auto">
      <div className="max-w-5xl mx-auto px-8 py-8">
      {/* Breadcrumb — sticky so "News" (home) stays reachable while reading a
          long feed. Bleeds to the content width with a translucent backdrop so
          rows scroll cleanly underneath. */}
      <div className="sticky top-0 z-20 -mx-8 px-8 py-3 mb-3 bg-pharma-bg/90 backdrop-blur-sm border-b border-slate-100 flex items-center gap-1.5 text-[13px]">
        <button
          onClick={onHome}
          title="Back to all feeds"
          className="flex items-center gap-1 text-slate-500 font-medium hover:text-brand transition-colors"
        >
          <ArrowLeft className="w-3.5 h-3.5" />
          Back
        </button>
        <span className="w-px h-3.5 bg-slate-200" />
        <button onClick={onHome} className="text-brand font-medium hover:underline">
          News
        </button>
        <span className="text-slate-300">›</span>
        <span className="text-slate-500 truncate">{data?.label ?? indication}</span>
      </div>

      {/* Header */}
      <div className="flex items-start justify-between gap-4">
        <h1 className="text-2xl font-extrabold text-brand-dark tracking-tight">
          News on {data?.label ?? indication}
        </h1>
        <FeedSettingsMenu
          onSettings={onSettings}
          onUpdateFeed={async () => {
            setFetchNotice('Queueing fetch…');
            try {
              await newsApi.fetchFeed(indication);
              setFetchNotice('Fetch queued — new articles will appear shortly.');
            } catch (e) {
              setFetchNotice(`Fetch failed: ${(e as Error).message}`);
            }
            setTimeout(() => setFetchNotice(null), 4000);
          }}
        />
      </div>
      {data?.description && (
        <p className="text-sm text-slate-500 mt-2 leading-relaxed max-w-3xl">
          {data.description}
        </p>
      )}
      {fetchNotice && (
        <div className="mt-3 px-3 py-2 text-[13px] bg-brand-50 border border-brand-100 text-brand-dark rounded-lg">
          {fetchNotice}
        </div>
      )}

      {/* Lens selector — the active saved view that filters & grades the feed */}
      {views.length > 0 && (
        <div className="mt-4 flex items-center gap-2 flex-wrap">
          <span className="text-[12px] font-semibold text-slate-500 uppercase tracking-wider">Lens</span>
          {views.map((v) => (
            <button
              key={v.id}
              onClick={() => setViewId(v.id)}
              title={v.name === 'Leadership brief'
                ? 'Only material, dated, on-topic developments'
                : v.name === 'Deep monitoring'
                  ? 'Everything about our universe (off-topic mentions hidden)'
                  : 'Custom view'}
              className={`px-3 py-1.5 text-[13px] font-semibold rounded-full border transition-colors ${
                viewId === v.id
                  ? 'bg-brand text-white border-brand'
                  : 'bg-white text-slate-600 border-slate-200 hover:border-brand'
              }`}
            >
              {v.name}
            </button>
          ))}
        </div>
      )}

      {/* Filters + search */}
      <div className="mt-5 mb-2">
        <div className="flex items-center gap-3 flex-wrap">
          <button
            onClick={() => setShowFilters((v) => !v)}
            className="flex items-center gap-1.5 px-3 py-2 text-[13px] font-semibold rounded-lg border border-slate-200 text-slate-600 hover:bg-white"
          >
            <SlidersHorizontal className="w-3.5 h-3.5" />
            Filters
            {(priority ? 1 : 0) + (dateFrom || dateTo ? 1 : 0) + (categories.size ? 1 : 0) > 0 && (
              <span className="ml-0.5 min-w-[18px] h-[18px] px-1 inline-flex items-center justify-center rounded-full bg-brand text-white text-[11px] font-bold leading-none">
                {(priority ? 1 : 0) + (dateFrom || dateTo ? 1 : 0) + (categories.size ? 1 : 0)}
              </span>
            )}
            <ChevronDown className={`w-3.5 h-3.5 transition-transform ${showFilters ? 'rotate-180' : ''}`} />
          </button>
          {/* Show "N of M" once the list is paged, so the count on screen and the count in the
              header can never disagree — the old label showed the true total beside a list that
              silently stopped at 100. */}
          <span className="text-[13px] text-slate-400">
            {data
              ? data.items.length < data.total
                ? `Showing ${data.items.length} of ${data.total}`
                : `${data.total} item${data.total === 1 ? '' : 's'}`
              : ''}
          </span>
          {/* Active date-range pill — keeps an applied range visible (and clearable)
              even when the Filters panel is collapsed, so a narrowed feed is never
              mistaken for missing news. */}
          {(dateFrom || dateTo) && (
            <span className="inline-flex items-center gap-1 pl-2.5 pr-1 py-1 text-[12px] font-medium bg-brand-50 border border-brand-100 text-brand-dark rounded-full">
              <CalendarDays className="w-3 h-3 shrink-0" />
              {fmtRangeLabel(dateFrom, dateTo)}
              <button
                onClick={() => { setDateFrom(''); setDateTo(''); }}
                title="Clear date range"
                aria-label="Clear date range"
                className="ml-0.5 p-0.5 rounded-full hover:bg-brand-100 hover:text-brand"
              >
                <X className="w-3 h-3" />
              </button>
            </span>
          )}
          {/* Active-categories pill — keeps a narrowed selection visible (and
              clearable) even when the Filters panel is collapsed, so a narrowed
              feed is never mistaken for missing news. */}
          {categories.size > 0 && (
            <span className="inline-flex items-center gap-1 pl-2.5 pr-1 py-1 text-[12px] font-medium bg-brand-50 border border-brand-100 text-brand-dark rounded-full">
              <Tags className="w-3 h-3 shrink-0" />
              {summarizeCategories(categories)}
              <button
                onClick={() => setCategories(new Set())}
                title="Clear category filter"
                aria-label="Clear category filter"
                className="ml-0.5 p-0.5 rounded-full hover:bg-brand-100 hover:text-brand"
              >
                <X className="w-3 h-3" />
              </button>
            </span>
          )}
        </div>
        {showFilters && (
          <div className="mt-2 flex items-center gap-x-4 gap-y-2 flex-wrap p-3 bg-white border border-slate-200 rounded-lg">
            <div className="flex items-center gap-2">
              <label className="text-[12px] font-semibold text-slate-500">Priority</label>
              <select
                value={priority}
                onChange={(e) => setPriority(e.target.value as Priority | '')}
                className="text-[13px] border border-slate-200 rounded-md px-2 py-1.5 outline-none focus:border-brand"
              >
                <option value="">All</option>
                <option value="high">High</option>
                <option value="medium">Medium</option>
                <option value="low">Low</option>
              </select>
            </div>
            <span className="w-px h-6 bg-slate-200" />
            {/* Date range — inclusive of both endpoints. min/max keep 'to' ≥ 'from'. */}
            <div className="flex items-center gap-2">
              <label className="text-[12px] font-semibold text-slate-500">Date</label>
              <input
                type="date"
                value={dateFrom}
                max={dateTo || undefined}
                onChange={(e) => setDateFrom(e.target.value)}
                aria-label="From date"
                className="text-[13px] border border-slate-200 rounded-md px-2 py-1.5 outline-none focus:border-brand"
              />
              <span className="text-[12px] text-slate-400">to</span>
              <input
                type="date"
                value={dateTo}
                min={dateFrom || undefined}
                onChange={(e) => setDateTo(e.target.value)}
                aria-label="To date"
                className="text-[13px] border border-slate-200 rounded-md px-2 py-1.5 outline-none focus:border-brand"
              />
              {(dateFrom || dateTo) && (
                <button
                  onClick={() => { setDateFrom(''); setDateTo(''); }}
                  className="text-[12px] font-medium text-slate-400 hover:text-brand"
                >
                  Clear
                </button>
              )}
            </div>
            {/* Full-width break + divider so categories get their own row. */}
            <div className="basis-full h-px bg-slate-100 my-0.5" />
            <CategoryFilter selected={categories} onChange={setCategories} />
          </div>
        )}
      </div>

      {/* Search */}
      <div className="relative mb-4">
        <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-slate-400" />
        <input
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder="Search on news"
          className="w-full pl-9 pr-3 py-2.5 text-sm bg-white border border-slate-200 rounded-lg outline-none focus:border-brand"
        />
      </div>

      {/* Upcoming catalysts — competitor earnings / investor days / regulatory dates for this
          indication, surfaced inline (distinct from news). Corporate-PR earnings that the news
          gate drops are captured here (see app.catalyst_extract.capture_corporate_catalyst). */}
      <UpcomingCatalysts indication={indication} />

      {/* List */}
      <div className="bg-white rounded-xl border border-slate-200">
        {loading && <Loading label="Loading news…" />}
        {error && <ErrorState message={error} />}
        {data && !loading && data.items.length === 0 && (
          <EmptyState
            title="No news matches this lens"
            hint={views.find((v) => v.id === viewId)?.name === 'Leadership brief'
              ? 'Nothing clears the leadership bar right now — switch to “On-topic monitoring” to see the full picture.'
              : 'Try a broader lens or clear filters, or wait for the pipeline’s next crawl.'}
          />
        )}
        {data && !loading && data.items.map((item, i) => (
          <div key={item.article_id}>
            {i > 0 && <div className="h-px bg-slate-100" />}
            <NewsRow
              item={item}
              onClick={() => onOpenArticle(indication, item.article_id)}
              onMute={muteAndReload}
            />
          </div>
        ))}
        {/* Load more — the remaining count is stated explicitly so the reader can see there IS
            more rather than assuming the feed ends here. */}
        {data && !loading && data.items.length < data.total && (
          <>
            <div className="h-px bg-slate-100" />
            <button
              onClick={loadMore}
              disabled={loadingMore}
              className="w-full py-3 text-[13px] font-semibold text-brand hover:bg-brand-50 disabled:text-slate-400 disabled:hover:bg-transparent"
            >
              {loadingMore
                ? 'Loading…'
                : `Load ${Math.min(PAGE_SIZE, data.total - data.items.length)} more (${data.total - data.items.length} remaining)`}
            </button>
          </>
        )}
      </div>
      </div>
      <ScrollToTopButton visible={showTop} onClick={scrollToTop} />
    </div>
  );
}

// Catalyst-type → badge colour (self-contained so the feed card stays independent of the
// intelligence view's styling). Falls back to slate for unknown types.
const CAT_TONE: Record<string, string> = {
  earnings: 'bg-amber-100 text-amber-700',
  pdufa: 'bg-rose-100 text-rose-700',
  approval_decision: 'bg-rose-100 text-rose-700',
  adcomm: 'bg-violet-100 text-violet-700',
  conference: 'bg-sky-100 text-sky-700',
  data_presentation: 'bg-sky-100 text-sky-700',
  trial_readout: 'bg-emerald-100 text-emerald-700',
};

// Inline "Upcoming catalysts" strip for a feed — the next dated competitive events (earnings,
// investor/R&D days, PDUFA, readouts) for this indication, rendered as distinct cards above the
// news list. Renders nothing when there are no upcoming catalysts. Collapsible.
function UpcomingCatalysts({ indication }: { indication: string }) {
  const [cats, setCats] = useState<Catalyst[]>([]);
  const [open, setOpen] = useState(true);
  useEffect(() => {
    let alive = true;
    listCatalysts(indication, 'all', 120, 8, true)
      .then((cs) => { if (alive) setCats(cs); })
      .catch(() => { if (alive) setCats([]); });
    return () => { alive = false; };
  }, [indication]);
  if (!cats.length) return null;
  return (
    <div className="mb-4 rounded-xl border border-violet-200 bg-violet-50/50 overflow-hidden">
      <button
        onClick={() => setOpen((o) => !o)}
        className="w-full flex items-center justify-between px-4 py-2.5 text-left hover:bg-violet-50"
      >
        <span className="flex items-center gap-2 text-sm font-bold text-violet-800">
          <CalendarDays className="w-4 h-4" /> Upcoming catalysts
          <span className="text-violet-500 font-semibold">({cats.length})</span>
        </span>
        <ChevronDown className={`w-4 h-4 text-violet-500 transition-transform ${open ? '' : '-rotate-90'}`} />
      </button>
      {open && (
        <div className="divide-y divide-violet-100">
          {cats.map((c) => (
            <a
              key={c.id}
              href={c.url || undefined}
              target="_blank"
              rel="noreferrer"
              className="flex items-center gap-3 px-4 py-2 hover:bg-violet-100/40"
            >
              <span className="text-xs font-bold text-violet-700 w-24 shrink-0">
                {fmtDate(`${c.event_date}T00:00:00`)}
              </span>
              <span className={`text-[10px] font-bold uppercase rounded px-1.5 py-0.5 shrink-0 ${CAT_TONE[c.catalyst_type] || 'bg-slate-100 text-slate-600'}`}>
                {c.catalyst_type.replace(/_/g, ' ')}
              </span>
              <span className="text-sm text-slate-700 truncate flex-1">{c.title}</span>
              {c.company && <span className="text-xs text-slate-400 shrink-0 hidden sm:inline">{c.company}</span>}
            </a>
          ))}
        </div>
      )}
    </div>
  );
}

export function NewsRow({
  item, onClick, onMute,
}: {
  item: FeedNewsItem;
  onClick: () => void;
  onMute?: (kind: string, value: string, label: string) => void;
}) {
  const facts = toStringList(item.key_facts);
  const [expanded, setExpanded] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);
  const dups = item.duplicates ?? [];
  return (
    <div className="px-6 py-5 hover:bg-brand-50/40 transition-colors group relative">
      {onMute && (
        <div className="absolute top-4 right-4">
          <button
            onClick={(e) => { e.stopPropagation(); setMenuOpen((v) => !v); }}
            title="Mute / hide"
            aria-label="Mute or hide this item"
            className="p-1 text-slate-300 hover:text-slate-700 transition-colors"
          >
            <VolumeX className="w-4 h-4" />
          </button>
          {menuOpen && (
            <>
              <div className="fixed inset-0 z-10" onClick={(e) => { e.stopPropagation(); setMenuOpen(false); }} />
              <div className="absolute right-0 mt-1 w-56 bg-white border border-slate-200 rounded-lg shadow-lg z-20 py-1 text-left">
                <MuteItem label="Mute this article"
                  onClick={(e) => { e.stopPropagation(); setMenuOpen(false); onMute('article', item.article_id, 'this article'); }} />
                {item.source_name && (
                  <MuteItem label={`Mute source: ${item.source_name}`}
                    onClick={(e) => { e.stopPropagation(); setMenuOpen(false); onMute('source', item.source_name!, `source “${item.source_name}”`); }} />
                )}
                {item.event_type && (
                  <MuteItem label={`Mute event: ${prettyEvent(item.event_type)}`}
                    onClick={(e) => { e.stopPropagation(); setMenuOpen(false); onMute('event_type', item.event_type!, `event “${prettyEvent(item.event_type)}”`); }} />
                )}
              </div>
            </>
          )}
        </div>
      )}
      <button onClick={onClick} className="w-full text-left block pr-6">
        <div className="flex items-start gap-2">
          <p className="text-title font-bold text-slate-800 leading-snug group-hover:text-brand transition-colors line-clamp-2">
            {item.headline || item.title}
          </p>
        </div>
        {item.so_what && (
          <p className="mt-1.5 text-meta text-brand-dark/80 italic leading-snug">
            <span className="font-semibold not-italic">So what:</span> {item.so_what}
          </p>
        )}
        {item.event_capture ? (
          // CI Scientists Live — inline hero + Q&A/slide counts from the captured call.
          <div className="mt-2.5 rounded-lg border border-indigo-100 bg-indigo-50/40 px-3 py-2.5" data-testid="event-capture-inline">
            <div className="flex items-center gap-1.5 text-[11px] font-bold text-indigo-700 mb-1.5">
              🎥 Event capture · {item.event_capture.slide_count} slides · {item.event_capture.qa_count} Q&amp;A
            </div>
            {item.event_capture.top_qa.slice(0, 1).map((q, i) => (
              <p key={i} className="text-body text-slate-600 leading-relaxed line-clamp-2">
                <span className="font-semibold">Q{q.asker ? ` — ${q.asker}` : ''}:</span> {q.question}
              </p>
            ))}
          </div>
        ) : item.trial_change && item.trial_change.changes.length > 0 ? (
          // CT.gov version-to-version diff — the EXACT field-level change(s).
          <div className="mt-2.5 rounded-lg border border-indigo-100 bg-indigo-50/40 px-3 py-2.5 space-y-2">
            {item.trial_change.changes.map((c, i) => (
              <TrialChangeFieldRow key={i} c={c} showSoWhat={false} />
            ))}
            <ChangeProvenance
              versionFrom={item.trial_change.version_from}
              versionTo={item.trial_change.version_to}
              versionFromDate={item.trial_change.version_from_date}
              versionToDate={item.trial_change.version_to_date}
              className="text-[11px] text-slate-400 pt-0.5"
            />
          </div>
        ) : facts.length > 0 ? (
          <ul className="mt-2 space-y-1">
            {facts.slice(0, 3).map((f, i) => (
              <li key={i} className="text-body text-slate-600 leading-relaxed pl-4 relative">
                <span className="absolute left-0 text-brand">•</span>
                {f}
              </li>
            ))}
          </ul>
        ) : item.summary ? (
          <p className="mt-2 text-body text-slate-600 leading-relaxed line-clamp-2">
            {item.summary}
          </p>
        ) : null}
        <div className="flex items-center gap-2 mt-3 flex-wrap text-meta text-slate-400">
          <span>{fmtDate(item.event_date ?? item.published_at ?? item.scraped_at)}</span>
          <span className="text-slate-300">•</span>
          {item.content_type && item.content_type !== 'news' && (
            <ContentTypeChip kind={item.content_type} />
          )}
          <CategoryTag>{prettyEvent(item.event_type)}</CategoryTag>
          <PriorityPill priority={item.priority} isAlert={item.is_alert} />
          {item.source_name && (
            <span>Posted on <span className="text-brand font-medium">{item.source_name}</span></span>
          )}
        </div>
      </button>

      {/* Clustered duplicates — the same story from other outlets. */}
      {dups.length > 0 && (
        <div className="mt-2.5">
          <button
            onClick={(e) => { e.stopPropagation(); setExpanded((v) => !v); }}
            className="flex items-center gap-1 text-[12px] font-semibold text-brand hover:underline"
          >
            <ChevronDown
              className={`w-3.5 h-3.5 transition-transform ${expanded ? 'rotate-180' : ''}`}
            />
            Also reported by {dups.length} other source{dups.length === 1 ? '' : 's'}
          </button>
          {expanded && (
            <div className="mt-2 pl-3 border-l-2 border-brand-100 space-y-2.5">
              {dups.map((d) => (
                <div key={d.article_id}>
                  <a
                    href={d.url}
                    target="_blank"
                    rel="noreferrer"
                    onClick={(e) => e.stopPropagation()}
                    className="text-[13px] font-medium text-slate-700 hover:text-brand hover:underline"
                  >
                    {d.title}
                  </a>
                  <div className="text-[11px] text-slate-400 mt-0.5">
                    {d.source_name ? `${d.source_name} • ` : ''}
                    {fmtDate(d.published_at)}
                    {d.similarity_score != null && (
                      <span> • {Math.round(d.similarity_score * 100)}% match</span>
                    )}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

// One row in the row-level mute menu.
function MuteItem({ label, onClick }: { label: string; onClick: (e: React.MouseEvent) => void }) {
  return (
    <button
      onClick={onClick}
      className="w-full text-left px-3 py-2 text-[12.5px] text-slate-600 hover:bg-brand-50 hover:text-brand truncate"
    >
      {label}
    </button>
  );
}

// Content-type chip — distinguishes trial updates / filings from press.
function ContentTypeChip({ kind }: { kind: string }) {
  const label = kind === 'trial_update' ? 'Trial update'
    : kind === 'filing' ? 'Filing'
    : kind === 'conference' ? 'Conference' : kind;
  return (
    <span className="px-1.5 py-0.5 rounded text-[11px] font-semibold bg-indigo-50 text-indigo-600 border border-indigo-100">
      {label}
    </span>
  );
}

// Feed settings — routes to the keyword / alert-criteria / recipients screens.
function FeedSettingsMenu({
  onSettings, onUpdateFeed,
}: {
  onSettings: (screen: 'keywords' | 'criteria' | 'recipients' | 'filter' | 'allowlist' | 'sources' | 'coverage' | 'muted' | 'trialchanges') => void;
  onUpdateFeed: () => void;
}) {
  const [open, setOpen] = useState(false);
  const { can } = useAuth();
  type Action = 'keywords' | 'criteria' | 'recipients' | 'filter' | 'allowlist' | 'sources' | 'coverage' | 'muted' | 'trialchanges' | 'update';
  const allItems: {
    icon: typeof KeyRound; label: string;
    action?: Action; soon?: boolean;
  }[] = [
    { icon: SlidersHorizontal, label: 'Coverage', action: 'coverage' },
    { icon: Activity, label: 'Trial changes', action: 'trialchanges' },
    { icon: VolumeX, label: 'Muted shelf', action: 'muted' },
    { icon: KeyRound, label: 'Manage keywords', action: 'keywords' },
    { icon: Database, label: 'Manage sources', action: 'sources' },
    { icon: Funnel, label: 'News filter', action: 'filter' },
    { icon: ShieldCheck, label: 'Trusted sources', action: 'allowlist' },
    { icon: Bell, label: 'Set alert criteria', action: 'criteria' },
    { icon: Users, label: 'Manage alert recipients', action: 'recipients' },
    { icon: RefreshCw, label: 'Update feed', action: 'update' },
    { icon: Trash2, label: 'Clear feed', soon: true },
  ];
  // Members only see the config entries they're permitted to use. 'update' (feed
  // refresh) and "coming soon" placeholders are always shown.
  const items = allItems.filter(({ action, soon }) =>
    !action ||
    soon ||
    action === 'update' ||
    can(SETTINGS_PERMISSION[action as SettingsScreen]),
  );
  return (
    <div className="relative shrink-0">
      <button
        onClick={() => setOpen((v) => !v)}
        className="flex items-center gap-1.5 px-3 py-2 text-[13px] font-semibold rounded-lg border border-brand-100 text-brand hover:bg-brand-50"
      >
        <Settings className="w-3.5 h-3.5" />
        Feed settings
      </button>
      {open && (
        <>
          <div className="fixed inset-0 z-10" onClick={() => setOpen(false)} />
          <div className="absolute right-0 mt-1 w-60 bg-white border border-slate-200 rounded-lg shadow-lg z-20 py-1">
            {items.map(({ icon: Icon, label, action, soon }) => (
              <button
                key={label}
                disabled={soon}
                onClick={() => {
                  if (!action) return;
                  setOpen(false);
                  if (action === 'update') onUpdateFeed();
                  else onSettings(action);
                }}
                className={`w-full flex items-center justify-between gap-2 px-3 py-2 text-[13px] transition-colors ${
                  soon
                    ? 'text-slate-400 cursor-not-allowed'
                    : 'text-slate-600 hover:bg-brand-50 hover:text-brand'
                }`}
              >
                <span className="flex items-center gap-2">
                  <Icon className="w-3.5 h-3.5" />
                  {label}
                </span>
                {soon && (
                  <span className="text-[10px] uppercase font-bold text-brand/60 bg-brand-50 px-1.5 py-0.5 rounded">
                    Soon
                  </span>
                )}
              </button>
            ))}
          </div>
        </>
      )}
    </div>
  );
}
