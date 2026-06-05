// Articles screen — browse pipeline articles and inspect AI enrichment.
import { useCallback, useEffect, useState } from 'react';
import { RefreshCw, Search, X, ChevronDown, ChevronRight, ShieldCheck, CheckCircle2, XCircle } from 'lucide-react';
import {
  api, Article, ArticleAudit, ArticleDetail, ArticleStatus, FilterStage, Paginated,
} from '../api';
import {
  EmptyState, ErrorBanner, Pagination, SectionCard, Spinner, StatusBadge,
  Tag, fmtDate,
} from '../components';

const PAGE = 25;

export function ArticlesView() {
  const [data, setData] = useState<Paginated<Article> | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [offset, setOffset] = useState(0);
  const [status, setStatus] = useState<ArticleStatus | ''>('');
  const [stage, setStage] = useState<FilterStage | ''>('');
  const [search, setSearch] = useState('');
  const [searchInput, setSearchInput] = useState('');
  const [selected, setSelected] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await api.listArticles({
        status: status || undefined,
        filter_stage: stage || undefined,
        search: search || undefined,
        limit: PAGE,
        offset,
      });
      setData(res);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to load articles');
    } finally {
      setLoading(false);
    }
  }, [status, stage, search, offset]);

  useEffect(() => { load(); }, [load]);

  return (
    <div className="flex flex-col gap-6">
      <div className="flex items-center justify-between">
        <div>
          <h2 className="text-xl font-bold text-slate-800 tracking-tight">Articles</h2>
          <p className="text-sm text-slate-400">
            {data ? `${data.total.toLocaleString()} articles` : 'Loading…'} · crawled, filtered & enriched content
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

      <SectionCard
        title="Article Stream"
        actions={
          <div className="flex flex-wrap gap-2 items-center">
            <form
              onSubmit={(e) => { e.preventDefault(); setOffset(0); setSearch(searchInput); }}
              className="relative"
            >
              <Search className="w-3.5 h-3.5 absolute left-2.5 top-2 text-slate-400" />
              <input
                value={searchInput}
                onChange={(e) => setSearchInput(e.target.value)}
                placeholder="Search titles…"
                className="text-xs border border-slate-200 rounded-lg pl-8 pr-2.5 py-1.5 text-slate-600 outline-none focus:border-pharma-accent w-44"
              />
            </form>
            <Select value={status} onChange={(v) => { setStatus(v as ArticleStatus | ''); setOffset(0); }}
              options={['', 'new', 'processing', 'processed', 'duplicate', 'filtered_out', 'failed']}
              placeholder="All statuses" />
            <Select value={stage} onChange={(v) => { setStage(v as FilterStage | ''); setOffset(0); }}
              options={['', 'a_keyword', 'b_ner', 'c_llm', 'passed_all']}
              placeholder="All stages" />
          </div>
        }
      >
        {error && <div className="p-6"><ErrorBanner message={error} /></div>}
        {loading && !data ? (
          <Spinner label="Loading articles…" />
        ) : data && data.items.length === 0 ? (
          <EmptyState
            title="No articles yet"
            hint="Articles appear once the crawl + filter pipeline has run. Start the Celery workers to populate this stream."
          />
        ) : data ? (
          <>
            <div className="divide-y divide-slate-50">
              {data.items.map((a) => (
                <button
                  key={a.id}
                  onClick={() => setSelected(a.id)}
                  className="w-full text-left px-6 py-3 hover:bg-slate-50/60 flex items-center gap-4"
                >
                  <div className="flex-1 min-w-0">
                    <p className="font-semibold text-slate-700 text-sm leading-tight line-clamp-1">
                      {a.title}
                    </p>
                    <p className="text-[11px] text-slate-400 truncate">{a.url}</p>
                  </div>
                  <StatusBadge value={a.status} />
                  {a.filter_stage_reached && <Tag>{a.filter_stage_reached}</Tag>}
                  <span className="text-[11px] text-slate-400 w-24 text-right shrink-0">
                    {fmtDate(a.scraped_at)}
                  </span>
                </button>
              ))}
            </div>
            <Pagination total={data.total} limit={PAGE} offset={offset} onChange={setOffset} />
          </>
        ) : null}
      </SectionCard>

      {selected && <ArticleDetailDrawer id={selected} onClose={() => setSelected(null)} />}
    </div>
  );
}

function Select({
  value, onChange, options, placeholder,
}: {
  value: string;
  onChange: (v: string) => void;
  options: string[];
  placeholder: string;
}) {
  return (
    <select
      value={value}
      onChange={(e) => onChange(e.target.value)}
      className="text-xs border border-slate-200 rounded-lg px-2.5 py-1.5 text-slate-600 bg-white outline-none focus:border-pharma-accent"
    >
      {options.map((o) => (
        <option key={o} value={o}>{o === '' ? placeholder : o.replace(/_/g, ' ')}</option>
      ))}
    </select>
  );
}

function ArticleDetailDrawer({ id, onClose }: { id: string; onClose: () => void }) {
  const [detail, setDetail] = useState<ArticleDetail | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    (async () => {
      try {
        setDetail(await api.getArticle(id));
      } catch (e) {
        setError(e instanceof Error ? e.message : 'Failed to load article');
      }
    })();
  }, [id]);

  const ai = detail?.ai_analysis;

  return (
    <div className="fixed inset-0 z-40 flex justify-end bg-slate-900/30" onClick={onClose}>
      <div
        className="w-full max-w-2xl h-full bg-white shadow-2xl overflow-y-auto"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="sticky top-0 bg-white border-b border-slate-100 px-6 py-4 flex justify-between items-center">
          <h3 className="font-bold text-slate-800">Article detail</h3>
          <button onClick={onClose} className="p-1 text-slate-400 hover:text-slate-700">
            <X className="w-5 h-5" />
          </button>
        </div>
        <div className="p-6">
          {error && <ErrorBanner message={error} />}
          {!detail && !error && <Spinner />}
          {detail && (
            <div className="flex flex-col gap-5">
              <div>
                <p className="text-lg font-bold text-slate-800 leading-snug">{detail.title}</p>
                <a
                  href={detail.url} target="_blank" rel="noreferrer"
                  className="text-xs text-pharma-accent break-all hover:underline"
                >
                  {detail.url}
                </a>
                <div className="flex flex-wrap gap-2 mt-2">
                  <StatusBadge value={detail.status} />
                  {detail.filter_stage_reached && <Tag>stage: {detail.filter_stage_reached}</Tag>}
                  {detail.word_count != null && <Tag>{detail.word_count} words</Tag>}
                  <Tag>scraped {fmtDate(detail.scraped_at)}</Tag>
                </div>
              </div>

              {ai ? (
                <div className="flex flex-col gap-4">
                  <div className="p-4 bg-slate-50 rounded-lg border border-slate-100">
                    <div className="flex items-center justify-between mb-2">
                      <p className="text-xs uppercase tracking-wider text-slate-400 font-bold">
                        AI Enrichment
                      </p>
                      <div className="flex items-center gap-2">
                        {ai.priority && <StatusBadge value={ai.priority} />}
                        {ai.priority_score != null && (
                          <span className="text-sm font-bold text-slate-700">
                            score {ai.priority_score}
                          </span>
                        )}
                      </div>
                    </div>
                    {ai.headline && <p className="font-semibold text-slate-800">{ai.headline}</p>}
                    {ai.summary && <p className="text-sm text-slate-600 mt-1">{ai.summary}</p>}
                  </div>
                  {ai.competitive_implications && (
                    <Block label="Competitive implications">{ai.competitive_implications}</Block>
                  )}
                  {ai.business_impact && (
                    <Block label="Business impact">{ai.business_impact}</Block>
                  )}
                  {ai.recommended_action && (
                    <Block label="Recommended action">{ai.recommended_action}</Block>
                  )}
                  {ai.event_type && (
                    <div className="flex flex-wrap gap-2">
                      <Tag>event: {ai.event_type}</Tag>
                      {(ai.products ?? []).map((p) => <Tag key={p}>{p}</Tag>)}
                      {(ai.therapy_areas ?? []).map((t) => <Tag key={t}>{t}</Tag>)}
                    </div>
                  )}
                </div>
              ) : (
                <p className="text-sm text-slate-400">
                  Not yet AI-enriched — this article has not passed all three filter stages.
                </p>
              )}

              {detail.entities.length > 0 && (
                <div>
                  <p className="text-xs uppercase tracking-wider text-slate-400 font-bold mb-2">
                    Extracted entities
                  </p>
                  <div className="flex flex-wrap gap-2">
                    {detail.entities.map((e) => (
                      <Tag key={e.id}>
                        {e.entity_type}: {e.entity_value}
                      </Tag>
                    ))}
                  </div>
                </div>
              )}

              <AuditTrail id={id} />

              {detail.cleaned_text && (
                <div>
                  <p className="text-xs uppercase tracking-wider text-slate-400 font-bold mb-2">
                    Cleaned text
                  </p>
                  <p className="text-sm text-slate-600 whitespace-pre-wrap leading-relaxed max-h-72 overflow-y-auto p-3 bg-slate-50 rounded-lg border border-slate-100">
                    {detail.cleaned_text}
                  </p>
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

// Provenance chain — "where did this come from": source → filter decisions →
// AI enrichment (model/prompt/confidence) → generated alert outputs.
function AuditTrail({ id }: { id: string }) {
  const [open, setOpen] = useState(false);
  const [audit, setAudit] = useState<ArticleAudit | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (!open || audit || loading) return;
    setLoading(true);
    api.getArticleAudit(id)
      .then(setAudit)
      .catch((e) => setError(e instanceof Error ? e.message : 'Failed to load audit'))
      .finally(() => setLoading(false));
  }, [open, audit, loading, id]);

  const Row = ({ label, value }: { label: string; value: React.ReactNode }) =>
    value == null || value === '' ? null : (
      <div className="flex justify-between gap-3 text-xs py-1 border-b border-slate-50 last:border-0">
        <span className="text-slate-400">{label}</span>
        <span className="text-slate-700 font-medium text-right break-words">{value}</span>
      </div>
    );

  return (
    <div className="border border-slate-200 rounded-lg overflow-hidden">
      <button
        onClick={() => setOpen((v) => !v)}
        className="w-full flex items-center gap-2 px-4 py-2.5 bg-slate-50 hover:bg-slate-100 transition-colors"
      >
        <ShieldCheck className="w-4 h-4 text-pharma-accent" />
        <span className="text-sm font-bold text-slate-700">Audit trail</span>
        <span className="text-[11px] text-slate-400">where did this come from?</span>
        <span className="flex-1" />
        {open ? <ChevronDown className="w-4 h-4 text-slate-400" /> : <ChevronRight className="w-4 h-4 text-slate-400" />}
      </button>

      {open && (
        <div className="p-4">
          {loading && <Spinner />}
          {error && <ErrorBanner message={error} />}
          {audit && (
            <div className="flex flex-col gap-4">
              <div>
                <p className="text-[11px] uppercase tracking-wider text-slate-400 font-bold mb-1">Source</p>
                <Row label="Publisher / source" value={audit.article.source_name || audit.article.publisher} />
                <Row label="Source type" value={audit.article.source_type} />
                <Row label="Published" value={fmtDate(audit.article.published_at)} />
                <Row label="Scraped" value={fmtDate(audit.article.scraped_at)} />
                <Row label="Words" value={audit.article.word_count} />
              </div>

              <div>
                <p className="text-[11px] uppercase tracking-wider text-slate-400 font-bold mb-1">
                  Filter decisions
                </p>
                {audit.filter_log.length === 0 ? (
                  <p className="text-xs text-slate-400">No filter-stage logs recorded.</p>
                ) : (
                  <div className="flex flex-col gap-1.5">
                    {audit.filter_log.map((l, i) => (
                      <div key={i} className="flex items-start gap-2 text-xs">
                        {l.result === 'pass'
                          ? <CheckCircle2 className="w-3.5 h-3.5 text-emerald-500 mt-0.5 shrink-0" />
                          : <XCircle className="w-3.5 h-3.5 text-rose-500 mt-0.5 shrink-0" />}
                        <div className="flex-1">
                          <span className="font-semibold text-slate-700">{(l.stage || 'stage')?.replace(/_/g, ' ')}</span>
                          {l.model_used && <span className="text-slate-400"> · {l.model_used}</span>}
                          {l.reason && <p className="text-slate-500">{l.reason}</p>}
                          {l.matched_keywords.length > 0 && (
                            <p className="text-slate-400">keywords: {l.matched_keywords.join(', ')}</p>
                          )}
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              {audit.analysis && (
                <div>
                  <p className="text-[11px] uppercase tracking-wider text-slate-400 font-bold mb-1">
                    AI enrichment provenance
                  </p>
                  <Row label="Priority" value={audit.analysis.priority} />
                  <Row label="Priority score" value={audit.analysis.priority_score} />
                  <Row label="LLM signal" value={audit.analysis.priority_llm_signal} />
                  <Row label="Event type" value={audit.analysis.event_type} />
                  <Row label="Confidence" value={audit.analysis.confidence_score != null ? `${(audit.analysis.confidence_score * 100).toFixed(0)}%` : null} />
                  <Row label="Model" value={audit.analysis.model_version} />
                  <Row label="Prompt version" value={audit.analysis.prompt_version} />
                  <Row label="Processing" value={audit.analysis.processing_time_ms != null ? `${audit.analysis.processing_time_ms} ms` : null} />
                  <Row label="Enriched" value={fmtDate(audit.analysis.created_at)} />
                </div>
              )}

              <div>
                <p className="text-[11px] uppercase tracking-wider text-slate-400 font-bold mb-1">
                  Generated alerts
                </p>
                {audit.alert_outputs.length === 0 ? (
                  <p className="text-xs text-slate-400">No alerts generated from this article yet.</p>
                ) : (
                  <div className="flex flex-col gap-2">
                    {audit.alert_outputs.map((o, i) => (
                      <div key={i} className="text-xs bg-slate-50 rounded-md p-2 border border-slate-100">
                        <span className="font-semibold text-slate-700">{o.template_label || o.template_id}</span>
                        <div className="text-slate-400">
                          {[o.model_version, o.matched_company, o.tokens_used != null ? `${o.tokens_used} tok` : null, fmtDate(o.created_at)]
                            .filter(Boolean).join(' · ')}
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

function Block({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div>
      <p className="text-xs uppercase tracking-wider text-slate-400 font-bold mb-1">{label}</p>
      <p className="text-sm text-slate-600 leading-relaxed">{children}</p>
    </div>
  );
}
