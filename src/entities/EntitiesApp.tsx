// Competitors & Assets — entity intelligence pages + personalized watchlist.
// Browse companies/products/molecules, follow the ones you care about, and see
// a "My Watchlist" feed of recent coverage across everything you follow.
import { useEffect, useState, type ReactNode } from 'react';
import ReactMarkdown from 'react-markdown';
import {
  Building2, Pill, FlaskConical, Search, ArrowLeft, ExternalLink, Loader2, Star,
  FileText, Download, BarChart3, Bookmark, X as XIcon, BookOpenCheck,
} from 'lucide-react';

import {
  type EntityArticleItem, type EntityDetail, type EntityListItem, type FollowItem,
  type Battlecard, type CompetitiveAnalytics, type SavedSearch,
  addFollow, competitiveAnalytics, createSavedSearch, deleteSavedSearch, downloadCsv,
  entityDetail, generateBattlecard, listEntities, listFollows, listSavedSearches,
  removeFollow, watchlistFeed,
} from './api';
import { exportToDocx } from '../services/docxExport';

const MD_COMPONENTS = {
  h2: ({ children }: { children?: ReactNode }) => <h3 className="text-sm font-bold text-slate-800 mt-3 mb-1">{children}</h3>,
  h3: ({ children }: { children?: ReactNode }) => <h4 className="text-[13px] font-bold text-slate-700 mt-2 mb-1">{children}</h4>,
  ul: ({ children }: { children?: ReactNode }) => <ul className="list-disc pl-5 space-y-0.5 text-sm text-slate-700">{children}</ul>,
  p: ({ children }: { children?: ReactNode }) => <p className="text-sm text-slate-700 my-1">{children}</p>,
  strong: ({ children }: { children?: ReactNode }) => <strong className="font-semibold text-slate-900">{children}</strong>,
};

const TYPES: { v: string; label: string; icon: typeof Building2 }[] = [
  { v: 'company', label: 'Companies', icon: Building2 },
  { v: 'product', label: 'Products', icon: Pill },
  { v: 'molecule', label: 'Molecules', icon: FlaskConical },
];

const prettyEvent = (e: string | null) =>
  (e || '').replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase()) || '—';

function priorityClasses(p: string | null): string {
  if (p === 'high') return 'bg-red-100 text-red-700';
  if (p === 'medium') return 'bg-amber-100 text-amber-700';
  if (p === 'low') return 'bg-slate-100 text-slate-600';
  return 'bg-slate-100 text-slate-500';
}

const fmtDate = (s: string | null) => (s ? new Date(s).toLocaleDateString() : '');
const fkey = (t: string, v: string) => `${t}:${v}`;

export function EntitiesApp() {
  const [mode, setMode] = useState<'browse' | 'watchlist' | 'insights'>('browse');
  const [type, setType] = useState('company');
  const [q, setQ] = useState('');
  const [items, setItems] = useState<EntityListItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<{ type: string; name: string } | null>(null);
  const [follows, setFollows] = useState<FollowItem[]>([]);
  const [savedSearches, setSavedSearches] = useState<SavedSearch[]>([]);

  const followSet = new Set(follows.map((f) => fkey(f.entity_type, f.entity_value)));
  const isFollowing = (t: string, v: string) => followSet.has(fkey(t, v));

  const loadFollows = async () => {
    try { setFollows(await listFollows()); } catch { /* ignore */ }
  };
  useEffect(() => { void loadFollows(); }, []);

  const loadSaved = async () => {
    try { setSavedSearches(await listSavedSearches()); } catch { /* ignore */ }
  };
  useEffect(() => { void loadSaved(); }, []);

  const saveCurrentSearch = async () => {
    const name = q.trim() || `All ${type}`;
    try { await createSavedSearch(name, type, q); } finally { void loadSaved(); }
  };
  const removeSaved = async (id: string) => {
    setSavedSearches((s) => s.filter((x) => x.id !== id));
    try { await deleteSavedSearch(id); } catch { void loadSaved(); }
  };

  const toggleFollow = async (t: string, v: string) => {
    if (isFollowing(t, v)) {
      setFollows((f) => f.filter((x) => fkey(x.entity_type, x.entity_value) !== fkey(t, v)));
      try { await removeFollow(t, v); } catch { void loadFollows(); }
    } else {
      setFollows((f) => [{ entity_type: t, entity_value: v }, ...f]);
      try { await addFollow(t, v); } catch { void loadFollows(); }
    }
  };

  // Browse list (type / query).
  useEffect(() => {
    if (mode !== 'browse') return;
    let active = true;
    setLoading(true);
    const t = setTimeout(async () => {
      try {
        const data = await listEntities(type, q);
        if (active) { setItems(data); setError(null); }
      } catch (e) {
        if (active) setError((e as Error).message);
      } finally {
        if (active) setLoading(false);
      }
    }, 250);
    return () => { active = false; clearTimeout(t); };
  }, [type, q, mode]);

  if (selected) {
    return (
      <EntityView
        sel={selected}
        following={isFollowing(selected.type, selected.name)}
        onToggleFollow={() => toggleFollow(selected.type, selected.name)}
        onBack={() => setSelected(null)}
      />
    );
  }

  return (
    <div className="flex-1 min-h-0 overflow-y-auto bg-slate-50">
      <div className="max-w-5xl mx-auto w-full p-6 md:p-8">
        <div className="flex flex-wrap items-end justify-between gap-3 mb-5">
          <div>
            <h1 className="text-lg font-bold text-slate-800">Competitors &amp; Assets</h1>
            <p className="text-xs text-slate-400">Track companies, drugs and molecules — follow the ones you care about.</p>
          </div>
          <div className="flex items-center gap-1 bg-white border border-slate-200 rounded-lg p-1">
            <button onClick={() => setMode('browse')}
              className={`px-3 py-1.5 rounded-md text-sm font-semibold ${mode === 'browse' ? 'bg-brand text-white' : 'text-slate-500 hover:text-brand'}`}>
              Browse all
            </button>
            <button onClick={() => setMode('watchlist')}
              className={`flex items-center gap-1.5 px-3 py-1.5 rounded-md text-sm font-semibold ${mode === 'watchlist' ? 'bg-brand text-white' : 'text-slate-500 hover:text-brand'}`}>
              <Star className="w-4 h-4" /> My Watchlist ({follows.length})
            </button>
            <button onClick={() => setMode('insights')}
              className={`flex items-center gap-1.5 px-3 py-1.5 rounded-md text-sm font-semibold ${mode === 'insights' ? 'bg-brand text-white' : 'text-slate-500 hover:text-brand'}`}>
              <BarChart3 className="w-4 h-4" /> Insights
            </button>
          </div>
        </div>

        {mode === 'insights' ? (
          <InsightsView onOpen={(t, v) => setSelected({ type: t, name: v })} />
        ) : mode === 'watchlist' ? (
          <WatchlistView
            follows={follows}
            onOpen={(t, v) => setSelected({ type: t, name: v })}
            onUnfollow={toggleFollow}
          />
        ) : (
          <>
            <div className="flex flex-wrap items-center justify-between gap-3 mb-4">
              <div className="flex items-center gap-1 bg-white border border-slate-200 rounded-lg p-1">
                {TYPES.map(({ v, label, icon: Icon }) => (
                  <button key={v} onClick={() => { setType(v); setQ(''); }}
                    className={`flex items-center gap-1.5 px-3 py-1.5 rounded-md text-sm font-semibold transition-colors ${type === v ? 'bg-brand text-white' : 'text-slate-500 hover:text-brand'}`}>
                    <Icon className="w-4 h-4" /> {label}
                  </button>
                ))}
              </div>
              <div className="flex items-center gap-2">
                <div className="relative">
                  <Search className="w-4 h-4 absolute left-2.5 top-2.5 text-slate-400" />
                  <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search…"
                    className="w-56 bg-white border border-slate-200 rounded-md pl-8 pr-3 py-2 text-sm outline-none focus:ring-2 focus:ring-brand-100" />
                </div>
                <button onClick={() => void saveCurrentSearch()} title="Save this search"
                  className="flex items-center gap-1.5 px-3 py-2 text-sm font-semibold rounded-md border border-slate-200 text-slate-600 hover:text-brand">
                  <Bookmark className="w-4 h-4" /> Save
                </button>
              </div>
            </div>

            {savedSearches.length > 0 && (
              <div className="flex flex-wrap gap-2 mb-3">
                <span className="text-[11px] font-bold uppercase tracking-wider text-slate-400 self-center">Saved:</span>
                {savedSearches.map((s) => (
                  <span key={s.id} className="inline-flex items-center gap-1.5 bg-white border border-slate-200 rounded-full pl-3 pr-2 py-1 text-xs">
                    <button onClick={() => { setType(s.kind); setQ(s.query || ''); }} className="font-semibold text-slate-600 hover:text-brand">{s.name}</button>
                    <button onClick={() => void removeSaved(s.id)} title="Delete" className="text-slate-300 hover:text-red-500"><XIcon className="w-3 h-3" /></button>
                  </span>
                ))}
              </div>
            )}

            {error && <div className="text-xs text-red-600 bg-red-50 border border-red-200 rounded-md px-3 py-2 mb-4">{error}</div>}

            {loading ? (
              <div className="flex items-center justify-center py-16"><Loader2 className="w-6 h-6 animate-spin text-brand" /></div>
            ) : items.length === 0 ? (
              <div className="text-center text-sm text-slate-400 bg-white border border-slate-200 rounded-xl p-10">
                No entities found. They appear here once enriched articles tag them.
              </div>
            ) : (
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
                {items.map((it) => (
                  <div key={`${it.entity_type}:${it.name}`}
                    className="relative bg-white border border-slate-200 rounded-xl p-4 hover:border-brand-200 hover:shadow-sm transition-all">
                    <button onClick={(e) => { e.stopPropagation(); void toggleFollow(it.entity_type, it.name); }}
                      title={isFollowing(it.entity_type, it.name) ? 'Unfollow' : 'Follow'}
                      className="absolute top-3 right-3 text-slate-300 hover:text-brand">
                      <Star className={`w-4 h-4 ${isFollowing(it.entity_type, it.name) ? 'fill-brand text-brand' : ''}`} />
                    </button>
                    <button onClick={() => setSelected({ type: it.entity_type, name: it.name })} className="text-left w-full">
                      <p className="text-sm font-bold text-slate-800 truncate pr-6">{it.name}</p>
                      <p className="text-xs text-slate-400 mt-1">
                        <span className="font-semibold text-brand">{it.article_count}</span> articles
                        {it.last_seen ? ` · last ${fmtDate(it.last_seen)}` : ''}
                      </p>
                    </button>
                  </div>
                ))}
              </div>
            )}
          </>
        )}
      </div>
    </div>
  );
}

function WatchlistView({
  follows, onOpen, onUnfollow,
}: {
  follows: FollowItem[];
  onOpen: (type: string, value: string) => void;
  onUnfollow: (type: string, value: string) => void;
}) {
  const [feed, setFeed] = useState<EntityArticleItem[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let active = true;
    setLoading(true);
    (async () => {
      try { const d = await watchlistFeed(50); if (active) setFeed(d); }
      catch { /* ignore */ }
      finally { if (active) setLoading(false); }
    })();
  }, [follows.length]);

  if (follows.length === 0) {
    return (
      <div className="text-center text-sm text-slate-400 bg-white border border-slate-200 rounded-xl p-10">
        You're not following anything yet. Open a company or asset and hit <Star className="inline w-3.5 h-3.5 -mt-0.5" /> <span className="font-semibold text-slate-600">Follow</span>.
      </div>
    );
  }

  return (
    <>
      <div className="flex flex-wrap gap-2 mb-5">
        {follows.map((f) => (
          <span key={fkey(f.entity_type, f.entity_value)}
            className="inline-flex items-center gap-1.5 bg-white border border-slate-200 rounded-full pl-3 pr-2 py-1 text-sm">
            <button onClick={() => onOpen(f.entity_type, f.entity_value)} className="font-semibold text-slate-700 hover:text-brand">
              {f.entity_value}
            </button>
            <button onClick={() => onUnfollow(f.entity_type, f.entity_value)} title="Unfollow"
              className="text-slate-300 hover:text-red-500">×</button>
          </span>
        ))}
      </div>

      <h2 className="text-sm font-bold text-slate-700 mb-2">Recent coverage across your watchlist</h2>
      {loading ? (
        <div className="flex items-center justify-center py-12"><Loader2 className="w-6 h-6 animate-spin text-brand" /></div>
      ) : feed.length === 0 ? (
        <p className="text-sm text-slate-400 bg-white border border-slate-200 rounded-xl p-6">No recent coverage for your followed entities.</p>
      ) : (
        <div className="space-y-2">{feed.map((a) => <ArticleRow key={a.id} a={a} />)}</div>
      )}
    </>
  );
}

function EntityView({
  sel, following, onToggleFollow, onBack,
}: {
  sel: { type: string; name: string };
  following: boolean;
  onToggleFollow: () => void;
  onBack: () => void;
}) {
  const [detail, setDetail] = useState<EntityDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [card, setCard] = useState<Battlecard | null>(null);
  const [cardLoading, setCardLoading] = useState(false);
  const [cardError, setCardError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setCard(null);
    setCardError(null);
    (async () => {
      try { const d = await entityDetail(sel.type, sel.name); if (active) { setDetail(d); setError(null); } }
      catch (e) { if (active) setError((e as Error).message); }
      finally { if (active) setLoading(false); }
    })();
    return () => { active = false; };
  }, [sel.type, sel.name]);

  const makeCard = async () => {
    setCardLoading(true);
    setCardError(null);
    try {
      setCard(await generateBattlecard(sel.type, sel.name));
    } catch (e) {
      setCardError((e as Error).message);
    } finally {
      setCardLoading(false);
    }
  };

  return (
    <div className="flex-1 min-h-0 overflow-y-auto bg-slate-50">
      <div className="max-w-4xl mx-auto w-full p-6 md:p-8">
        <button onClick={onBack} className="flex items-center gap-1.5 text-sm font-semibold text-slate-500 hover:text-brand mb-4">
          <ArrowLeft className="w-4 h-4" /> Back to all
        </button>

        {loading ? (
          <div className="flex items-center justify-center py-16"><Loader2 className="w-6 h-6 animate-spin text-brand" /></div>
        ) : error ? (
          <div className="text-xs text-red-600 bg-red-50 border border-red-200 rounded-md px-3 py-2">{error}</div>
        ) : detail ? (
          <>
            <div className="bg-white border border-slate-200 rounded-xl p-5 mb-4">
              <div className="flex items-start justify-between gap-3">
                <div>
                  <div className="flex items-center gap-2 flex-wrap">
                    <h1 className="text-xl font-bold text-slate-800">{detail.name}</h1>
                    <span className="text-[10px] uppercase font-bold text-brand bg-brand/10 px-1.5 py-0.5 rounded">{detail.entity_type}</span>
                  </div>
                  <p className="text-xs text-slate-400 mt-1">
                    <span className="font-semibold text-brand">{detail.article_count}</span> articles
                    {detail.last_seen ? ` · last seen ${fmtDate(detail.last_seen)}` : ''}
                  </p>
                  {detail.aliases.length > 0 && (
                    <p className="text-xs text-slate-400 mt-1">Also known as: {detail.aliases.join(', ')}</p>
                  )}
                </div>
                <div className="flex items-center gap-2 shrink-0">
                  <button onClick={() => void makeCard()} disabled={cardLoading}
                    className="flex items-center gap-1.5 px-3 py-2 rounded-md text-sm font-bold border border-brand-100 text-brand hover:bg-brand-50 transition-colors disabled:opacity-50">
                    {cardLoading ? <Loader2 className="w-4 h-4 animate-spin" /> : <FileText className="w-4 h-4" />} Battlecard
                  </button>
                  <button onClick={onToggleFollow}
                    className={`flex items-center gap-1.5 px-3 py-2 rounded-md text-sm font-bold transition-colors ${following ? 'bg-brand/10 text-brand' : 'bg-brand text-white hover:bg-brand-dark'}`}>
                    <Star className={`w-4 h-4 ${following ? 'fill-brand' : ''}`} /> {following ? 'Following' : 'Follow'}
                  </button>
                </div>
              </div>

              <div className="flex flex-wrap gap-4 mt-4">
                {detail.by_event_type.length > 0 && <Breakdown title="By event type" stats={detail.by_event_type} pretty />}
                {detail.by_indication.length > 0 && <Breakdown title="By indication" stats={detail.by_indication} />}
              </div>
            </div>

            {cardError && (
              <div className="text-xs text-red-600 bg-red-50 border border-red-200 rounded-md px-3 py-2 mb-4">{cardError}</div>
            )}
            {card && (
              <div className="bg-white border border-slate-200 rounded-xl p-5 mb-4">
                <div className="flex items-center justify-between mb-2">
                  <h2 className="text-sm font-bold text-slate-800 flex items-center gap-1.5">
                    <FileText className="w-4 h-4 text-brand" /> Battlecard
                  </h2>
                  <button onClick={() => void exportToDocx(card.markdown, `${detail.name} Battlecard`)}
                    className="flex items-center gap-1.5 text-xs font-semibold text-brand hover:text-brand-dark">
                    <Download className="w-3.5 h-3.5" /> Download .docx
                  </button>
                </div>
                <ReactMarkdown components={MD_COMPONENTS}>{card.markdown}</ReactMarkdown>
                <p className="text-[10px] text-slate-400 mt-3">
                  Generated from {card.article_count} recent items · {card.model}
                </p>
              </div>
            )}

            {detail.intel && detail.intel.length > 0 && (
              <div className="bg-white border border-slate-200 rounded-xl p-5 mb-4">
                <h2 className="text-sm font-bold text-slate-800 flex items-center gap-1.5 mb-3">
                  <BookOpenCheck className="w-4 h-4 text-brand" /> Intel log
                  <span className="text-[10px] font-normal text-slate-400">
                    {detail.intel.length} {detail.intel.length === 1 ? 'fact' : 'facts'} learned from past alerts
                  </span>
                </h2>
                <ul className="space-y-2">
                  {detail.intel.map((it) => (
                    <li key={it.id} className="flex items-start gap-2 text-sm text-slate-700">
                      <span className="mt-1.5 w-1.5 h-1.5 rounded-full bg-brand shrink-0" />
                      <span className="flex-1">
                        {it.fact}
                        <span className="ml-2 align-middle text-[10px] text-slate-400">
                          {it.category && it.category !== 'other' && (
                            <span className="uppercase tracking-wider font-bold bg-slate-100 px-1.5 py-0.5 rounded mr-1">{it.category}</span>
                          )}
                          {it.source_label ? `· ${it.source_label}` : ''}
                          {it.created_at ? ` · ${fmtDate(it.created_at)}` : ''}
                        </span>
                      </span>
                    </li>
                  ))}
                </ul>
              </div>
            )}

            <div className="flex items-center justify-between mb-2">
              <h2 className="text-sm font-bold text-slate-700">Recent coverage</h2>
              {detail.recent_articles.length > 0 && (
                <button
                  onClick={() => downloadCsv(
                    `${detail.name}-coverage.csv`,
                    detail.recent_articles.map((a) => ({
                      date: a.created_at || '', source: a.source_name || '',
                      priority: a.priority || '', event_type: a.event_type || '',
                      title: a.title || '', url: a.url || '',
                    })),
                  )}
                  className="flex items-center gap-1.5 text-xs font-semibold text-slate-500 hover:text-brand"
                >
                  <Download className="w-3.5 h-3.5" /> Export CSV
                </button>
              )}
            </div>
            {detail.recent_articles.length === 0 ? (
              <p className="text-sm text-slate-400 bg-white border border-slate-200 rounded-xl p-6">No articles yet.</p>
            ) : (
              <div className="space-y-2">{detail.recent_articles.map((a) => <ArticleRow key={a.id} a={a} />)}</div>
            )}
          </>
        ) : null}
      </div>
    </div>
  );
}

function InsightsView({ onOpen }: { onOpen: (type: string, value: string) => void }) {
  const [data, setData] = useState<CompetitiveAnalytics | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let active = true;
    setLoading(true);
    competitiveAnalytics(90)
      .then((d) => { if (active) setData(d); })
      .catch(() => { /* ignore */ })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, []);

  if (loading) return <div className="flex items-center justify-center py-16"><Loader2 className="w-6 h-6 animate-spin text-brand" /></div>;
  if (!data) return <p className="text-sm text-slate-400">No analytics available.</p>;
  const maxWeek = Math.max(1, ...data.weekly.map((w) => w.count));

  return (
    <div className="space-y-4">
      <p className="text-xs text-slate-400">Last {data.range_days} days across all monitored coverage.</p>

      <Panel title="Share of voice — companies">
        {data.share_of_voice.length === 0 ? <p className="text-xs text-slate-400">No data.</p> :
          data.share_of_voice.map((s) => (
            <button key={s.name} onClick={() => onOpen('company', s.name)} className="block w-full text-left group">
              <div className="flex items-center justify-between text-xs mb-0.5">
                <span className="font-semibold text-slate-700 group-hover:text-brand">{s.name}</span>
                <span className="text-slate-400">{s.count} · {s.pct}%</span>
              </div>
              <div className="h-2 bg-slate-100 rounded-full overflow-hidden mb-2">
                <div className="h-full bg-brand rounded-full" style={{ width: `${s.pct}%` }} />
              </div>
            </button>
          ))}
      </Panel>

      <Panel title="Weekly activity">
        <div className="flex items-end gap-1 h-28">
          {data.weekly.map((w) => (
            <div key={w.week} className="flex-1 flex flex-col items-center justify-end" title={`${w.week}: ${w.count}`}>
              <div className="w-full bg-brand/70 rounded-t" style={{ height: `${Math.max(4, (w.count / maxWeek) * 100)}%` }} />
            </div>
          ))}
        </div>
        <p className="text-[10px] text-slate-400 mt-1">{data.weekly.length} weeks · peak {maxWeek}/wk</p>
      </Panel>

      <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
        <Panel title="By event type"><LabelBars items={data.by_event_type} pretty /></Panel>
        <Panel title="By indication"><LabelBars items={data.by_indication} /></Panel>
      </div>
    </div>
  );
}

function Panel({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="bg-white border border-slate-200 rounded-xl p-4">
      <h2 className="text-sm font-bold text-slate-700 mb-3">{title}</h2>
      {children}
    </div>
  );
}

function LabelBars({ items, pretty }: { items: { label: string; count: number }[]; pretty?: boolean }) {
  const max = Math.max(1, ...items.map((i) => i.count));
  if (items.length === 0) return <p className="text-xs text-slate-400">No data.</p>;
  return (
    <div className="space-y-1.5">
      {items.slice(0, 10).map((i) => (
        <div key={i.label}>
          <div className="flex items-center justify-between text-xs mb-0.5">
            <span className="text-slate-600">{pretty ? prettyEvent(i.label) : i.label}</span>
            <span className="text-slate-400">{i.count}</span>
          </div>
          <div className="h-1.5 bg-slate-100 rounded-full overflow-hidden">
            <div className="h-full bg-brand/60 rounded-full" style={{ width: `${(i.count / max) * 100}%` }} />
          </div>
        </div>
      ))}
    </div>
  );
}

function ArticleRow({ a }: { a: EntityArticleItem }) {
  return (
    <div className="bg-white border border-slate-200 rounded-lg p-4">
      <div className="flex items-center gap-2 mb-1 flex-wrap">
        <span className={`text-[10px] uppercase font-bold px-1.5 py-0.5 rounded ${priorityClasses(a.priority)}`}>{a.priority || 'n/a'}</span>
        <span className="text-[11px] text-slate-400">{prettyEvent(a.event_type)}</span>
        <span className="text-[11px] text-slate-300">·</span>
        <span className="text-[11px] text-slate-400">{a.source_name || 'unknown'}</span>
        <span className="text-[11px] text-slate-300">·</span>
        <span className="text-[11px] text-slate-400">{fmtDate(a.created_at)}</span>
      </div>
      <a href={a.url || '#'} target="_blank" rel="noreferrer"
        className="text-sm font-semibold text-slate-800 hover:text-brand inline-flex items-start gap-1">
        {a.title || '(untitled)'}
        <ExternalLink className="w-3 h-3 mt-1 shrink-0 text-slate-300" />
      </a>
      {a.summary && <p className="text-xs text-slate-500 mt-1 line-clamp-2">{a.summary}</p>}
    </div>
  );
}

function Breakdown({ title, stats, pretty }: { title: string; stats: { label: string; count: number }[]; pretty?: boolean }) {
  return (
    <div>
      <p className="text-[11px] font-bold uppercase tracking-wider text-slate-500 mb-1.5">{title}</p>
      <div className="flex flex-wrap gap-1.5">
        {stats.slice(0, 8).map((s) => (
          <span key={s.label} className="text-[11px] bg-slate-100 text-slate-600 rounded-full px-2 py-0.5">
            {pretty ? prettyEvent(s.label) : s.label} <span className="font-bold text-slate-800">{s.count}</span>
          </span>
        ))}
      </div>
    </div>
  );
}
