// CI Scientists Live — review & ship (DOCS 10 ReviewPage / 05 §4). The human review
// loop: read the full structured artifact, VERIFY it against the transcript, edit it,
// regenerate any stage, preview exactly what ships, finalize, then ship to the feed.
//
// Design note: this screen's job is verification, not data entry. Everything the model
// extracted carries provenance — a timestamp and the verbatim quote it came from — and
// every extracted fact links back into the transcript, so an analyst can check a number
// in one click instead of trusting it. Tabs: Summary | Q&A | Metrics | Sections |
// Slides | Transcript | Preview.
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  ArrowLeft, Save, CheckCircle2, Send, Star, EyeOff, Eye, RotateCw, Trash2, Download,
  Quote, Search, Plus, AlertTriangle,
} from 'lucide-react';
import { useAuth } from '../auth/AuthContext';
import { Button, StatusPill, EmptyState, ErrorState, Loading, Tabs, type TabItem, type Tone } from '../components/ui';
import {
  liveApi, EVENT_TYPE_LABEL, STATUS_STYLE,
  type LiveConfig, type ArtifactFull, type QAPair, type Metric, type RegenStep, type ShipResult,
  type EventStatus,
} from './api';
import { ShipDialog } from './ShipDialog';
import { AuthImg, fmtClock } from './shared';
import { exportTranscriptDocx, exportQaDocx } from './transcriptDocx';

type Tab = 'summary' | 'qa' | 'metrics' | 'sections' | 'slides' | 'transcript' | 'preview';
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

// The backend supports these; `speakers` and `highlights` were missing from the UI.
const REGEN_STEPS: RegenStep[] = [
  'structure', 'qa', 'metrics', 'exec_summary', 'sections', 'speakers', 'highlights', 'assemble',
];
// Regeneration re-runs a model stage over a whole call — 16s (the previous fixed budget)
// is far too short, and timing out silently showed stale data as if it had succeeded.
const REGEN_TIMEOUT_MS = 180_000;
const REGEN_POLL_MS = 2500;

/** Live event status → design-system tone (replaces the hardcoded light-only classes in
 *  STATUS_STYLE, which had no dark-mode variants). */
const STATUS_TONE: Record<EventStatus, Tone> = {
  scheduled: 'neutral', live: 'negative', processing: 'progress', ready: 'info',
  shipped: 'positive', cancelled: 'neutral', archived: 'neutral',
};

export function ReviewPage({ config, eventId, onBack, onShipped }: {
  config: LiveConfig;
  eventId: string;
  onBack: () => void;
  onShipped?: () => void;
}) {
  const { can } = useAuth();
  const canManage = can('live.manage');
  const canShip = can('live.ship');
  const [data, setData] = useState<ArtifactFull | null>(null);
  const [tab, setTab] = useState<Tab>('summary');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [regenerating, setRegenerating] = useState<string | null>(null);
  const [regenNote, setRegenNote] = useState<string | null>(null);
  const [showShip, setShowShip] = useState<false | 'ship' | 'reship'>(false);
  const [shipResult, setShipResult] = useState<ShipResult | null>(null);
  const [exporting, setExporting] = useState(false);
  const [exportingQa, setExportingQa] = useState(false);
  const [viewVersion, setViewVersion] = useState<number | 'latest'>('latest');
  const [tSearch, setTSearch] = useState('');

  // editable draft state
  const [execSummary, setExecSummary] = useState('');
  const [qa, setQa] = useState<QAPair[]>([]);
  const [metrics, setMetrics] = useState<Metric[]>([]);
  const [slideOps, setSlideOps] = useState<Record<string, { starred?: boolean; hidden?: boolean; caption?: string }>>({});
  const [dirty, setDirty] = useState(false);
  const [jumpTo, setJumpTo] = useState<number | null>(null);

  const load = useCallback((version: number | 'latest' = 'latest') => {
    setBusy(true);
    return liveApi.getArtifact(eventId, version)
      .then((d) => {
        setData(d);
        setExecSummary(d.artifact.exec_summary ?? '');
        setQa(d.artifact.qa_pairs.map((q) => ({ ...q })));
        setMetrics(d.artifact.metrics.map((m) => ({ ...m })));
        setSlideOps({});
        setDirty(false);
        setError(null);
      })
      .catch((e) => setError(e instanceof Error ? e.message : 'Failed to load artifact'))
      .finally(() => setBusy(false));
  }, [eventId]);
  useEffect(() => { void load('latest'); }, [load]);

  // Unsaved edits used to vanish on navigate-away with no warning (the Studio guards
  // this; Review did not).
  useEffect(() => {
    if (!dirty) return;
    const h = (e: BeforeUnloadEvent) => { e.preventDefault(); e.returnValue = ''; };
    window.addEventListener('beforeunload', h);
    return () => window.removeEventListener('beforeunload', h);
  }, [dirty]);

  const confirmDiscard = (what: string) =>
    !dirty || window.confirm(`You have unsaved edits. ${what} will discard them. Continue?`);

  const mark = () => setDirty(true);
  const setSlideOp = (id: string, op: Partial<{ starred: boolean; hidden: boolean; caption: string }>) => {
    setSlideOps((cur) => ({ ...cur, [id]: { ...cur[id], ...op } }));
    mark();
  };

  const save = async () => {
    if (!data) return;
    setBusy(true); setError(null);
    try {
      const isFinalNow = data.artifact.status === 'final';
      await liveApi.patchArtifact(eventId, {
        exec_summary: execSummary,
        qa_pairs: qa,
        metrics,
        slide_ops: Object.entries(slideOps).map(([id, op]) => ({ id, ...op })),
      }, isFinalNow);
      await load('latest');
      setViewVersion('latest');
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Save failed');
    } finally { setBusy(false); }
  };

  const finalize = async () => {
    if (!window.confirm('Finalize this artifact? It locks all editing and regeneration for this version.')) return;
    setBusy(true); setError(null);
    try { await liveApi.finalizeArtifact(eventId); await load('latest'); }
    catch (e) { setError(e instanceof Error ? e.message : 'Finalize failed'); }
    finally { setBusy(false); }
  };

  const regenerate = async (step: RegenStep) => {
    if (!confirmDiscard(`Regenerating “${step}”`)) return;
    const before = data?.artifact.updated_at ?? null;
    const beforeVersion = data?.artifact.version ?? null;
    setRegenerating(step); setError(null); setRegenNote(null);
    try {
      await liveApi.reprocess(eventId, step);
      // Poll for a REAL change (updated_at / version), not the `regenerated` sentinel:
      // the worker never clears that field, so a second run of the same step matched
      // instantly and returned before the model had done anything.
      const deadline = Date.now() + REGEN_TIMEOUT_MS;
      while (Date.now() < deadline) {
        await sleep(REGEN_POLL_MS);
        const d = await liveApi.getArtifact(eventId, 'latest');
        const changed = (d.artifact.updated_at ?? null) !== before
          || (d.artifact.version ?? null) !== beforeVersion;
        if (changed) { await load('latest'); setViewVersion('latest'); return; }
      }
      // Never silently render stale data as if it were the new result.
      setRegenNote(`“${step}” is still running on the worker. Reload in a moment to pick up the result.`);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Regenerate failed');
    } finally { setRegenerating(null); }
  };

  const downloadTranscript = async () => {
    if (!data) return;
    setExporting(true); setError(null);
    try { await exportTranscriptDocx(data); }
    catch (e) { setError(e instanceof Error ? e.message : 'Transcript export failed'); }
    finally { setExporting(false); }
  };

  // Exports the LIVE `qa` state, not data.artifact.qa_pairs — so unsaved edits the
  // analyst can see on screen are what lands in the Word file.
  const downloadQa = async () => {
    if (!data) return;
    setExportingQa(true); setError(null);
    try { await exportQaDocx(data, qa); }
    catch (e) { setError(e instanceof Error ? e.message : 'Q&A export failed'); }
    finally { setExportingQa(false); }
  };

  const unship = async () => {
    if (!window.confirm('Unship this article? It will be hidden from the feed.')) return;
    setBusy(true);
    try { await liveApi.unship(eventId); await load('latest'); onShipped?.(); }
    catch (e) { setError(e instanceof Error ? e.message : 'Unship failed'); }
    finally { setBusy(false); }
  };

  /** Jump from an extracted fact to the moment it came from. */
  const gotoTime = (ms: number) => { setTab('transcript'); setJumpTo(ms); };

  if (!data) {
    return (
      <Shell onBack={onBack}>
        {error
          ? <ErrorState message={error} retry={() => load(viewVersion)} />
          : <Loading label="Loading artifact…" />}
      </Shell>
    );
  }

  const ev = data.event;
  const art = data.artifact;
  const isFinal = art.status === 'final';
  const isShipped = ev.status === 'shipped';
  const locked = !canManage || isFinal;
  const slideView = data.slides.map((s) => ({
    ...s,
    starred: slideOps[s.id]?.starred ?? s.starred,
    hidden: slideOps[s.id]?.hidden ?? s.hidden,
    caption: slideOps[s.id]?.caption ?? s.caption,
  }));

  const tabs: TabItem<Tab>[] = [
    { key: 'summary', label: 'Summary' },
    { key: 'qa', label: 'Q&A', count: qa.length },
    { key: 'metrics', label: 'Metrics', count: metrics.length },
    { key: 'sections', label: 'Sections', count: art.sections.length },
    { key: 'slides', label: 'Slides', count: slideView.filter((s) => !s.hidden).length },
    { key: 'transcript', label: 'Transcript', count: data.transcript.length },
    { key: 'preview', label: 'Preview' },
  ];

  return (
    <Shell onBack={onBack}>
      {/* header */}
      <div className="flex items-start justify-between gap-4 mb-4">
        <div className="min-w-0">
          <div className="flex items-center gap-2 mb-1 flex-wrap">
            <StatusPill tone={STATUS_TONE[ev.status]} label={STATUS_STYLE[ev.status].label} />
            <span className="text-meta text-text-muted">{EVENT_TYPE_LABEL[ev.event_type] ?? ev.event_type}</span>
            {/* Versions were already saved and fetched but there was no way to view them. */}
            {data.versions.length > 1 ? (
              <select
                data-testid="version-switcher"
                value={viewVersion === 'latest' ? String(art.version) : String(viewVersion)}
                onChange={(e) => {
                  if (!confirmDiscard('Switching version')) return;
                  const v = Number(e.target.value);
                  setViewVersion(v); void load(v);
                }}
                className="text-meta font-semibold bg-surface-raised text-text-secondary border border-border-subtle rounded-full px-2 py-0.5"
              >
                {data.versions.map((v) => (
                  <option key={v.version} value={v.version}>v{v.version} · {v.status}</option>
                ))}
              </select>
            ) : (
              <span className="text-meta font-semibold px-2 py-0.5 rounded-full bg-surface-raised text-text-muted">
                v{art.version} · {art.status}
              </span>
            )}
          </div>
          <h1 className="text-xl font-bold text-text-primary truncate">{ev.title}</h1>
          <div className="text-meta text-text-muted mt-0.5">{ev.company}{ev.ticker ? ` (${ev.ticker})` : ''}</div>
        </div>
        <div className="flex items-center gap-2 shrink-0">
          <Button variant="secondary" data-testid="download-transcript" onClick={downloadTranscript}
                  loading={exporting} icon={<Download className="w-4 h-4" />}
                  title="Download the full verbatim transcript as a Word (.docx) file">
            Transcript .docx
          </Button>
          {canManage && dirty && (
            <Button data-testid="save-artifact" onClick={save} loading={busy} icon={<Save className="w-4 h-4" />}>
              Save
            </Button>
          )}
          {canManage && !isFinal && !isShipped && (
            <Button variant="secondary" data-testid="finalize-artifact" onClick={finalize}
                    disabled={busy || dirty} title={dirty ? 'Save your edits first' : ''}
                    icon={<CheckCircle2 className="w-4 h-4" />}>
              Finalize
            </Button>
          )}
          {canShip && isFinal && !isShipped && (
            <Button data-testid="open-ship" onClick={() => setShowShip('ship')} icon={<Send className="w-4 h-4" />}>
              Ship
            </Button>
          )}
          {canShip && isShipped && (
            <>
              <Button variant="secondary" data-testid="open-reship" onClick={() => setShowShip('reship')}>Re-ship</Button>
              <Button variant="danger" data-testid="unship" onClick={unship}>Unship</Button>
            </>
          )}
        </div>
      </div>

      {error && <ErrorState message={error} retry={() => load(viewVersion)} />}
      {regenNote && (
        <div data-testid="regen-note" className="flex items-start gap-2 text-body text-amber-700 bg-amber-50 border border-amber-200 rounded-lg px-4 py-2.5 mb-3">
          <AlertTriangle className="w-4 h-4 mt-0.5 shrink-0" />
          <span>{regenNote}</span>
          <button onClick={() => { setRegenNote(null); void load('latest'); }} className="ml-auto font-semibold underline shrink-0">Reload now</button>
        </div>
      )}
      {shipResult && (
        <div data-testid="ship-success" className="text-body text-emerald-700 bg-emerald-50 border border-emerald-200 rounded-lg px-4 py-2.5 mb-3">
          Shipped to the feed — <a className="font-semibold underline" href={shipResult.url}>open article</a>.
        </div>
      )}

      {/* regenerate bar */}
      {canManage && !isShipped && (
        <div className="flex items-center gap-1.5 flex-wrap mb-3">
          <span className="text-meta text-text-muted font-semibold mr-1">Regenerate:</span>
          {REGEN_STEPS.map((s) => (
            <Button key={s} size="sm" variant="secondary" data-testid={`regen-${s}`}
                    onClick={() => regenerate(s)} disabled={!!regenerating || isFinal}
                    loading={regenerating === s} icon={<RotateCw className="w-3 h-3" />}>
              {s}
            </Button>
          ))}
          {isFinal && <span className="text-meta text-text-muted">(finalized — regenerate disabled)</span>}
        </div>
      )}

      {/* tabs */}
      <div className="bg-surface border border-border-subtle rounded-2xl overflow-hidden">
        <Tabs<Tab> items={tabs} value={tab} onChange={setTab} />

        <div className="p-6">
          {tab === 'summary' && (
            <div data-testid="tab-panel-summary" className="space-y-4">
              <Field label="Executive summary">
                <textarea data-testid="edit-exec-summary" value={execSummary} disabled={locked}
                          onChange={(e) => { setExecSummary(e.target.value); mark(); }} rows={6}
                          className="w-full text-body leading-relaxed bg-surface text-text-primary border border-border-subtle rounded-lg px-3 py-2 focus:outline-none focus:border-brand disabled:bg-surface-raised" />
              </Field>
              <MetaLine art={art} />
            </div>
          )}

          {tab === 'qa' && (
            <div data-testid="tab-panel-qa" className="space-y-4">
              {/* Q&A travels separately from the hour-long transcript — analysts circulate
                  just this section, so it gets its own export. */}
              <div className="flex items-center justify-between gap-2">
                <span className="text-meta text-text-muted">
                  {qa.length} question{qa.length === 1 ? '' : 's'}
                </span>
                <Button size="sm" variant="secondary" data-testid="download-qa"
                        onClick={downloadQa} loading={exportingQa} disabled={qa.length === 0}
                        icon={<Download className="w-3 h-3" />}
                        title={qa.length === 0 ? 'No Q&A to export' : 'Download just the Q&A as a Word (.docx) file'}>
                  Q&A .docx
                </Button>
              </div>
              {qa.length === 0 && <EmptyState title="No Q&A extracted" hint="Try “Regenerate → qa”." />}
              {qa.map((q, i) => (
                <div key={i} className="border border-border-subtle rounded-xl p-4 bg-surface-raised">
                  <div className="flex items-center gap-2 mb-2 flex-wrap">
                    <input value={q.asker} disabled={locked} placeholder="Asker"
                           onChange={(e) => { const c = [...qa]; c[i] = { ...q, asker: e.target.value }; setQa(c); mark(); }}
                           className="text-meta font-semibold bg-surface text-text-primary border border-border-subtle rounded px-2 py-1 w-40" />
                    <input value={q.asker_firm ?? ''} disabled={locked} placeholder="Firm"
                           onChange={(e) => { const c = [...qa]; c[i] = { ...q, asker_firm: e.target.value }; setQa(c); mark(); }}
                           className="text-meta bg-surface text-text-primary border border-border-subtle rounded px-2 py-1 w-32" />
                    <TimeLink ms={q.t0_ms} onClick={gotoTime} />
                    {q.topics?.slice(0, 3).map((t) => (
                      <span key={t} className="text-micro px-1.5 py-0.5 rounded bg-surface text-text-muted border border-border-subtle">{t}</span>
                    ))}
                    {!locked && (
                      <button onClick={() => { setQa(qa.filter((_, j) => j !== i)); mark(); }}
                              title="Delete this pair"
                              className="ml-auto text-text-muted hover:text-rose-600">
                        <Trash2 className="w-4 h-4" />
                      </button>
                    )}
                  </div>
                  <textarea value={q.question} disabled={locked} rows={2} placeholder="Question"
                            onChange={(e) => { const c = [...qa]; c[i] = { ...q, question: e.target.value }; setQa(c); mark(); }}
                            className="w-full text-body bg-surface text-text-primary border border-border-subtle rounded px-2 py-1.5 mb-1.5" />
                  <div className="text-meta font-semibold text-text-muted mb-1">{q.answerer || 'Answer'}</div>
                  <textarea value={q.answer} disabled={locked} rows={3} placeholder="Answer"
                            onChange={(e) => { const c = [...qa]; c[i] = { ...q, answer: e.target.value }; setQa(c); mark(); }}
                            className="w-full text-body bg-surface text-text-primary border border-border-subtle rounded px-2 py-1.5" />
                  <SourceQuote quote={q.verbatim_quote} />
                </div>
              ))}
              {!locked && (
                <Button size="sm" variant="secondary" icon={<Plus className="w-3 h-3" />} data-testid="add-qa"
                        onClick={() => {
                          setQa([...qa, { idx: qa.length, asker: '', asker_firm: null, question: '', answerer: '',
                                          answer: '', verbatim_quote: null, topics: [], assets: [], t0_ms: 0 }]);
                          mark();
                        }}>
                  Add pair
                </Button>
              )}
            </div>
          )}

          {tab === 'metrics' && (
            <div data-testid="tab-panel-metrics" className="overflow-x-auto">
              {metrics.length === 0 ? <EmptyState title="No metrics extracted" hint="Try “Regenerate → metrics”." /> : (
                <table className="w-full text-body">
                  <thead>
                    <tr className="text-left text-micro uppercase tracking-wide text-text-muted border-b border-border-subtle">
                      <th className="py-2 pr-3">Label</th><th className="py-2 pr-3">Value</th>
                      <th className="py-2 pr-3">Period</th><th className="py-2 pr-3">vs</th>
                      <th className="py-2 pr-3">Kind</th><th className="py-2">Source</th>
                    </tr>
                  </thead>
                  <tbody>
                    {metrics.map((m, i) => (
                      <tr key={i} className="border-b border-border-subtle align-top">
                        <td className="py-1.5 pr-3">
                          <input value={m.label} disabled={locked}
                                 onChange={(e) => { const c = [...metrics]; c[i] = { ...m, label: e.target.value }; setMetrics(c); mark(); }}
                                 className="w-full bg-transparent text-text-primary border border-transparent hover:border-border-subtle focus:border-brand rounded px-1.5 py-1" />
                        </td>
                        <td className="py-1.5 pr-3">
                          <input value={m.value} disabled={locked}
                                 onChange={(e) => { const c = [...metrics]; c[i] = { ...m, value: e.target.value }; setMetrics(c); mark(); }}
                                 className="w-full bg-transparent text-text-primary font-semibold border border-transparent hover:border-border-subtle focus:border-brand rounded px-1.5 py-1" />
                        </td>
                        <td className="py-1.5 pr-3 text-text-secondary">{m.period ?? '—'}</td>
                        <td className="py-1.5 pr-3 text-text-secondary">{m.comparison ?? '—'}</td>
                        <td className="py-1.5 pr-3 text-text-muted">{m.kind}</td>
                        <td className="py-1.5">
                          {/* The quote is what makes a number checkable — it was extracted
                              by the model and then never shown. */}
                          <div className="flex items-start gap-2">
                            <TimeLink ms={m.t_ms} onClick={gotoTime} />
                            {m.quote && <span className="text-meta text-text-muted italic line-clamp-2 max-w-[22rem]" title={m.quote}>“{m.quote}”</span>}
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
          )}

          {tab === 'sections' && (
            <div data-testid="tab-panel-sections" className="space-y-3">
              {art.sections.length === 0 && <EmptyState title="No sections" hint="Try “Regenerate → sections”." />}
              {art.sections.map((s) => (
                <div key={s.id} className="border border-border-subtle rounded-lg p-3">
                  <div className="flex items-center gap-2 mb-1 flex-wrap">
                    <span className="text-body font-bold text-text-primary">{s.title}</span>
                    <span className="text-micro font-semibold px-1.5 py-0.5 rounded bg-surface-raised text-text-muted">{s.kind}</span>
                    <TimeLink ms={s.t0_ms} onClick={gotoTime} />
                  </div>
                  {/* body_md is markdown; it used to render as raw text in a <p>. */}
                  <div className="prose prose-sm dark:prose-invert max-w-none text-text-secondary whitespace-pre-wrap">{s.body_md}</div>
                </div>
              ))}
            </div>
          )}

          {tab === 'slides' && (
            <div data-testid="tab-panel-slides" className="grid grid-cols-2 md:grid-cols-3 gap-3">
              {slideView.length === 0 && <EmptyState title="No slides captured" hint="Slide capture may be off for this event." />}
              {slideView.map((s) => (
                <div key={s.id} className={`border rounded-xl overflow-hidden ${s.hidden ? 'opacity-40 border-border-subtle' : 'border-border-subtle'}`}>
                  {/* Was a plain <img src={thumb_url}> — 401s on every image, because the
                      media route is bearer-authed and the path is API-relative. */}
                  <AuthImg url={s.thumb_url} alt={`slide ${s.idx}`} className="w-full aspect-video object-cover bg-surface-raised" />
                  <div className="p-2">
                    <input value={s.caption ?? ''} disabled={locked} placeholder="Caption…"
                           onChange={(e) => setSlideOp(s.id, { caption: e.target.value })}
                           className="w-full text-meta bg-surface text-text-primary border border-border-subtle rounded px-1.5 py-1 mb-1.5" />
                    <div className="flex items-center gap-1.5">
                      <button disabled={locked} onClick={() => setSlideOp(s.id, { starred: !s.starred })}
                              title={s.starred ? 'Unstar' : 'Star'}
                              className={`p-1 rounded ${s.starred ? 'text-amber-500' : 'text-text-muted hover:text-text-secondary'}`}>
                        <Star className="w-4 h-4" fill={s.starred ? 'currentColor' : 'none'} />
                      </button>
                      <button disabled={locked} onClick={() => setSlideOp(s.id, { hidden: !s.hidden })}
                              title={s.hidden ? 'Show' : 'Hide'}
                              className="p-1 rounded text-text-muted hover:text-text-secondary">
                        {s.hidden ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
                      </button>
                      <button onClick={() => gotoTime(s.ts_ms)} className="text-micro text-brand hover:underline">
                        {fmtClock(s.ts_ms)}
                      </button>
                      <span className="ml-auto text-micro text-text-muted">#{s.idx}</span>
                    </div>
                  </div>
                </div>
              ))}
            </div>
          )}

          {tab === 'transcript' && (
            <TranscriptTab transcript={data.transcript} jumpTo={jumpTo} onJumped={() => setJumpTo(null)}
                           search={tSearch} onSearch={setTSearch} />
          )}

          {tab === 'preview' && (
            <div data-testid="tab-panel-preview">
              {/* The text that ACTUALLY publishes to the feed. There was previously no
                  way to see it before hitting Ship. */}
              {art.full_md
                ? <article className="prose prose-sm dark:prose-invert max-w-none whitespace-pre-wrap text-text-primary">{art.full_md}</article>
                : <EmptyState title="Nothing assembled yet"
                              hint="The shipped article is built by the “assemble” stage — run Regenerate → assemble." />}
            </div>
          )}
        </div>
      </div>

      {showShip && (
        <ShipDialog config={config} artifact={data} isReship={showShip === 'reship'}
                    onClose={() => setShowShip(false)}
                    onShipped={(r) => { setShowShip(false); setShipResult(r); void load('latest'); onShipped?.(); }} />
      )}
    </Shell>
  );
}

/** Transcript with timestamps, search and scroll-to-moment (targets of TimeLink). */
function TranscriptTab({ transcript, jumpTo, onJumped, search, onSearch }: {
  transcript: ArtifactFull['transcript'];
  jumpTo: number | null; onJumped: () => void;
  search: string; onSearch: (v: string) => void;
}) {
  const boxRef = useRef<HTMLDivElement>(null);
  const [flash, setFlash] = useState<number | null>(null);

  // Scroll to the segment covering the requested moment and flash it, so a click on a
  // metric's timestamp lands the analyst on the sentence the number came from.
  useEffect(() => {
    if (jumpTo == null || !transcript.length) return;
    let best = transcript[0];
    for (const s of transcript) { if (s.t0_ms <= jumpTo) best = s; else break; }
    const el = boxRef.current?.querySelector<HTMLElement>(`[data-seg="${best.idx}"]`);
    el?.scrollIntoView({ block: 'center', behavior: 'smooth' });
    setFlash(best.idx);
    const t = setTimeout(() => setFlash(null), 2000);
    onJumped();
    return () => clearTimeout(t);
  }, [jumpTo, transcript, onJumped]);

  const q = search.trim().toLowerCase();
  const shown = useMemo(
    () => (q ? transcript.filter((s) => s.text.toLowerCase().includes(q)
                                     || (s.speaker ?? '').toLowerCase().includes(q)) : transcript),
    [transcript, q],
  );

  return (
    <div data-testid="tab-panel-transcript">
      <div className="flex items-center gap-2 mb-3">
        <div className="relative flex-1 max-w-sm">
          <Search className="w-3.5 h-3.5 absolute left-2.5 top-1/2 -translate-y-1/2 text-text-muted" />
          <input value={search} onChange={(e) => onSearch(e.target.value)} placeholder="Search the transcript…"
                 data-testid="transcript-search"
                 className="w-full text-meta bg-surface text-text-primary border border-border-subtle rounded-lg pl-8 pr-2 py-1.5 focus:outline-none focus:border-brand" />
        </div>
        {q && <span className="text-meta text-text-muted">{shown.length} of {transcript.length}</span>}
      </div>
      <div ref={boxRef} className="space-y-1.5 max-h-[60vh] overflow-y-auto">
        {transcript.length === 0 && <EmptyState title="No final transcript yet" hint="It appears once post-call processing finishes." />}
        {q && shown.length === 0 && <EmptyState title="No matches" hint={`Nothing in the transcript matches “${search}”.`} />}
        {shown.map((seg) => (
          <p key={seg.idx} data-seg={seg.idx}
             className={`text-body text-text-secondary rounded px-1 -mx-1 transition-colors ${flash === seg.idx ? 'bg-brand-100' : ''}`}>
            <span className="text-micro text-text-muted font-mono mr-2 align-top tabular-nums">{fmtClock(seg.t0_ms)}</span>
            {seg.speaker && <span className="font-semibold text-text-primary">{seg.speaker}: </span>}
            {seg.text}
          </p>
        ))}
      </div>
    </div>
  );
}

/** Clickable timestamp — the provenance link from an extracted fact to the transcript. */
function TimeLink({ ms, onClick }: { ms: number | null | undefined; onClick: (ms: number) => void }) {
  if (ms == null) return null;
  return (
    <button onClick={() => onClick(ms)} title="Jump to this moment in the transcript"
            className="text-micro font-mono tabular-nums text-brand hover:underline shrink-0">
      {fmtClock(ms)}
    </button>
  );
}

function SourceQuote({ quote }: { quote: string | null | undefined }) {
  if (!quote) return null;
  return (
    <div className="mt-2 flex items-start gap-1.5 text-meta text-text-muted italic border-l-2 border-border-subtle pl-2">
      <Quote className="w-3 h-3 mt-0.5 shrink-0" />
      <span>{quote}</span>
    </div>
  );
}

function Shell({ onBack, children }: { onBack: () => void; children: React.ReactNode }) {
  return (
    <div className="flex-1 min-h-0 overflow-y-auto bg-surface-raised">
      <div className="max-w-5xl mx-auto w-full p-6 md:p-8">
        <button onClick={onBack} data-testid="back-to-event"
                className="flex items-center gap-1.5 text-body font-semibold text-text-muted hover:text-text-primary mb-4">
          <ArrowLeft className="w-4 h-4" /> Back to event
        </button>
        {children}
      </div>
    </div>
  );
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div>
      <div className="text-micro font-semibold text-text-muted uppercase tracking-wide mb-1">{label}</div>
      {children}
    </div>
  );
}

function MetaLine({ art }: { art: ArtifactFull['artifact'] }) {
  const meta = art.llm_meta as { engine?: string; model?: string; summary?: { headline?: string; so_what?: string } };
  // NOTE: spend is deliberately NOT shown here. Cost is admin-only and lives in
  // Console → LLM Costs, which is gated on isAdmin; this review screen is a working
  // surface for every analyst. Engine/model stay because they explain the OUTPUT
  // (which model wrote this), not what it cost.
  return (
    <div className="text-meta text-text-secondary border-t border-border-subtle pt-3 space-y-1">
      {meta.summary?.headline && <div><span className="font-semibold text-text-primary">Headline:</span> {meta.summary.headline}</div>}
      {meta.summary?.so_what && <div><span className="font-semibold text-text-primary">So what:</span> {meta.summary.so_what}</div>}
      <div className="text-micro text-text-muted">
        engine {meta.engine ?? '—'} · model {meta.model ?? '—'}
      </div>
    </div>
  );
}
