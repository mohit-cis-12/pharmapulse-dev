// Feed detail — the full news list for one indication feed.
import { useCallback, useEffect, useRef, useState } from 'react';
import {
  Search, SlidersHorizontal, Settings, ChevronDown,
  KeyRound, Bell, Users, RefreshCw, Trash2, Cpu, Funnel, ShieldCheck, Database,
} from 'lucide-react';
import { newsApi, type FeedNewsList, type FeedNewsItem, type Priority } from './api';
import {
  Loading, ErrorState, EmptyState, PriorityPill, CategoryTag,
  prettyEvent, fmtDate, toStringList,
} from './components';
import { useAuth } from '../auth/AuthContext';
import { SETTINGS_PERMISSION, type SettingsScreen } from './NewsApp';

export function FeedPage({
  indication, onOpenArticle, onHome, onSettings,
}: {
  indication: string;
  onOpenArticle: (indication: string, articleId: string) => void;
  onHome: () => void;
  onSettings: (screen: 'keywords' | 'criteria' | 'recipients' | 'ai' | 'filter' | 'allowlist' | 'sources') => void;
}) {
  const [data, setData] = useState<FeedNewsList | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [search, setSearch] = useState('');
  const [priority, setPriority] = useState<Priority | ''>('');
  const [showFilters, setShowFilters] = useState(false);
  // Transient "Fetching…" / "Queued" toast banner shown beneath the header.
  const [fetchNotice, setFetchNotice] = useState<string | null>(null);

  const load = useCallback(() => {
    setLoading(true);
    setError(null);
    newsApi.feed(indication, {
      search: search || undefined,
      priority: priority || undefined,
      limit: 100,
    })
      .then(setData)
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  }, [indication, search, priority]);

  // Debounce search; react immediately to indication / priority changes.
  const first = useRef(true);
  useEffect(() => {
    if (first.current) { first.current = false; load(); return; }
    const t = setTimeout(load, 350);
    return () => clearTimeout(t);
  }, [load]);

  return (
    <div className="flex-1 min-h-0 overflow-y-auto">
      <div className="max-w-5xl mx-auto px-8 py-8">
      {/* Breadcrumb */}
      <div className="flex items-center gap-1.5 text-[13px] mb-3">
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

      {/* Filters + search */}
      <div className="mt-5 mb-2">
        <div className="flex items-center gap-3">
          <button
            onClick={() => setShowFilters((v) => !v)}
            className="flex items-center gap-1.5 px-3 py-2 text-[13px] font-semibold rounded-lg border border-slate-200 text-slate-600 hover:bg-white"
          >
            <SlidersHorizontal className="w-3.5 h-3.5" />
            Filters
            <ChevronDown className={`w-3.5 h-3.5 transition-transform ${showFilters ? 'rotate-180' : ''}`} />
          </button>
          <span className="text-[13px] text-slate-400">
            {data ? `${data.total} item${data.total === 1 ? '' : 's'}` : ''}
          </span>
        </div>
        {showFilters && (
          <div className="mt-2 flex items-center gap-2 p-3 bg-white border border-slate-200 rounded-lg">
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

      {/* List */}
      <div className="bg-white rounded-xl border border-slate-200">
        {loading && <Loading label="Loading news…" />}
        {error && <ErrorState message={error} />}
        {data && !loading && data.items.length === 0 && (
          <EmptyState
            title="No news matches"
            hint="Try clearing filters, or wait for the pipeline's next crawl."
          />
        )}
        {data && !loading && data.items.map((item, i) => (
          <div key={item.article_id}>
            {i > 0 && <div className="h-px bg-slate-100" />}
            <NewsRow
              item={item}
              onClick={() => onOpenArticle(indication, item.article_id)}
            />
          </div>
        ))}
      </div>
      </div>
    </div>
  );
}

export function NewsRow({ item, onClick }: { item: FeedNewsItem; onClick: () => void }) {
  const facts = toStringList(item.key_facts);
  const [expanded, setExpanded] = useState(false);
  const dups = item.duplicates ?? [];
  return (
    <div className="px-6 py-5 hover:bg-brand-50/40 transition-colors group">
      <button onClick={onClick} className="w-full text-left block">
        <p className="text-[15px] font-bold text-slate-800 leading-snug group-hover:text-brand transition-colors">
          {item.headline || item.title}
        </p>
        {facts.length > 0 ? (
          <ul className="mt-2 space-y-1">
            {facts.slice(0, 3).map((f, i) => (
              <li key={i} className="text-[13px] text-slate-600 leading-relaxed pl-4 relative">
                <span className="absolute left-0 text-brand">•</span>
                {f}
              </li>
            ))}
          </ul>
        ) : item.summary ? (
          <p className="mt-2 text-[13px] text-slate-600 leading-relaxed line-clamp-3">
            {item.summary}
          </p>
        ) : null}
        <div className="flex items-center gap-2 mt-3 flex-wrap">
          <span className="text-[12px] text-slate-400">
            {fmtDate(item.published_at ?? item.scraped_at)}
          </span>
          <span className="text-slate-300">•</span>
          <CategoryTag>{prettyEvent(item.event_type)}</CategoryTag>
          <PriorityPill priority={item.priority} isAlert={item.is_alert} />
          {item.source_name && (
            <span className="text-[12px] text-slate-400">
              Posted on <span className="text-brand font-medium">{item.source_name}</span>
            </span>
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

// Feed settings — routes to the keyword / alert-criteria / recipients screens.
function FeedSettingsMenu({
  onSettings, onUpdateFeed,
}: {
  onSettings: (screen: 'keywords' | 'criteria' | 'recipients' | 'ai' | 'filter' | 'allowlist' | 'sources') => void;
  onUpdateFeed: () => void;
}) {
  const [open, setOpen] = useState(false);
  const { can } = useAuth();
  type Action = 'keywords' | 'criteria' | 'recipients' | 'ai' | 'filter' | 'allowlist' | 'sources' | 'update';
  const allItems: {
    icon: typeof KeyRound; label: string;
    action?: Action; soon?: boolean;
  }[] = [
    { icon: KeyRound, label: 'Manage keywords', action: 'keywords' },
    { icon: Database, label: 'Manage sources', action: 'sources' },
    { icon: Funnel, label: 'News filter', action: 'filter' },
    { icon: ShieldCheck, label: 'Trusted sources', action: 'allowlist' },
    { icon: Bell, label: 'Set alert criteria', action: 'criteria' },
    { icon: Users, label: 'Manage alert recipients', action: 'recipients' },
    { icon: Cpu, label: 'AI model settings', action: 'ai' },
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
