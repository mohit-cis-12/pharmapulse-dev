// Search Archive — keyword + semantic search across the article corpus.
import { useState } from 'react';
import { Search, Sparkles, Type, ExternalLink } from 'lucide-react';
import { api, type SearchResultItem } from '../api';
import {
  SectionCard, StatusBadge, Tag, Spinner, EmptyState, ErrorBanner, fmtDate,
} from '../components';

type Mode = 'keyword' | 'semantic';

export function SearchView() {
  const [query, setQuery] = useState('');
  const [mode, setMode] = useState<Mode>('keyword');
  const [results, setResults] = useState<SearchResultItem[] | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [ranQuery, setRanQuery] = useState('');

  const run = async () => {
    const q = query.trim();
    if (!q) return;
    setLoading(true);
    setError(null);
    try {
      const res = await api.search(q, mode, 40);
      setResults(res.items);
      setRanQuery(q);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Search failed');
      setResults(null);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-2xl font-bold text-slate-800 tracking-tight">Search Archive</h2>
        <p className="text-sm text-slate-400 mt-1">
          Search every ingested article — by keyword, or by meaning with semantic search.
        </p>
      </div>

      <SectionCard title="Query">
        <div className="p-5 space-y-4">
          {/* Mode toggle */}
          <div className="flex gap-2">
            <button
              onClick={() => setMode('keyword')}
              className={`flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-[13px] font-semibold border transition-colors ${
                mode === 'keyword'
                  ? 'bg-pharma-accent text-white border-pharma-accent'
                  : 'bg-white text-slate-600 border-slate-200 hover:border-slate-300'
              }`}
            >
              <Type className="w-3.5 h-3.5" /> Keyword
            </button>
            <button
              onClick={() => setMode('semantic')}
              className={`flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-[13px] font-semibold border transition-colors ${
                mode === 'semantic'
                  ? 'bg-pharma-accent text-white border-pharma-accent'
                  : 'bg-white text-slate-600 border-slate-200 hover:border-slate-300'
              }`}
            >
              <Sparkles className="w-3.5 h-3.5" /> Semantic
            </button>
          </div>

          {/* Search box */}
          <div className="flex gap-2">
            <div className="relative flex-1">
              <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-slate-400" />
              <input
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                onKeyDown={(e) => e.key === 'Enter' && run()}
                placeholder={
                  mode === 'semantic'
                    ? 'Describe what you are looking for…'
                    : 'Search titles and summaries…'
                }
                className="w-full pl-9 pr-3 py-2.5 text-sm bg-white border border-slate-200 rounded-lg outline-none focus:border-pharma-accent"
              />
            </div>
            <button
              onClick={run}
              disabled={loading || !query.trim()}
              className="px-5 py-2.5 text-sm font-bold rounded-lg bg-pharma-accent text-white hover:opacity-90 disabled:opacity-40"
            >
              Search
            </button>
          </div>
          <p className="text-[12px] text-slate-400">
            {mode === 'semantic'
              ? 'Semantic search matches by meaning — try a phrase, not just keywords.'
              : 'Keyword search matches exact text in titles and summaries.'}
          </p>
        </div>
      </SectionCard>

      {error && <ErrorBanner message={error} />}
      {loading && <Spinner label="Searching…" />}

      {!loading && results && (
        <SectionCard
          title="Results"
          subtitle={`${results.length} result${results.length === 1 ? '' : 's'} for “${ranQuery}”`}
        >
          {results.length === 0 ? (
            <EmptyState
              title="No matches"
              hint="Try different words, or switch search mode."
            />
          ) : (
            <div className="divide-y divide-slate-100">
              {results.map((r) => (
                <div key={r.article_id} className="px-6 py-4">
                  <div className="flex items-start justify-between gap-4">
                    <p className="text-[14px] font-bold text-slate-800 leading-snug">
                      {r.headline || r.title}
                    </p>
                    {r.similarity != null && (
                      <span className="shrink-0 text-[11px] font-bold text-pharma-accent tabular-nums">
                        {Math.round(r.similarity * 100)}% match
                      </span>
                    )}
                  </div>
                  {r.summary && (
                    <p className="text-[13px] text-slate-500 mt-1 leading-relaxed line-clamp-2">
                      {r.summary}
                    </p>
                  )}
                  <div className="flex items-center gap-2 mt-2 flex-wrap">
                    {r.feed_key && <Tag>{r.feed_key}</Tag>}
                    {r.event_type && <Tag>{r.event_type.replace(/_/g, ' ')}</Tag>}
                    {r.priority && <StatusBadge value={r.priority} />}
                    <span className="text-[12px] text-slate-400">
                      {fmtDate(r.published_at || r.scraped_at)}
                    </span>
                    <a
                      href={r.url}
                      target="_blank"
                      rel="noreferrer"
                      className="flex items-center gap-1 text-[12px] text-pharma-accent font-medium hover:underline"
                    >
                      Source <ExternalLink className="w-3 h-3" />
                    </a>
                  </div>
                </div>
              ))}
            </div>
          )}
        </SectionCard>
      )}
    </div>
  );
}
