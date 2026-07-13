// Article detail — master/detail: feed list rail on the left, full analysis right.
import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react';
import {
  ChevronsLeft, ChevronsRight, Sparkles, ThumbsUp, ThumbsDown,
  ExternalLink, EyeOff, FileDown, Wand2, X, BookOpen,
  Copy, Layers, ArrowLeft,
} from 'lucide-react';
import {
  newsApi,
  type AlertTemplatesList, type AlertSkill, type ArticleAlert,
  type ArticleDetail, type FeedNewsItem, type FeedNewsList, type ArticleCommentItem,
} from './api';
import {
  Loading, ErrorState, PriorityPill, CategoryTag, Chip,
  prettyEvent, fmtDate, fmtDateLong, toStringList,
} from './components';
import { useScrollToTop, ScrollToTopButton } from './ScrollToTop';
import { exportToDocx } from '../services/docxExport';
import { TrialChangeFieldRow, ChangeProvenance } from './TrialChangeDiff';

export function ArticlePage({
  indication, articleId, onOpenArticle, onOpenFeed, onHome,
}: {
  indication: string;
  articleId: string;
  onOpenArticle: (indication: string, articleId: string) => void;
  onOpenFeed: (indication: string) => void;
  onHome: () => void;
}) {
  const [feed, setFeed] = useState<FeedNewsList | null>(null);
  const [article, setArticle] = useState<ArticleDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [railOpen, setRailOpen] = useState(true);
  const [marked, setMarked] = useState(false);
  const [markError, setMarkError] = useState<string | null>(null);
  const [helpful, setHelpful] = useState<'up' | 'down' | null>(null);
  const [loadingFull, setLoadingFull] = useState(false);
  // Article ids we've already attempted an on-demand full-text fetch for.
  const fulltextTried = useRef<Set<string>>(new Set());
  // Back-to-top FAB — the article body scrolls inside <main>, not the window.
  const { ref: scrollRef, visible: showTop, scrollToTop } = useScrollToTop();

  // Feed list for the rail — loaded once per indication.
  useEffect(() => {
    let active = true;
    newsApi.feed(indication, { limit: 100 })
      .then((d) => active && setFeed(d))
      .catch(() => { /* rail is non-critical */ });
    return () => { active = false; };
  }, [indication]);

  // Article detail — reloads whenever the selected article changes.
  useEffect(() => {
    let active = true;
    // Jump back to the top when switching articles via the rail, so a new
    // article never opens mid-scroll at the previous one's position.
    scrollRef.current?.scrollTo({ top: 0 });
    setLoading(true);
    setError(null);
    setMarked(false);
    setMarkError(null);
    setHelpful(null);
    newsApi.getArticle(articleId)
      .then((d) => active && setArticle(d))
      .catch((e) => active && setError(e.message))
      .finally(() => active && setLoading(false));
    return () => { active = false; };
  }, [articleId]);

  // Auto-load the WHOLE original article when only the RSS snippet is stored.
  // One stealth fetch per view (never a burst), so it's safe from IP blocks.
  useEffect(() => {
    if (!article) return;
    const id = article.id;
    const isSnippet = (article.word_count ?? 0) < 120;
    if (!isSnippet || fulltextTried.current.has(id)) return;
    fulltextTried.current.add(id);
    let active = true;
    setLoadingFull(true);
    newsApi.fetchArticleFulltext(id)
      .then((d) => { if (active) setArticle(d); })
      .catch(() => { /* keep the snippet — the source link still works */ })
      .finally(() => { if (active) setLoadingFull(false); });
    return () => { active = false; };
  }, [article]);

  return (
    <div className="flex h-[calc(100vh-57px)] overflow-hidden">
      {/* ── Left rail ─────────────────────────────────────────────────── */}
      {railOpen ? (
        <aside className="w-80 shrink-0 border-r border-slate-200 bg-white flex flex-col">
          <div className="flex items-center justify-between gap-2 px-4 py-3 border-b border-slate-100">
            <button
              onClick={() => onOpenFeed(indication)}
              className="text-[13px] font-bold text-brand-dark truncate hover:text-brand text-left"
            >
              {feed?.label ?? indication}
            </button>
            <button
              onClick={() => setRailOpen(false)}
              className="shrink-0 text-slate-400 hover:text-slate-600"
              title="Collapse"
            >
              <ChevronsLeft className="w-4 h-4" />
            </button>
          </div>
          <div className="flex-1 overflow-y-auto">
            {feed?.items.map((it) => (
              <RailRow
                key={it.article_id}
                item={it}
                active={it.article_id === articleId}
                onClick={() => onOpenArticle(indication, it.article_id)}
              />
            ))}
          </div>
        </aside>
      ) : (
        <button
          onClick={() => setRailOpen(true)}
          className="w-9 shrink-0 border-r border-slate-200 bg-white flex items-start justify-center pt-4 text-slate-400 hover:text-brand"
          title="Show feed"
        >
          <ChevronsRight className="w-4 h-4" />
        </button>
      )}

      {/* ── Detail ────────────────────────────────────────────────────── */}
      <main ref={scrollRef} className="flex-1 overflow-y-auto">
        <div className="max-w-4xl mx-auto px-8 py-7">
          {loading && <Loading label="Loading article…" />}
          {error && <ErrorState message={error} />}
          {article && !loading && (
            <ArticleBody
              article={article}
              indication={indication}
              feedLabel={feed?.label ?? indication}
              loadingFull={loadingFull}
              marked={marked}
              markError={markError}
              helpful={helpful}
              onMark={async () => {
                setMarked(true);
                setMarkError(null);
                try {
                  await newsApi.markIrrelevant(articleId);
                  // Removed: status is now filtered_out, so the feed reloads
                  // without this article — clear confirmation it's gone.
                  onOpenFeed(indication);
                } catch (e) {
                  setMarked(false);
                  setMarkError(
                    e instanceof Error ? e.message : 'Could not remove the article',
                  );
                }
              }}
              onHelpful={setHelpful}
              onHome={onHome}
              onOpenFeed={onOpenFeed}
              onOpenArticle={onOpenArticle}
            />
          )}
          {article && !loading && <ArticleComments articleId={article.id} />}
        </div>
      </main>
      <ScrollToTopButton visible={showTop} onClick={scrollToTop} />
    </div>
  );
}

// ── Comments / notes (D58) ────────────────────────────────────────────────────
function ArticleComments({ articleId }: { articleId: string }) {
  const [items, setItems] = useState<ArticleCommentItem[]>([]);
  const [body, setBody] = useState('');
  const [posting, setPosting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try { setItems(await newsApi.listComments(articleId)); }
    catch { /* ignore */ }
  }, [articleId]);
  useEffect(() => { void load(); }, [load]);

  const post = async () => {
    const text = body.trim();
    if (!text) return;
    setPosting(true);
    setError(null);
    try {
      const c = await newsApi.addComment(articleId, text);
      setItems((xs) => [...xs, c]);
      setBody('');
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setPosting(false);
    }
  };

  return (
    <div className="mt-8 border-t border-slate-200 pt-6">
      <h2 className="text-sm font-bold text-slate-800 mb-3">
        Comments {items.length > 0 && <span className="text-slate-400 font-normal">({items.length})</span>}
      </h2>

      <div className="space-y-3 mb-4">
        {items.length === 0 ? (
          <p className="text-sm text-slate-400">No comments yet — add a note for your team.</p>
        ) : items.map((c) => (
          <div key={c.id} className="bg-slate-50 border border-slate-200 rounded-lg px-3 py-2">
            <div className="flex items-center gap-2 mb-0.5">
              <span className="text-xs font-bold text-slate-700">{c.author_name || 'Someone'}</span>
              {c.is_mine && <span className="text-[9px] uppercase font-bold text-brand bg-brand/10 px-1 py-0.5 rounded">you</span>}
              <span className="text-[11px] text-slate-400">{c.created_at ? new Date(c.created_at).toLocaleString() : ''}</span>
            </div>
            <p className="text-sm text-slate-700 whitespace-pre-wrap">{c.body}</p>
          </div>
        ))}
      </div>

      {error && <div className="text-xs text-red-600 bg-red-50 border border-red-200 rounded-md px-3 py-2 mb-2">{error}</div>}
      <div className="flex items-start gap-2">
        <textarea
          value={body}
          onChange={(e) => setBody(e.target.value)}
          placeholder="Add a comment or @mention a teammate…"
          rows={2}
          className="flex-1 bg-white border border-slate-200 rounded-md px-3 py-2 text-sm outline-none focus:ring-2 focus:ring-brand-100 resize-y"
        />
        <button onClick={() => void post()} disabled={posting || !body.trim()}
          className="px-3 py-2 rounded-md text-sm font-bold bg-brand text-white hover:bg-brand-dark disabled:opacity-50">
          {posting ? 'Posting…' : 'Comment'}
        </button>
      </div>
    </div>
  );
}

function RailRow({
  item, active, onClick,
}: { item: FeedNewsItem; active: boolean; onClick: () => void }) {
  return (
    <button
      onClick={onClick}
      className={`w-full text-left px-4 py-3 border-b border-slate-100 transition-colors ${
        active ? 'bg-brand-50 border-l-2 border-l-brand' : 'hover:bg-slate-50 border-l-2 border-l-transparent'
      }`}
    >
      <p className={`text-[13px] font-semibold leading-snug line-clamp-2 ${
        active ? 'text-brand' : 'text-slate-700'
      }`}>
        {item.headline || item.title}
      </p>
      <div className="flex items-center gap-1.5 mt-1.5">
        <span className="text-[11px] text-slate-400">
          {fmtDate(item.published_at ?? item.scraped_at)}
        </span>
        <PriorityPill priority={item.priority} isAlert={item.is_alert} />
      </div>
    </button>
  );
}

function ArticleBody({
  article, feedLabel, indication, loadingFull, marked, markError, helpful, onMark,
  onHelpful, onHome, onOpenFeed, onOpenArticle,
}: {
  article: ArticleDetail;
  feedLabel: string;
  indication: string;
  loadingFull: boolean;
  marked: boolean;
  markError: string | null;
  helpful: 'up' | 'down' | null;
  onMark: () => void;
  onHelpful: (v: 'up' | 'down') => void;
  onHome: () => void;
  onOpenFeed: (indication: string) => void;
  onOpenArticle: (indication: string, articleId: string) => void;
}) {
  const a = article.ai_analysis;
  // Two-step confirm: removing the article navigates away, so a single
  // misclick shouldn't do it.
  const [confirming, setConfirming] = useState(false);
  const title = a?.headline || article.title;
  const assets = [...toStringList(a?.products), ...toStringList(a?.molecules)];
  const others = [...toStringList(a?.affected_assets), ...toStringList(a?.geography)];
  const indProv = indicationProvenance(a?.indication_source, a?.indication_confidence);

  return (
    <>
      {/* Breadcrumb — sticky so News (home) and the feed stay one click away
          while reading a long article. */}
      <div className="sticky top-0 z-20 -mx-8 px-8 py-3 mb-4 bg-pharma-bg/90 backdrop-blur-sm border-b border-slate-100 flex items-center gap-1.5 text-[13px] flex-wrap">
        <button
          onClick={() => onOpenFeed(indication)}
          title="Back to feed"
          className="flex items-center gap-1 text-slate-500 font-medium hover:text-brand transition-colors"
        >
          <ArrowLeft className="w-3.5 h-3.5" />
          Back
        </button>
        <span className="w-px h-3.5 bg-slate-200" />
        <button onClick={onHome} className="text-brand font-medium hover:underline">News</button>
        <span className="text-slate-300">›</span>
        <button onClick={() => onOpenFeed(indication)} className="text-brand font-medium hover:underline">
          {feedLabel}
        </button>
        <span className="text-slate-300">›</span>
        <span className="text-slate-500 truncate max-w-xs">{title}</span>
      </div>

      {/* Duplicate-of banner — this article is a semantic duplicate of another. */}
      {article.primary && (
        <button
          onClick={() => onOpenArticle(indication, article.primary!.article_id)}
          className="w-full text-left mb-4 flex items-start gap-2 px-3 py-2.5 rounded-lg bg-amber-50 border border-amber-200 hover:border-amber-300 transition-colors"
        >
          <Copy className="w-4 h-4 text-amber-600 shrink-0 mt-0.5" />
          <span className="text-[13px] text-amber-800">
            This is a duplicate report. Primary story:{' '}
            <span className="font-semibold underline">{article.primary.title}</span>
          </span>
        </button>
      )}

      {/* Date + mark irrelevant — prefers the publisher's posted date so
          older items don't look "today's news." Falls back to the fetch
          timestamp when the RSS entry omits a date. Marking removes the
          article from the feed (soft — status becomes filtered_out). */}
      <div className="flex items-start justify-between gap-4">
        <span className="text-[13px] text-slate-400">
          {fmtDateLong(article.published_at ?? article.scraped_at)}
        </span>
        <div className="flex flex-col items-end gap-1">
          {confirming ? (
            <div className="flex items-center gap-2">
              <span className="text-[12px] text-slate-500">Remove from this feed?</span>
              <button
                onClick={onMark}
                disabled={marked}
                className="flex items-center gap-1.5 px-2.5 py-1.5 text-[12px] font-semibold rounded-lg border border-red-300 text-red-600 hover:bg-red-50 disabled:opacity-50"
              >
                <EyeOff className="w-3.5 h-3.5" />
                {marked ? 'Removing…' : 'Remove'}
              </button>
              <button
                onClick={() => setConfirming(false)}
                disabled={marked}
                className="px-2.5 py-1.5 text-[12px] font-semibold rounded-lg border border-slate-200 text-slate-500 hover:bg-slate-50 disabled:opacity-50"
              >
                Cancel
              </button>
            </div>
          ) : (
            <button
              onClick={() => setConfirming(true)}
              className="flex items-center gap-1.5 px-2.5 py-1.5 text-[12px] font-semibold rounded-lg border border-slate-200 text-slate-500 hover:border-red-300 hover:text-red-600 transition-colors"
            >
              <EyeOff className="w-3.5 h-3.5" />
              Mark Irrelevant
            </button>
          )}
          {markError && (
            <span className="text-[12px] text-red-600">{markError}</span>
          )}
        </div>
      </div>

      {/* Title */}
      <h1 className="text-[26px] leading-tight font-extrabold text-brand-dark tracking-tight mt-1">
        {title}
      </h1>

      {/* Source + pills */}
      <div className="flex items-center gap-2 mt-3 flex-wrap">
        {article.url && (
          <a
            href={article.url} target="_blank" rel="noreferrer"
            className="inline-flex items-center gap-1 text-[13px] text-brand font-medium hover:underline"
          >
            Posted on {article.source_id ? 'source' : 'web'}
            <ExternalLink className="w-3 h-3" />
          </a>
        )}
        <CategoryTag>{prettyEvent(a?.event_type)}</CategoryTag>
        <PriorityPill priority={a?.priority} isAlert={false} />
      </div>

      {/* Entity cards */}
      <div className="grid grid-cols-2 md:grid-cols-3 gap-3 mt-5">
        <EntityCard
          label="Indications"
          values={toStringList(a?.indications)}
          chipTitle={indProv.title}
          chipFlagged={indProv.flagged}
        />
        <EntityCard label="Assets" values={assets} />
        <EntityCard label="Companies" values={toStringList(a?.companies)} />
        <EntityCard label="Trial Phase" values={a?.trial_phase ? [a.trial_phase] : []} />
        <EntityCard label="Trial IDs" values={toStringList(a?.trial_ids)} />
        <EntityCard label="Others" values={others} />
      </div>

      {/* CT.gov version-to-version change — the EXACT field-level diff for this
          trial update, shown right here on the item (status flips, date moves,
          enrollment, locations…). */}
      {article.trial_change && article.trial_change.changes.length > 0 && (
        <div className="mt-6 rounded-xl border border-indigo-100 bg-indigo-50/40 p-5">
          <div className="flex items-center gap-2 mb-3">
            <span className="text-[13px] font-bold text-brand-dark">What changed on ClinicalTrials.gov</span>
          </div>
          <div className="space-y-2.5">
            {article.trial_change.changes.map((c, i) => (
              <TrialChangeFieldRow key={i} c={c} showSoWhat />
            ))}
          </div>
          <ChangeProvenance
            versionFrom={article.trial_change.version_from}
            versionTo={article.trial_change.version_to}
            versionFromDate={article.trial_change.version_from_date}
            versionToDate={article.trial_change.version_to_date}
            className="text-[11px] text-slate-400 mt-3 pt-2 border-t border-indigo-100"
          />
        </div>
      )}

      {/* AI summary */}
      {a?.summary && (
        <div className="mt-6 rounded-xl bg-brand-50 border border-brand-100 p-5">
          <div className="flex items-center gap-2 mb-2">
            <Sparkles className="w-4 h-4 text-brand" />
            <span className="text-[13px] font-bold text-brand-dark">AI Summary</span>
          </div>
          <p className="text-[14px] text-slate-700 leading-relaxed">{a.summary}</p>
          <div className="flex items-center gap-2 mt-3 pt-3 border-t border-brand-100">
            <span className="text-[12px] text-slate-500">Was this helpful?</span>
            <button
              onClick={() => onHelpful('up')}
              className={`p-1 rounded ${helpful === 'up' ? 'text-brand' : 'text-slate-400 hover:text-brand'}`}
            >
              <ThumbsUp className="w-3.5 h-3.5" />
            </button>
            <button
              onClick={() => onHelpful('down')}
              className={`p-1 rounded ${helpful === 'down' ? 'text-red-500' : 'text-slate-400 hover:text-red-500'}`}
            >
              <ThumbsDown className="w-3.5 h-3.5" />
            </button>
          </div>
        </div>
      )}

      {/* Clustered duplicates — the same story reported by other outlets. */}
      {article.duplicates.length > 0 && (
        <Section
          title={`Also reported by ${article.duplicates.length} other source${
            article.duplicates.length === 1 ? '' : 's'
          }`}
        >
          <div className="space-y-2.5">
            {article.duplicates.map((d) => (
              <div key={d.article_id} className="flex items-start gap-2">
                <Layers className="w-3.5 h-3.5 text-slate-300 shrink-0 mt-1" />
                <div>
                  <a
                    href={d.url}
                    target="_blank"
                    rel="noreferrer"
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
              </div>
            ))}
          </div>
        </Section>
      )}

      {/* Run a closed-corpus CI skill → branded .docx, persisted on the article. */}
      <AlertControls articleId={article.id} />

      {/* Original article — auto-fetches the whole body when only a snippet
          is stored. The fetch is stealthy + on-demand (one per view). */}
      <Section title="Original Article">
        {loadingFull ? (
          <p className="text-[13px] text-slate-400 italic flex items-center gap-2">
            <Sparkles className="w-3.5 h-3.5 animate-pulse" />
            Fetching the full original article…
          </p>
        ) : article.cleaned_text ? (
          <>
            <p className="text-[13px] text-slate-600 leading-relaxed whitespace-pre-wrap">
              {article.cleaned_text}
            </p>
            {(article.word_count ?? 0) < 120 ? (
              <p className="text-[11px] text-amber-600 mt-3">
                Only a preview was available — the publisher blocked or paywalled
                the full text.{' '}
                {article.url && (
                  <a href={article.url} target="_blank" rel="noreferrer" className="underline hover:text-amber-700">
                    Read the full article at the source
                  </a>
                )}
                .
              </p>
            ) : (
              <p className="text-[11px] text-slate-400 mt-3">{article.word_count} words captured</p>
            )}
          </>
        ) : (
          <p className="text-[13px] text-slate-400 italic">No article text available.</p>
        )}
      </Section>
    </>
  );
}

/** Tooltip text + low-trust flag for indication provenance (P056-S012).
    Legacy payloads (no indication_source) get neither; 'manual' assignments
    are trusted and shown unflagged. Confidence arrives on a 0–1 scale
    (same convention as confidence_score) but values > 1 are treated as
    already-percent, defensively. */
function indicationProvenance(
  source: string | null | undefined,
  confidence: number | null | undefined,
): { title?: string; flagged: boolean } {
  if (source !== 'feed_prior' && source !== 'content') return { flagged: false };
  const conf = confidence == null
    ? ''
    : ` · confidence ${Math.round(confidence <= 1 ? confidence * 100 : confidence)}%`;
  return source === 'feed_prior'
    ? { title: `from feed routing (unverified)${conf}`, flagged: true }
    : { title: `from article content${conf}`, flagged: false };
}

function EntityCard({
  label, values, chipTitle, chipFlagged,
}: { label: string; values: string[]; chipTitle?: string; chipFlagged?: boolean }) {
  return (
    <div className="rounded-lg border border-slate-200 bg-white px-3 py-2.5">
      <p className="text-[11px] uppercase tracking-wide text-slate-400 font-semibold mb-1.5">
        {label}
      </p>
      {values.length === 0 ? (
        <span className="text-[13px] text-slate-300">—</span>
      ) : (
        <div className="flex flex-wrap gap-1">
          {values.slice(0, 6).map((v, i) => (
            <Chip key={i} title={chipTitle} flagged={chipFlagged}>{v}</Chip>
          ))}
        </div>
      )}
    </div>
  );
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="mt-6">
      <h2 className="text-[13px] font-bold text-brand-dark uppercase tracking-wide mb-2">
        {title}
      </h2>
      {children}
    </div>
  );
}

function AlertControls({
  articleId,
}: { articleId: string }) {
  // Templates are still loaded for the output modal's "Humanize as" options.
  const [templates, setTemplates] = useState<AlertTemplatesList | null>(null);
  // The skills this ARTICLE may run — scoped by the server (see below), not here.
  const [offered, setOffered] = useState<AlertSkill[]>([]);
  const [alert, setAlert] = useState<ArticleAlert | null>(null);
  const [generating, setGenerating] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [modalOpen, setModalOpen] = useState(false);
  // The skill chosen for the "Run Skill" (branded .docx pipeline).
  const [chosenSkill, setChosenSkill] = useState<string>('');

  // Load the template catalogue + this article's skills + any saved alert.
  //
  // The skill list is fetched PER ARTICLE and already scoped: an indication with its
  // own house alert family (breast cancer → the Stemline alerts) is served only by
  // that family, never by the category-generic MASH ones. Scoping it here in the
  // browser instead would need the article's indications, which are blank until it is
  // enriched — and the empty case fell back to showing every MASH skill. The server
  // resolves the indication from the feed membership too, so it always knows.
  useEffect(() => {
    let active = true;
    newsApi.alertTemplates()
      .then((t) => active && setTemplates(t))
      .catch(() => { /* leave templates null; the output modal's humanize list just stays empty */ });
    newsApi.articleAlertSkills(articleId)
      .then((s) => active && setOffered(s))
      .catch(() => { /* no skills for this article — the skill row stays hidden */ });
    newsApi.getArticleAlert(articleId)
      .then((a) => active && setAlert(a))
      .catch(() => { /* no alert yet — fine */ });
    return () => { active = false; };
  }, [articleId]);

  // Default to the first skill this article actually offers (and re-home the
  // selection if the offered set changes out from under it).
  useEffect(() => {
    if (offered.length && !offered.some((s) => s.id === chosenSkill)) {
      setChosenSkill(offered[0].id);
    }
  }, [offered, chosenSkill]);

  const runSkill = useCallback(async () => {
    if (!chosenSkill) return;
    setError(null);
    setGenerating(true);
    try {
      const next = await newsApi.triggerArticleAlertSkill(articleId, chosenSkill);
      setAlert(next);
      setModalOpen(true);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setGenerating(false);
    }
  }, [articleId, chosenSkill]);

  return (
    <div className="mt-6 p-4 rounded-xl border border-brand-100 bg-white">
      {/* Skill row — runs a Claude-style skill to render the branded .docx. */}
      {offered.length > 0 && (
        <div className="flex items-center justify-between gap-3 flex-wrap">
          <div className="flex items-center gap-2">
            <Layers className="w-4 h-4 text-brand" />
            <span className="text-[13px] font-bold text-brand-dark">Run CI Skill</span>
            <span className="text-[12px] text-slate-500">
              closed-corpus, branded .docx —
            </span>
            <select
              value={chosenSkill}
              onChange={(e) => setChosenSkill(e.target.value)}
              className="text-[12px] font-semibold border border-slate-200 rounded-md px-2 py-1 bg-white outline-none focus:border-brand"
            >
              {offered.map((s) => (
                <option key={s.id} value={s.id}>{s.label}</option>
              ))}
            </select>
          </div>
          <div className="flex items-center gap-2 shrink-0">
            {alert?.has_docx && (
              <a
                href={newsApi.articleAlertDocxUrl(articleId)}
                className="flex items-center gap-1.5 px-3 py-2 text-[13px] font-semibold rounded-lg border border-brand-200 text-brand hover:bg-brand-50"
              >
                <FileDown className="w-3.5 h-3.5" />
                Download .docx
              </a>
            )}
            <button
              onClick={runSkill}
              disabled={generating || !chosenSkill}
              className="flex items-center gap-1.5 px-3 py-2 text-[13px] font-bold rounded-lg bg-brand-dark text-white hover:opacity-90 disabled:opacity-50"
            >
              <Sparkles className="w-3.5 h-3.5" />
              {generating ? 'Running…' : 'Run Skill'}
            </button>
          </div>
        </div>
      )}

      {error && (
        <p className="mt-2 text-[12px] text-red-600">{error}</p>
      )}
      {alert && (
        <p className="mt-2 text-[12px] text-slate-500">
          Last generated with <span className="font-semibold text-slate-700">{alert.template_label ?? alert.template_id}</span>
          {alert.humanization_label && (
            <> · humanized as <span className="font-semibold text-slate-700">{alert.humanization_label}</span></>
          )}
          {alert.updated_at && <> · {fmtDate(alert.updated_at)}</>}
        </p>
      )}
      {alert?.matched_company && (
        <div className="mt-1 flex items-center gap-1.5 text-[12px] text-brand">
          <BookOpen className="w-3 h-3 shrink-0" />
          Background intel matched:
          <span className="font-semibold">{alert.matched_company}</span>
        </div>
      )}
      {modalOpen && alert && (
        <AlertOutputModal
          articleId={articleId}
          alert={alert}
          templates={templates}
          onUpdate={setAlert}
          onClose={() => setModalOpen(false)}
        />
      )}
    </div>
  );
}

function AlertOutputModal({
  articleId, alert, templates, onUpdate, onClose,
}: {
  articleId: string;
  alert: ArticleAlert;
  templates: AlertTemplatesList | null;
  onUpdate: (a: ArticleAlert) => void;
  onClose: () => void;
}) {
  const [humanizing, setHumanizing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const firstHumanId = templates?.humanizations[0]?.id ?? '';
  const [chosen, setChosen] = useState<string>(
    alert.humanization_id ?? firstHumanId,
  );
  // Keep the dropdown in sync when the templates list arrives async.
  useEffect(() => {
    if (!chosen && firstHumanId) setChosen(firstHumanId);
  }, [chosen, firstHumanId]);

  const runHumanize = useCallback(async () => {
    if (!chosen) return;
    setError(null);
    setHumanizing(true);
    try {
      const next = await newsApi.humanizeArticleAlert(articleId, chosen);
      onUpdate(next);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setHumanizing(false);
    }
  }, [articleId, chosen, onUpdate]);

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4">
      <div className="bg-white rounded-xl shadow-2xl w-full max-w-3xl max-h-[85vh] flex flex-col">
        <div className="flex items-center justify-between px-5 py-3 border-b border-slate-200">
          <div className="flex items-center gap-2">
            <Sparkles className="w-4 h-4 text-brand" />
            <h3 className="text-[14px] font-bold text-brand-dark">
              Generated Alert
            </h3>
            <span className="text-[12px] text-slate-500">·</span>
            <span className="text-[12px] font-semibold text-slate-600">
              {alert.template_label ?? alert.template_id}
            </span>
            {alert.humanization_label && (
              <>
                <span className="text-[12px] text-slate-500">·</span>
                <span className="text-[12px] font-semibold text-brand">
                  {alert.humanization_label}
                </span>
              </>
            )}
          </div>
          <button
            onClick={onClose}
            className="text-slate-400 hover:text-slate-600"
            aria-label="Close"
          >
            <X className="w-4 h-4" />
          </button>
        </div>
        <div className="flex-1 overflow-y-auto px-5 py-4">
          <pre className="text-[13px] text-slate-700 leading-relaxed whitespace-pre-wrap font-sans">
            {alert.content}
          </pre>
        </div>
        <div className="border-t border-slate-200 px-5 py-3 flex items-center justify-between gap-3 flex-wrap">
          <div className="flex items-center gap-3 flex-wrap">
            {/* Export to Docs — uses the same MASH CI Alert Word layout the
                Analysis side already ships (src/services/docxExport.ts). */}
            <button
              onClick={() => exportToDocx(
                alert.content,
                alert.humanization_label
                  ?? alert.template_label
                  ?? alert.template_id,
              )}
              disabled={!alert.content}
              className="flex items-center gap-1.5 px-3 py-2 text-[13px] font-semibold rounded-lg border border-slate-200 text-slate-600 hover:bg-slate-50 disabled:opacity-50"
            >
              <FileDown className="w-3.5 h-3.5" />
              Export to Docs
            </button>
            <div className="flex items-center gap-2 text-[12px] text-slate-500">
              <Wand2 className="w-3.5 h-3.5 text-brand" />
              Humanize as
              <select
                value={chosen}
                onChange={(e) => setChosen(e.target.value)}
                className="text-[12px] font-semibold border border-slate-200 rounded-md px-2 py-1 bg-white outline-none focus:border-brand"
              >
                {(templates?.humanizations ?? []).map((t) => (
                  <option key={t.id} value={t.id}>{t.label}</option>
                ))}
                {!templates && <option value="">Loading…</option>}
              </select>
            </div>
          </div>
          <div className="flex items-center gap-2">
            {error && <span className="text-[12px] text-red-600">{error}</span>}
            <button
              onClick={runHumanize}
              disabled={humanizing || !chosen}
              className="flex items-center gap-1.5 px-3 py-2 text-[13px] font-bold rounded-lg bg-brand text-white hover:bg-brand-hover disabled:opacity-50"
            >
              <Wand2 className="w-3.5 h-3.5" />
              {humanizing ? 'Humanizing…' : 'Humanize'}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
