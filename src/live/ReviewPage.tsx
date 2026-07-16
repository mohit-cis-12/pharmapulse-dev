// CI Scientists Live — review & ship (DOCS 10 ReviewPage / 05 §4). The human
// review loop that Phase 1-2 left unbuilt: read the full structured artifact,
// edit it (exec summary, Q&A, metrics, slides), regenerate any stage, finalize,
// then ship into the news feed. Tabs: Summary | Q&A | Metrics | Sections |
// Slides | Transcript.
import { useEffect, useState } from 'react';
import {
  ArrowLeft, Save, CheckCircle2, Send, Star, EyeOff, Eye, Loader2, RotateCw, Trash2, Download,
} from 'lucide-react';
import { useAuth } from '../auth/AuthContext';
import {
  liveApi, EVENT_TYPE_LABEL, STATUS_STYLE,
  type LiveConfig, type ArtifactFull, type QAPair, type Metric, type RegenStep, type ShipResult,
} from './api';
import { ShipDialog } from './ShipDialog';
import { exportTranscriptDocx } from './transcriptDocx';

type Tab = 'summary' | 'qa' | 'metrics' | 'sections' | 'slides' | 'transcript';
const TABS: { key: Tab; label: string }[] = [
  { key: 'summary', label: 'Summary' }, { key: 'qa', label: 'Q&A' },
  { key: 'metrics', label: 'Metrics' }, { key: 'sections', label: 'Sections' },
  { key: 'slides', label: 'Slides' }, { key: 'transcript', label: 'Transcript' },
];
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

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
  const [showShip, setShowShip] = useState<false | 'ship' | 'reship'>(false);
  const [shipResult, setShipResult] = useState<ShipResult | null>(null);
  const [exporting, setExporting] = useState(false);

  // editable draft state
  const [execSummary, setExecSummary] = useState('');
  const [qa, setQa] = useState<QAPair[]>([]);
  const [metrics, setMetrics] = useState<Metric[]>([]);
  const [slideOps, setSlideOps] = useState<Record<string, { starred?: boolean; hidden?: boolean; caption?: string }>>({});
  const [dirty, setDirty] = useState(false);

  const load = (version: number | 'latest' = 'latest') => {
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
  };
  useEffect(() => { load('latest'); /* eslint-disable-next-line */ }, [eventId]);

  const mark = () => setDirty(true);
  const setSlideOp = (id: string, op: Partial<{ starred: boolean; hidden: boolean; caption: string }>) => {
    setSlideOps((cur) => ({ ...cur, [id]: { ...cur[id], ...op } }));
    mark();
  };

  const save = async () => {
    if (!data) return;
    setBusy(true); setError(null);
    try {
      const isFinal = data.artifact.status === 'final';
      await liveApi.patchArtifact(eventId, {
        exec_summary: execSummary,
        qa_pairs: qa,
        metrics,
        slide_ops: Object.entries(slideOps).map(([id, op]) => ({ id, ...op })),
      }, isFinal);
      await load('latest');
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Save failed');
    } finally { setBusy(false); }
  };

  const finalize = async () => {
    setBusy(true); setError(null);
    try { await liveApi.finalizeArtifact(eventId); await load('latest'); }
    catch (e) { setError(e instanceof Error ? e.message : 'Finalize failed'); }
    finally { setBusy(false); }
  };

  const regenerate = async (step: RegenStep) => {
    setRegenerating(step); setError(null);
    try {
      await liveApi.reprocess(eventId, step);
      // The stage re-runs on the worker; poll a few times for the refreshed artifact.
      for (let i = 0; i < 8; i++) {
        await sleep(2000);
        const d = await liveApi.getArtifact(eventId, 'latest');
        if ((d.artifact.llm_meta as { regenerated?: string })?.regenerated === step) {
          await load('latest');
          return;
        }
      }
      await load('latest');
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

  const unship = async () => {
    if (!window.confirm('Unship this article? It will be hidden from the feed.')) return;
    setBusy(true);
    try { await liveApi.unship(eventId); await load('latest'); onShipped?.(); }
    catch (e) { setError(e instanceof Error ? e.message : 'Unship failed'); }
    finally { setBusy(false); }
  };

  if (!data) {
    return (
      <Shell onBack={onBack}>
        {error
          ? <div className="text-[13px] text-red-600 bg-red-50 border border-red-100 rounded-lg px-4 py-3">{error}</div>
          : <div className="text-center py-16 text-slate-400 text-sm">Loading artifact…</div>}
      </Shell>
    );
  }

  const ev = data.event;
  const art = data.artifact;
  const st = STATUS_STYLE[ev.status];
  const isFinal = art.status === 'final';
  const isShipped = ev.status === 'shipped';
  const slideView = data.slides.map((s) => ({
    ...s,
    starred: slideOps[s.id]?.starred ?? s.starred,
    hidden: slideOps[s.id]?.hidden ?? s.hidden,
    caption: slideOps[s.id]?.caption ?? s.caption,
  }));

  return (
    <Shell onBack={onBack}>
      {/* header */}
      <div className="flex items-start justify-between gap-4 mb-4">
        <div className="min-w-0">
          <div className="flex items-center gap-2 mb-1">
            <span className={`text-[10px] font-bold px-2 py-0.5 rounded-full ${st.cls}`}>{st.label}</span>
            <span className="text-[12px] text-slate-500">{EVENT_TYPE_LABEL[ev.event_type] ?? ev.event_type}</span>
            <span className="text-[11px] font-semibold px-2 py-0.5 rounded-full bg-slate-100 text-slate-500">
              v{art.version} · {art.status}
            </span>
          </div>
          <h1 className="text-xl font-bold text-slate-800 truncate">{ev.title}</h1>
          <div className="text-[12px] text-slate-500 mt-0.5">{ev.company}{ev.ticker ? ` (${ev.ticker})` : ''}</div>
        </div>
        <div className="flex items-center gap-2 shrink-0">
          <button data-testid="download-transcript" onClick={downloadTranscript} disabled={exporting}
                  title="Download the full verbatim transcript as a Word (.docx) file"
                  className="flex items-center gap-1.5 px-3.5 py-2 text-[13px] font-semibold rounded-lg border border-slate-200 text-slate-600 hover:border-slate-300 disabled:opacity-50">
            {exporting ? <Loader2 className="w-4 h-4 animate-spin" /> : <Download className="w-4 h-4" />} Transcript .docx
          </button>
          {canManage && dirty && (
            <button data-testid="save-artifact" onClick={save} disabled={busy}
                    className="flex items-center gap-1.5 px-3.5 py-2 text-[13px] font-bold rounded-lg bg-slate-800 text-white hover:bg-slate-900 disabled:opacity-50">
              {busy ? <Loader2 className="w-4 h-4 animate-spin" /> : <Save className="w-4 h-4" />} Save
            </button>
          )}
          {canManage && !isFinal && !isShipped && (
            <button data-testid="finalize-artifact" onClick={finalize} disabled={busy || dirty}
                    title={dirty ? 'Save your edits first' : ''}
                    className="flex items-center gap-1.5 px-3.5 py-2 text-[13px] font-bold rounded-lg border border-emerald-300 text-emerald-700 hover:bg-emerald-50 disabled:opacity-50">
              <CheckCircle2 className="w-4 h-4" /> Finalize
            </button>
          )}
          {canShip && isFinal && !isShipped && (
            <button data-testid="open-ship" onClick={() => setShowShip('ship')}
                    className="flex items-center gap-1.5 px-3.5 py-2 text-[13px] font-bold rounded-lg bg-emerald-600 text-white hover:bg-emerald-700">
              <Send className="w-4 h-4" /> Ship
            </button>
          )}
          {canShip && isShipped && (
            <>
              <button data-testid="open-reship" onClick={() => setShowShip('reship')}
                      className="px-3.5 py-2 text-[13px] font-semibold rounded-lg border border-slate-200 text-slate-600 hover:border-slate-300">Re-ship</button>
              <button data-testid="unship" onClick={unship}
                      className="px-3.5 py-2 text-[13px] font-semibold rounded-lg border border-red-200 text-red-600 hover:bg-red-50">Unship</button>
            </>
          )}
        </div>
      </div>

      {error && <div className="text-[13px] text-red-600 bg-red-50 border border-red-100 rounded-lg px-4 py-2.5 mb-3">{error}</div>}
      {shipResult && (
        <div data-testid="ship-success" className="text-[13px] text-emerald-700 bg-emerald-50 border border-emerald-100 rounded-lg px-4 py-2.5 mb-3">
          Shipped to the feed — <a className="font-semibold underline" href={shipResult.url}>open article</a>.
        </div>
      )}

      {/* regenerate bar */}
      {canManage && !isShipped && (
        <div className="flex items-center gap-1.5 flex-wrap mb-3 text-[12px]">
          <span className="text-slate-400 font-semibold mr-1">Regenerate:</span>
          {(['structure', 'qa', 'metrics', 'exec_summary', 'sections', 'assemble'] as RegenStep[]).map((s) => (
            <button key={s} data-testid={`regen-${s}`} onClick={() => regenerate(s)} disabled={!!regenerating || isFinal}
                    className="flex items-center gap-1 px-2 py-1 rounded-md border border-slate-200 text-slate-600 hover:border-slate-300 disabled:opacity-40">
              {regenerating === s ? <Loader2 className="w-3 h-3 animate-spin" /> : <RotateCw className="w-3 h-3" />} {s}
            </button>
          ))}
          {isFinal && <span className="text-slate-400">(finalized — regenerate disabled)</span>}
        </div>
      )}

      {/* tabs */}
      <div className="bg-white border border-slate-200 rounded-2xl overflow-hidden">
        <div className="flex border-b border-slate-100 overflow-x-auto">
          {TABS.map((t) => (
            <button key={t.key} data-testid={`tab-${t.key}`} onClick={() => setTab(t.key)}
                    className={`px-4 py-3 text-[13px] font-semibold whitespace-nowrap border-b-2 ${tab === t.key
                      ? 'border-indigo-500 text-indigo-600' : 'border-transparent text-slate-500 hover:text-slate-700'}`}>
              {t.label}
              {t.key === 'qa' && ` (${qa.length})`}
              {t.key === 'metrics' && ` (${metrics.length})`}
              {t.key === 'slides' && ` (${slideView.filter((s) => !s.hidden).length})`}
            </button>
          ))}
        </div>

        <div className="p-6">
          {tab === 'summary' && (
            <div data-testid="tab-panel-summary" className="space-y-4">
              <Field label="Executive summary">
                <textarea data-testid="edit-exec-summary" value={execSummary} disabled={!canManage || isFinal}
                          onChange={(e) => { setExecSummary(e.target.value); mark(); }} rows={6}
                          className="w-full text-[14px] leading-relaxed border border-slate-200 rounded-lg px-3 py-2 focus:outline-none focus:border-indigo-400 disabled:bg-slate-50" />
              </Field>
              <MetaLine art={art} />
            </div>
          )}

          {tab === 'qa' && (
            <div data-testid="tab-panel-qa" className="space-y-4">
              {qa.length === 0 && <Empty>No Q&amp;A extracted. Try “Regenerate → qa”.</Empty>}
              {qa.map((q, i) => (
                <div key={i} className="border border-slate-100 rounded-xl p-4 bg-slate-50/50">
                  <div className="flex items-center gap-2 mb-2">
                    <input value={q.asker} disabled={!canManage || isFinal} placeholder="Asker"
                           onChange={(e) => { const c = [...qa]; c[i] = { ...q, asker: e.target.value }; setQa(c); mark(); }}
                           className="text-[12px] font-semibold bg-white border border-slate-200 rounded px-2 py-1 w-40" />
                    <input value={q.asker_firm ?? ''} disabled={!canManage || isFinal} placeholder="Firm"
                           onChange={(e) => { const c = [...qa]; c[i] = { ...q, asker_firm: e.target.value }; setQa(c); mark(); }}
                           className="text-[12px] bg-white border border-slate-200 rounded px-2 py-1 w-32" />
                    {canManage && !isFinal && (
                      <button onClick={() => { setQa(qa.filter((_, j) => j !== i)); mark(); }} className="ml-auto text-slate-300 hover:text-red-500">
                        <Trash2 className="w-4 h-4" />
                      </button>
                    )}
                  </div>
                  <textarea value={q.question} disabled={!canManage || isFinal} rows={2} placeholder="Question"
                            onChange={(e) => { const c = [...qa]; c[i] = { ...q, question: e.target.value }; setQa(c); mark(); }}
                            className="w-full text-[13px] bg-white border border-slate-200 rounded px-2 py-1.5 mb-1.5" />
                  <div className="text-[12px] font-semibold text-slate-500 mb-1">{q.answerer || 'Answer'}</div>
                  <textarea value={q.answer} disabled={!canManage || isFinal} rows={3} placeholder="Answer"
                            onChange={(e) => { const c = [...qa]; c[i] = { ...q, answer: e.target.value }; setQa(c); mark(); }}
                            className="w-full text-[13px] bg-white border border-slate-200 rounded px-2 py-1.5" />
                </div>
              ))}
            </div>
          )}

          {tab === 'metrics' && (
            <div data-testid="tab-panel-metrics" className="overflow-x-auto">
              {metrics.length === 0 ? <Empty>No metrics extracted.</Empty> : (
                <table className="w-full text-[13px]">
                  <thead>
                    <tr className="text-left text-[11px] uppercase tracking-wide text-slate-400 border-b border-slate-100">
                      <th className="py-2 pr-3">Label</th><th className="py-2 pr-3">Value</th>
                      <th className="py-2 pr-3">Period</th><th className="py-2">Kind</th>
                    </tr>
                  </thead>
                  <tbody>
                    {metrics.map((m, i) => (
                      <tr key={i} className="border-b border-slate-50">
                        <td className="py-1.5 pr-3">
                          <input value={m.label} disabled={!canManage || isFinal}
                                 onChange={(e) => { const c = [...metrics]; c[i] = { ...m, label: e.target.value }; setMetrics(c); mark(); }}
                                 className="w-full bg-transparent border border-transparent hover:border-slate-200 focus:border-indigo-300 rounded px-1.5 py-1" />
                        </td>
                        <td className="py-1.5 pr-3">
                          <input value={m.value} disabled={!canManage || isFinal}
                                 onChange={(e) => { const c = [...metrics]; c[i] = { ...m, value: e.target.value }; setMetrics(c); mark(); }}
                                 className="w-full bg-transparent border border-transparent hover:border-slate-200 focus:border-indigo-300 rounded px-1.5 py-1 font-semibold" />
                        </td>
                        <td className="py-1.5 pr-3 text-slate-500">{m.period ?? '—'}</td>
                        <td className="py-1.5 text-slate-400">{m.kind}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
          )}

          {tab === 'sections' && (
            <div data-testid="tab-panel-sections" className="space-y-3">
              {art.sections.length === 0 && <Empty>No sections.</Empty>}
              {art.sections.map((s) => (
                <div key={s.id} className="border border-slate-100 rounded-lg p-3">
                  <div className="flex items-center gap-2 mb-1">
                    <span className="text-[13px] font-bold text-slate-700">{s.title}</span>
                    <span className="text-[10px] font-semibold px-1.5 py-0.5 rounded bg-slate-100 text-slate-500">{s.kind}</span>
                  </div>
                  <p className="text-[13px] text-slate-600 whitespace-pre-wrap">{s.body_md}</p>
                </div>
              ))}
            </div>
          )}

          {tab === 'slides' && (
            <div data-testid="tab-panel-slides" className="grid grid-cols-2 md:grid-cols-3 gap-3">
              {slideView.length === 0 && <Empty>No slides captured.</Empty>}
              {slideView.map((s) => (
                <div key={s.id} className={`border rounded-xl overflow-hidden ${s.hidden ? 'opacity-40 border-slate-200' : 'border-slate-100'}`}>
                  <img src={s.thumb_url} alt={`slide ${s.idx}`} className="w-full aspect-video object-cover bg-slate-100" />
                  <div className="p-2">
                    <input value={s.caption ?? ''} disabled={!canManage || isFinal} placeholder="Caption…"
                           onChange={(e) => setSlideOp(s.id, { caption: e.target.value })}
                           className="w-full text-[12px] border border-slate-200 rounded px-1.5 py-1 mb-1.5" />
                    <div className="flex items-center gap-1.5">
                      <button disabled={!canManage || isFinal} onClick={() => setSlideOp(s.id, { starred: !s.starred })}
                              className={`p-1 rounded ${s.starred ? 'text-amber-500' : 'text-slate-300 hover:text-slate-400'}`}>
                        <Star className="w-4 h-4" fill={s.starred ? 'currentColor' : 'none'} />
                      </button>
                      <button disabled={!canManage || isFinal} onClick={() => setSlideOp(s.id, { hidden: !s.hidden })}
                              className="p-1 rounded text-slate-400 hover:text-slate-600">
                        {s.hidden ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
                      </button>
                      <span className="ml-auto text-[10px] text-slate-400">#{s.idx}</span>
                    </div>
                  </div>
                </div>
              ))}
            </div>
          )}

          {tab === 'transcript' && (
            <div data-testid="tab-panel-transcript" className="space-y-1.5 max-h-[60vh] overflow-y-auto">
              {data.transcript.length === 0 && <Empty>No final transcript yet.</Empty>}
              {data.transcript.map((seg) => (
                <p key={seg.idx} className="text-[13px] text-slate-600">
                  {seg.speaker && <span className="font-semibold text-slate-700">{seg.speaker}: </span>}
                  {seg.text}
                </p>
              ))}
            </div>
          )}
        </div>
      </div>

      {showShip && (
        <ShipDialog config={config} artifact={data} isReship={showShip === 'reship'}
                    onClose={() => setShowShip(false)}
                    onShipped={(r) => { setShowShip(false); setShipResult(r); load('latest'); onShipped?.(); }} />
      )}
    </Shell>
  );
}

function Shell({ onBack, children }: { onBack: () => void; children: React.ReactNode }) {
  return (
    <div className="flex-1 min-h-0 overflow-y-auto bg-slate-50">
      <div className="max-w-5xl mx-auto w-full p-6 md:p-8">
        <button onClick={onBack} data-testid="back-to-event"
                className="flex items-center gap-1.5 text-[13px] font-semibold text-slate-500 hover:text-slate-700 mb-4">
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
      <div className="text-[11px] font-semibold text-slate-400 uppercase tracking-wide mb-1">{label}</div>
      {children}
    </div>
  );
}

function Empty({ children }: { children: React.ReactNode }) {
  return <div className="text-center py-10 text-slate-400 text-[13px]">{children}</div>;
}

function MetaLine({ art }: { art: ArtifactFull['artifact'] }) {
  const meta = art.llm_meta as { engine?: string; model?: string; cost_usd?: number; summary?: { headline?: string; so_what?: string } };
  return (
    <div className="text-[12px] text-slate-500 border-t border-slate-100 pt-3 space-y-1">
      {meta.summary?.headline && <div><span className="font-semibold text-slate-600">Headline:</span> {meta.summary.headline}</div>}
      {meta.summary?.so_what && <div><span className="font-semibold text-slate-600">So what:</span> {meta.summary.so_what}</div>}
      <div className="text-[11px] text-slate-400">
        engine {meta.engine ?? '—'} · model {meta.model ?? '—'}{typeof meta.cost_usd === 'number' ? ` · $${meta.cost_usd.toFixed(2)}` : ''}
      </div>
    </div>
  );
}
