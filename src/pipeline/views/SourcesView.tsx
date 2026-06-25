// Sources screen — browse, filter, create, edit and force-scrape the source fleet.
import { useCallback, useEffect, useRef, useState } from 'react';
import { Pause, Pencil, Play, Plus, RefreshCw, Zap, X } from 'lucide-react';
import {
  api, CrawlRun, Paginated, ScrapingMethod, Source, SourceCreate,
  SourceDetail, SourceStatus, SourceTypeT, SourceUpdate,
} from '../api';
import {
  EmptyState, ErrorBanner, Pagination, SectionCard, Spinner, StatusBadge,
  Tag, fmtDate,
} from '../components';

const PAGE = 25;

const inputCls =
  'w-full border border-slate-200 rounded-lg px-3 py-2 text-sm text-slate-700 outline-none focus:border-pharma-accent bg-white';

// Process-local cache so the indication registry is fetched once across pickers.
let _feedKeysCache: string[] | null = null;

/** Live indication feed keys from the therapy-area registry (enabled, non-deprecated,
    by position). A newly onboarded indication shows up in the picker with no code change. */
function useFeedKeys(): string[] {
  const [feeds, setFeeds] = useState<string[]>(_feedKeysCache ?? []);
  useEffect(() => {
    if (_feedKeysCache) { setFeeds(_feedKeysCache); return; }
    let alive = true;
    api.listTherapyAreas()
      .then((tas) => {
        const keys = tas
          .filter((t) => t.enabled && t.status !== 'deprecated')
          .sort((a, b) => (a.position ?? 0) - (b.position ?? 0))
          .map((t) => t.key);
        _feedKeysCache = keys;
        if (alive) setFeeds(keys);
      })
      .catch(() => { /* leave empty — the form still saves, just without feeds */ });
    return () => { alive = false; };
  }, []);
  return feeds;
}

/** Toggle-chip multi-select for indication feeds — a source can monitor several. */
function FeedMultiSelect({
  feeds, selected, onChange,
}: {
  feeds: string[];
  selected: string[];
  onChange: (next: string[]) => void;
}) {
  const toggle = (f: string) =>
    onChange(selected.includes(f) ? selected.filter((x) => x !== f) : [...selected, f]);
  return (
    <div className="flex flex-wrap gap-1.5">
      {feeds.map((f) => {
        const on = selected.includes(f);
        return (
          <button
            type="button" key={f} onClick={() => toggle(f)} aria-pressed={on}
            className={`text-xs font-semibold px-2.5 py-1 rounded-full border transition-colors ${
              on
                ? 'bg-pharma-accent text-white border-pharma-accent'
                : 'bg-white text-slate-600 border-slate-200 hover:border-pharma-accent'
            }`}
          >
            {f}
          </button>
        );
      })}
      {feeds.length === 0 && <span className="text-xs text-slate-400">No indications registered</span>}
    </div>
  );
}

// ── SourcesView ─────────────────────────────────────────────────────────────

export function SourcesView() {
  const [data, setData] = useState<Paginated<Source> | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [offset, setOffset] = useState(0);
  const [status, setStatus] = useState<SourceStatus | ''>('');
  const [type, setType] = useState<SourceTypeT | ''>('');
  const [method, setMethod] = useState<ScrapingMethod | ''>('');
  const [selected, setSelected] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);

  // undefined = modal hidden, null = create mode, Source = edit mode
  const [formSource, setFormSource] = useState<Source | null | undefined>(undefined);
  const showForm = formSource !== undefined;

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await api.listSources({
        status: status || undefined,
        source_type: type || undefined,
        scraping_method: method || undefined,
        limit: PAGE,
        offset,
      });
      setData(res);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to load sources');
    } finally {
      setLoading(false);
    }
  }, [status, type, method, offset]);

  useEffect(() => { load(); }, [load]);

  const toggleStatus = async (s: Source) => {
    const next: SourceStatus = s.status === 'active' ? 'paused' : 'active';
    setBusyId(s.id);
    try {
      await api.updateSourceStatus(s.id, next);
      setData((d) =>
        d ? { ...d, items: d.items.map((i) => (i.id === s.id ? { ...i, status: next } : i)) } : d,
      );
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to update source');
    } finally {
      setBusyId(null);
    }
  };

  const handleSaved = () => {
    setFormSource(undefined);
    setSelected(null);
    load();
  };

  return (
    <div className="flex flex-col gap-6">
      <div className="flex items-center justify-between">
        <div>
          <h2 className="text-xl font-bold text-slate-800 tracking-tight">Sources</h2>
          <p className="text-sm text-slate-400">
            {data ? `${data.total.toLocaleString()} sources` : 'Loading…'} · monitored intelligence feeds
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            onClick={() => setFormSource(null)}
            className="flex items-center gap-1.5 px-3 py-2 text-xs font-semibold rounded-lg bg-pharma-accent text-white hover:opacity-90"
          >
            <Plus className="w-3.5 h-3.5" />
            Add Source
          </button>
          <button
            onClick={load}
            className="flex items-center gap-2 px-3 py-2 text-xs font-semibold rounded-lg border border-slate-200 text-slate-600 hover:bg-white"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
            Refresh
          </button>
        </div>
      </div>

      <SectionCard
        title="Source Registry"
        actions={
          <div className="flex flex-wrap gap-2">
            <FilterSelect
              value={status}
              onChange={(v) => { setStatus(v as SourceStatus | ''); setOffset(0); }}
              options={['', 'active', 'paused', 'degraded', 'failed']}
              placeholder="All statuses"
            />
            <FilterSelect
              value={type}
              onChange={(v) => { setType(v as SourceTypeT | ''); setOffset(0); }}
              options={['', 'regulator', 'company', 'news', 'clinical', 'patent', 'investor']}
              placeholder="All types"
            />
            <FilterSelect
              value={method}
              onChange={(v) => { setMethod(v as ScrapingMethod | ''); setOffset(0); }}
              options={['', 'api', 'rss', 'scrapy', 'playwright']}
              placeholder="All methods"
            />
          </div>
        }
      >
        {error && <div className="p-6"><ErrorBanner message={error} /></div>}
        {loading && !data ? (
          <Spinner label="Loading sources…" />
        ) : data && data.items.length === 0 ? (
          <EmptyState title="No sources match these filters" />
        ) : data ? (
          <>
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="text-left text-[11px] uppercase tracking-wider text-slate-400 border-b border-slate-100">
                    <th className="px-6 py-3 font-bold">Name</th>
                    <th className="px-3 py-3 font-bold">Type</th>
                    <th className="px-3 py-3 font-bold">Method</th>
                    <th className="px-3 py-3 font-bold">Trust</th>
                    <th className="px-3 py-3 font-bold">Status</th>
                    <th className="px-3 py-3 font-bold">Last success</th>
                    <th className="px-3 py-3 font-bold"></th>
                  </tr>
                </thead>
                <tbody>
                  {data.items.map((s) => (
                    <tr
                      key={s.id}
                      className="border-b border-slate-50 hover:bg-slate-50/60 cursor-pointer"
                      onClick={() => setSelected(s.id)}
                    >
                      <td className="px-6 py-3">
                        <p className="font-semibold text-slate-700 leading-tight">{s.name}</p>
                        <p className="text-[11px] text-slate-400 truncate max-w-xs">{s.url}</p>
                        {s.feed_keys && s.feed_keys.length > 0 && (
                          <div className="flex flex-wrap gap-1 mt-1">
                            {s.feed_keys.map((f) => (
                              <span key={f} className="text-[10px] font-semibold px-1.5 py-0.5 rounded bg-pharma-accent/10 text-pharma-accent">
                                {f}
                              </span>
                            ))}
                          </div>
                        )}
                      </td>
                      <td className="px-3 py-3"><Tag>{s.source_type}</Tag></td>
                      <td className="px-3 py-3 text-slate-500">{s.scraping_method}</td>
                      <td className="px-3 py-3 font-bold text-slate-600 tabular-nums">{s.trust_score}</td>
                      <td className="px-3 py-3"><StatusBadge value={s.status} /></td>
                      <td className="px-3 py-3 text-xs text-slate-400">{fmtDate(s.last_success_at)}</td>
                      <td className="px-3 py-3">
                        <button
                          disabled={busyId === s.id}
                          onClick={(e) => { e.stopPropagation(); toggleStatus(s); }}
                          className="flex items-center gap-1 px-2 py-1 text-[11px] font-semibold rounded border border-slate-200 text-slate-600 hover:bg-white disabled:opacity-40"
                          title={s.status === 'active' ? 'Pause source' : 'Activate source'}
                        >
                          {s.status === 'active'
                            ? <><Pause className="w-3 h-3" /> Pause</>
                            : <><Play className="w-3 h-3" /> Activate</>}
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <Pagination total={data.total} limit={PAGE} offset={offset} onChange={setOffset} />
          </>
        ) : null}
      </SectionCard>

      {selected && (
        <SourceDetailDrawer
          id={selected}
          onClose={() => setSelected(null)}
          onEdit={(src) => setFormSource(src)}
        />
      )}

      {showForm && (
        <SourceFormModal
          source={formSource ?? null}
          onSaved={handleSaved}
          onCancel={() => setFormSource(undefined)}
        />
      )}
    </div>
  );
}

// ── SourceDetailDrawer ───────────────────────────────────────────────────────

function SourceDetailDrawer({
  id, onClose, onEdit,
}: {
  id: string;
  onClose: () => void;
  onEdit: (src: Source) => void;
}) {
  const [detail, setDetail] = useState<SourceDetail | null>(null);
  const [runs, setRuns] = useState<CrawlRun[]>([]);
  const [error, setError] = useState<string | null>(null);

  type ScrapeState = 'idle' | 'loading' | 'queued' | 'error';
  const [scrapeState, setScrapeState] = useState<ScrapeState>('idle');
  const [scrapeError, setScrapeError] = useState<string | null>(null);
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const loadDetail = useCallback(async () => {
    try {
      const [d, r] = await Promise.all([api.getSource(id), api.sourceCrawlRuns(id)]);
      setDetail(d);
      setRuns(r);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to load source detail');
    }
  }, [id]);

  useEffect(() => {
    loadDetail();
    return () => { if (timerRef.current) clearTimeout(timerRef.current); };
  }, [loadDetail]);

  const handleForceScrape = async () => {
    setScrapeState('loading');
    setScrapeError(null);
    try {
      await api.forceScrape(id);
      setScrapeState('queued');
      // Refresh crawl runs after 5 s — the worker should have started the run by then.
      timerRef.current = setTimeout(async () => {
        try { setRuns(await api.sourceCrawlRuns(id)); } catch { /* ignore */ }
        setScrapeState('idle');
      }, 5000);
    } catch (e) {
      setScrapeError(e instanceof Error ? e.message : 'Scrape failed');
      setScrapeState('error');
    }
  };

  return (
    <div className="fixed inset-0 z-40 flex justify-end bg-slate-900/30" onClick={onClose}>
      <div
        className="w-full max-w-xl h-full bg-white shadow-2xl overflow-y-auto"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="sticky top-0 bg-white border-b border-slate-100 px-6 py-4 flex justify-between items-center">
          <h3 className="font-bold text-slate-800">Source detail</h3>
          <div className="flex items-center gap-2">
            {detail && (
              <button
                onClick={() => onEdit(detail)}
                className="flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold rounded-lg border border-slate-200 text-slate-600 hover:bg-slate-50"
              >
                <Pencil className="w-3.5 h-3.5" />
                Edit
              </button>
            )}
            <button onClick={onClose} className="p-1 text-slate-400 hover:text-slate-700">
              <X className="w-5 h-5" />
            </button>
          </div>
        </div>

        <div className="p-6">
          {error && <ErrorBanner message={error} />}
          {!detail && !error && <Spinner />}
          {detail && (
            <div className="flex flex-col gap-5">
              <div>
                <p className="text-lg font-bold text-slate-800">{detail.name}</p>
                <a
                  href={detail.url} target="_blank" rel="noreferrer"
                  className="text-xs text-pharma-accent break-all hover:underline"
                >
                  {detail.url}
                </a>
              </div>

              <div className="grid grid-cols-2 gap-3 text-sm">
                <DetailField label="Status"><StatusBadge value={detail.status} /></DetailField>
                <DetailField label="Type"><Tag>{detail.source_type}</Tag></DetailField>
                <DetailField label="Method">{detail.scraping_method}</DetailField>
                <DetailField label="Trust score">{detail.trust_score}</DetailField>
                <DetailField label="Crawl frequency">{detail.crawl_frequency_minutes} min</DetailField>
                <DetailField label="Batch group">{detail.crawl_batch_group ?? '—'}</DetailField>
                <DetailField label="Company">{detail.company_mapping ?? '—'}</DetailField>
                <DetailField label="Country">{detail.country ?? '—'}</DetailField>
                <DetailField label="Failures">
                  {detail.failure_count} ({detail.consecutive_failures} in a row)
                </DetailField>
                <DetailField label="Last success">{fmtDate(detail.last_success_at)}</DetailField>
              </div>

              {/* Feeds this source supplies */}
              <div>
                <p className="text-[11px] uppercase tracking-wider text-slate-400 font-bold mb-1.5">
                  Feeds — indications monitored
                </p>
                {detail.feed_keys && detail.feed_keys.length > 0 ? (
                  <div className="flex flex-wrap gap-1.5">
                    {detail.feed_keys.map((f) => <Tag key={f}>{f}</Tag>)}
                  </div>
                ) : (
                  <p className="text-sm text-slate-400">Not assigned to any feed — edit to add.</p>
                )}
              </div>

              {/* Force scrape */}
              <div>
                <p className="text-xs uppercase tracking-wider text-slate-400 font-bold mb-2">
                  Test this source
                </p>
                <div className="flex flex-col gap-1.5">
                  <button
                    onClick={handleForceScrape}
                    disabled={scrapeState === 'loading' || scrapeState === 'queued'}
                    className={`flex items-center gap-2 px-4 py-2 text-sm font-semibold rounded-lg w-fit transition-colors disabled:opacity-50 ${
                      scrapeState === 'queued'
                        ? 'bg-emerald-600 text-white'
                        : 'bg-slate-800 text-white hover:bg-slate-700'
                    }`}
                  >
                    {scrapeState === 'loading' ? (
                      <>
                        <span className="w-3.5 h-3.5 border-2 border-white/40 border-t-white rounded-full animate-spin inline-block" />
                        Queuing…
                      </>
                    ) : scrapeState === 'queued' ? (
                      <><span>✓</span> Queued — check runs in ~30s</>
                    ) : (
                      <><Zap className="w-3.5 h-3.5" /> Scrape Now</>
                    )}
                  </button>
                  {scrapeState === 'error' && scrapeError && (
                    <p className="text-xs text-red-600 font-medium">{scrapeError}</p>
                  )}
                </div>
              </div>

              {/* Crawl runs */}
              <div>
                <p className="text-xs uppercase tracking-wider text-slate-400 font-bold mb-2">
                  Recent crawl runs
                </p>
                {runs.length === 0 ? (
                  <p className="text-sm text-slate-400">No crawl runs recorded yet.</p>
                ) : (
                  <div className="flex flex-col gap-2">
                    {runs.map((r) => (
                      <div
                        key={r.id}
                        className="flex items-center justify-between p-3 bg-slate-50 rounded-lg border border-slate-100"
                      >
                        <div>
                          <StatusBadge value={r.status ?? 'unknown'} />
                          <p className="text-[11px] text-slate-400 mt-1">{fmtDate(r.started_at)}</p>
                        </div>
                        <div className="text-right text-xs text-slate-500">
                          <p>{r.urls_new} new · {r.urls_duplicate} dup</p>
                          {r.error && (
                            <p className="text-red-500 max-w-[200px] truncate">{r.error}</p>
                          )}
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

// ── SourceFormModal ──────────────────────────────────────────────────────────

function SourceFormModal({
  source, onSaved, onCancel,
}: {
  source: Source | null;
  onSaved: () => void;
  onCancel: () => void;
}) {
  const isEdit = source !== null;

  const [form, setForm] = useState({
    name: source?.name ?? '',
    url: source?.url ?? '',
    source_type: (source?.source_type ?? 'news') as SourceTypeT,
    scraping_method: (source?.scraping_method ?? 'rss') as ScrapingMethod,
    trust_score: source?.trust_score ?? 5,
    crawl_frequency_minutes: source?.crawl_frequency_minutes ?? 60,
    crawl_batch_group: source?.crawl_batch_group ?? '',
    country: source?.country ?? '',
    company_mapping: source?.company_mapping ?? '',
    parser_class: source?.parser_class ?? '',
    use_generic_parser: source?.use_generic_parser ?? true,
    notes: source?.notes ?? '',
    status: (source?.status ?? 'active') as SourceStatus,
  });
  const feeds = useFeedKeys();
  const [selectedFeeds, setSelectedFeeds] = useState<string[]>(source?.feed_keys ?? []);
  const [saving, setSaving] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);

  const set = (k: string, v: string | number | boolean) =>
    setForm((f) => ({ ...f, [k]: v }));

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setFormError(null);
    try {
      const body: SourceCreate | SourceUpdate = {
        name: form.name,
        url: form.url,
        source_type: form.source_type,
        scraping_method: form.scraping_method,
        trust_score: Number(form.trust_score),
        crawl_frequency_minutes: Number(form.crawl_frequency_minutes),
        use_generic_parser: form.use_generic_parser,
        status: form.status,
        country: form.country || undefined,
        company_mapping: form.company_mapping || undefined,
        crawl_batch_group: form.crawl_batch_group || undefined,
        parser_class: form.parser_class || undefined,
        notes: form.notes || undefined,
        feed_keys: selectedFeeds,
      };
      if (isEdit) {
        await api.updateSource(source.id, body);
      } else {
        await api.createSource(body as SourceCreate);
      }
      onSaved();
    } catch (e) {
      setFormError(e instanceof Error ? e.message : 'Save failed');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4">
      <div className="bg-white rounded-2xl shadow-2xl w-full max-w-2xl max-h-[90vh] overflow-y-auto">
        <div className="sticky top-0 bg-white border-b border-slate-100 px-6 py-4 flex justify-between items-center rounded-t-2xl">
          <h3 className="font-bold text-slate-800 text-lg">
            {isEdit ? `Edit · ${source.name}` : 'Add New Source'}
          </h3>
          <button onClick={onCancel} className="p-1 text-slate-400 hover:text-slate-700">
            <X className="w-5 h-5" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="p-6 flex flex-col gap-4">
          {formError && <ErrorBanner message={formError} />}

          <FormField label="Name" required>
            <input
              required value={form.name}
              onChange={(e) => set('name', e.target.value)}
              className={inputCls} placeholder="FDA Press Announcements"
            />
          </FormField>

          <FormField label="URL" required>
            <input
              required value={form.url}
              onChange={(e) => set('url', e.target.value)}
              className={inputCls} placeholder="https://..."
            />
          </FormField>

          <FormField label="Feeds — indications this source monitors for">
            <FeedMultiSelect feeds={feeds} selected={selectedFeeds} onChange={setSelectedFeeds} />
            <p className="text-[11px] text-slate-400 mt-1.5">
              Tap to toggle. A source can monitor several indications at once (e.g. MASH + Breast Cancer + AUD, but not ALD).
            </p>
          </FormField>

          <div className="grid grid-cols-2 gap-4">
            <FormField label="Source type" required>
              <select
                required value={form.source_type}
                onChange={(e) => set('source_type', e.target.value)}
                className={inputCls}
              >
                {(['regulator', 'company', 'news', 'clinical', 'patent', 'investor'] as SourceTypeT[]).map((t) => (
                  <option key={t} value={t}>{t}</option>
                ))}
              </select>
            </FormField>

            <FormField label="Scraping method" required>
              <select
                required value={form.scraping_method}
                onChange={(e) => set('scraping_method', e.target.value)}
                className={inputCls}
              >
                {(['rss', 'api', 'scrapy'] as ScrapingMethod[]).map((m) => (
                  <option key={m} value={m}>{m}</option>
                ))}
              </select>
            </FormField>
          </div>

          <div className="grid grid-cols-2 gap-4">
            <FormField label="Trust score (1–10)" required>
              <input
                required type="number" min={1} max={10}
                value={form.trust_score}
                onChange={(e) => set('trust_score', e.target.value)}
                className={inputCls}
              />
            </FormField>

            <FormField label="Crawl frequency (min)">
              <input
                type="number" min={1}
                value={form.crawl_frequency_minutes}
                onChange={(e) => set('crawl_frequency_minutes', e.target.value)}
                className={inputCls}
              />
            </FormField>
          </div>

          <div className="grid grid-cols-2 gap-4">
            <FormField label="Batch group">
              <input
                value={form.crawl_batch_group}
                onChange={(e) => set('crawl_batch_group', e.target.value)}
                className={inputCls} placeholder="trade_press"
              />
            </FormField>

            <FormField label="Country code">
              <input
                value={form.country}
                onChange={(e) => set('country', e.target.value)}
                className={inputCls} placeholder="US" maxLength={10}
              />
            </FormField>
          </div>

          <div className="grid grid-cols-2 gap-4">
            <FormField label="Company mapping">
              <input
                value={form.company_mapping}
                onChange={(e) => set('company_mapping', e.target.value)}
                className={inputCls} placeholder="Novo Nordisk"
              />
            </FormField>

            <FormField label="Parser class">
              <input
                value={form.parser_class}
                onChange={(e) => set('parser_class', e.target.value)}
                className={inputCls} placeholder="FDAParser"
              />
            </FormField>
          </div>

          <div className="flex items-center gap-3">
            <input
              type="checkbox" id="use_generic_parser"
              checked={form.use_generic_parser}
              onChange={(e) => set('use_generic_parser', e.target.checked)}
              className="w-4 h-4 accent-pharma-accent"
            />
            <label htmlFor="use_generic_parser" className="text-sm text-slate-700">
              Use generic parser (trafilatura) — uncheck only if a bespoke parser class is set
            </label>
          </div>

          <FormField label="Status">
            <select
              value={form.status}
              onChange={(e) => set('status', e.target.value)}
              className={inputCls}
            >
              {(['active', 'paused', 'degraded', 'failed'] as SourceStatus[]).map((s) => (
                <option key={s} value={s}>{s}</option>
              ))}
            </select>
          </FormField>

          <FormField label="Notes">
            <textarea
              value={form.notes}
              onChange={(e) => set('notes', e.target.value)}
              rows={3} className={inputCls}
              placeholder="Any notes about this source…"
            />
          </FormField>

          <div className="flex gap-3 pt-2">
            <button
              type="submit" disabled={saving}
              className="flex-1 py-2.5 text-sm font-bold rounded-xl bg-pharma-accent text-white hover:opacity-90 disabled:opacity-40"
            >
              {saving ? 'Saving…' : isEdit ? 'Save changes' : 'Add source'}
            </button>
            <button
              type="button" onClick={onCancel}
              className="px-6 py-2.5 text-sm font-semibold rounded-xl border border-slate-200 text-slate-600 hover:bg-slate-50"
            >
              Cancel
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}

// ── Small helpers ────────────────────────────────────────────────────────────

function FilterSelect({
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
        <option key={o} value={o}>{o === '' ? placeholder : o}</option>
      ))}
    </select>
  );
}

function FormField({
  label, required, children,
}: {
  label: string;
  required?: boolean;
  children: React.ReactNode;
}) {
  return (
    <div className="flex flex-col gap-1">
      <label className="text-xs font-bold uppercase tracking-wider text-slate-400">
        {label}
        {required && <span className="text-red-500 ml-0.5">*</span>}
      </label>
      {children}
    </div>
  );
}

function DetailField({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-col">
      <span className="text-[11px] uppercase tracking-wider text-slate-400 font-bold">{label}</span>
      <span className="text-slate-700 font-medium mt-0.5">{children}</span>
    </div>
  );
}
