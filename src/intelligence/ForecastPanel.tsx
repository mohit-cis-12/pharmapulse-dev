// Forecast — base-rate priors / the transparent reference class (P1).
// The forecasting "anchor" the analyst sees before any LLM reasoning: published
// phase-transition odds + therapy-area benchmark + biomarker uplift, plus what
// we've actually observed in our own coverage. Every number cites its source.
import { useEffect, useState } from 'react';
import { Loader2, Gauge, TrendingUp, FlaskConical, Microscope, Activity, Sparkles, Award, RefreshCw } from 'lucide-react';
import {
  getPriors, getPriorsTable, predictOutcome, getTrackRecord, runBacktest, runResolve,
  trainModel, getModelInfo, pendingPredictions, resolvePrediction,
  type ReferenceClass, type PriorRow, type ForecastResult, type TrackRecord, type ModelInfo,
  type PendingPrediction,
} from './api';
import { ForecastCard } from './ForecastCard';
import { useAuth } from '../auth/AuthContext';

const PHASES = [1, 2, 3, 4];
const pct = (p: number | null | undefined) => (p == null ? '—' : `${(p * 100).toFixed(1)}%`);

function bandColor(p: number): string {
  if (p >= 0.5) return 'text-emerald-600';
  if (p >= 0.2) return 'text-amber-600';
  return 'text-rose-600';
}

export function ForecastPanel({ indication, initialAsset }: { indication: string; initialAsset?: string | null }) {
  const [phase, setPhase] = useState(3);
  const [moa, setMoa] = useState('');
  const [biomarker, setBiomarker] = useState(false);
  const [data, setData] = useState<ReferenceClass | null>(null);
  const [ladder, setLadder] = useState<PriorRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    void (async () => {
      try { setLadder((await getPriorsTable()).priors.filter((r) => r.kind === 'transition')); }
      catch { /* ladder is optional */ }
    })();
  }, []);

  const load = async (pOver?: number, mOver?: string) => {
    setLoading(true);
    setError(null);
    try {
      setData(await getPriors({ phase: pOver ?? phase, indication, moa: (mOver ?? moa).trim() || undefined, biomarker }));
    } catch (e) { setError((e as Error).message); }
    finally { setLoading(false); }
  };
  useEffect(() => { void load(); /* eslint-disable-next-line */ }, [phase, indication, biomarker]);

  // When a prediction resolves, sync the base-rate reference class to that asset's
  // phase + mechanism so the anchor below matches what was just forecasted.
  const syncRefClass = (s: ForecastResult['subject']) => {
    const rank = s.phase_label ? parseInt(String(s.phase_label).replace(/\D/g, ''), 10) : NaN;
    const p = rank >= 1 && rank <= 4 ? rank : undefined;
    if (p) setPhase(p);
    if (s.moa_class) setMoa(s.moa_class);
    void load(p, s.moa_class || undefined);
  };

  return (
    <div data-testid="forecast-panel">
      <PredictSection indication={indication} initialAsset={initialAsset} onSubject={syncRefClass} />

      <div className="flex flex-wrap items-center justify-between gap-3 mb-4">
        <div className="flex items-center gap-2">
          <h2 className="text-sm font-bold text-slate-700 flex items-center gap-1.5">
            <Gauge className="w-4 h-4 text-brand" /> Base-rate reference class
          </h2>
          <span className="text-xs text-slate-400">the historical odds the prediction is anchored on</span>
        </div>
      </div>

      {/* inputs */}
      <div className="bg-white border border-slate-200 rounded-xl p-4 mb-4 flex flex-wrap items-center gap-4">
        <div className="flex items-center gap-2">
          <span className="text-xs font-bold text-slate-500 uppercase tracking-wider">Phase</span>
          <div className="flex items-center gap-1 bg-slate-50 border border-slate-200 rounded-lg p-1">
            {PHASES.map((p) => (
              <button key={p} onClick={() => setPhase(p)} data-testid={`forecast-phase-${p}`}
                className={`px-2.5 py-1 rounded-md text-xs font-semibold ${phase === p ? 'bg-brand text-white' : 'text-slate-500 hover:text-brand'}`}>
                {p}
              </button>
            ))}
          </div>
        </div>
        <label className="flex items-center gap-2 text-sm text-slate-600">
          <input type="checkbox" checked={biomarker} onChange={(e) => setBiomarker(e.target.checked)}
            className="accent-brand" data-testid="forecast-biomarker" />
          Uses a selection biomarker
        </label>
        <div className="flex items-center gap-2 flex-1 min-w-[180px]">
          <input value={moa} onChange={(e) => setMoa(e.target.value)} onBlur={() => void load()}
            data-testid="refclass-moa"
            placeholder="Mechanism (optional, e.g. THR-β)"
            className="flex-1 bg-white border border-slate-200 rounded-md px-3 py-1.5 text-sm outline-none focus:ring-2 focus:ring-brand-100" />
        </div>
      </div>

      {error && <div className="text-xs text-red-600 bg-red-50 border border-red-200 rounded-md px-3 py-2 mb-4">{error}</div>}

      {loading ? (
        <div className="flex items-center justify-center py-16"><Loader2 className="w-6 h-6 animate-spin text-brand" /></div>
      ) : data ? (
        <div className="space-y-4">
          {/* headline estimate */}
          <div className="bg-white border border-slate-200 rounded-xl p-5">
            <div className="flex flex-wrap items-center gap-3 mb-3">
              <span className="text-[10px] uppercase tracking-wider font-bold bg-brand-50 text-brand px-2 py-0.5 rounded">
                {data.reference_class.indication}
              </span>
              <span className="text-[10px] uppercase tracking-wider font-bold bg-slate-100 text-slate-600 px-2 py-0.5 rounded">
                {data.reference_class.phase_label}
              </span>
              <span className="text-[10px] uppercase tracking-wider font-bold bg-violet-100 text-violet-700 px-2 py-0.5 rounded">
                {data.reference_class.ta_area}
              </span>
              {data.reference_class.moa_class && (
                <span className="text-[10px] uppercase tracking-wider font-bold bg-slate-100 text-slate-600 px-2 py-0.5 rounded">{data.reference_class.moa_class}</span>
              )}
              {data.reference_class.biomarker && (
                <span className="text-[10px] uppercase tracking-wider font-bold bg-emerald-100 text-emerald-700 px-2 py-0.5 rounded">biomarker-selected</span>
              )}
            </div>
            <div className="flex items-end gap-3">
              <div className={`text-4xl font-extrabold ${bandColor(data.adjusted_estimate.p)}`} data-testid="forecast-estimate">
                {pct(data.adjusted_estimate.p)}
              </div>
              <div className="text-sm text-slate-500 mb-1">estimated likelihood of approval from this stage</div>
            </div>
            <p className="text-xs text-slate-400 mt-1">{data.adjusted_estimate.basis}</p>
          </div>

          {/* three grounded ingredients */}
          <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
            <MetricCard icon={TrendingUp} title="Next transition"
              value={pct(data.next_transition.p)} sub={data.next_transition.label || '—'} />
            <MetricCard icon={Activity} title="LOA from phase"
              value={pct(data.loa_from_phase.p)} sub="cumulative to approval (overall ladder)" />
            <MetricCard icon={Microscope} title={`${data.ta_benchmark.area} benchmark`}
              value={pct(data.ta_benchmark.loa_phase1_ta)}
              sub={`LOA from Phase 1 (overall ${pct(data.ta_benchmark.loa_phase1_overall)} × ${data.ta_benchmark.ta_multiplier}). ${data.ta_benchmark.note || ''}`} />
          </div>

          {/* phase-transition ladder */}
          {ladder.length > 0 && (
            <div className="bg-white border border-slate-200 rounded-xl p-4">
              <h3 className="text-sm font-bold text-slate-700 mb-3 flex items-center gap-1.5">
                <FlaskConical className="w-4 h-4 text-brand" /> Phase-transition ladder (all indications)
              </h3>
              <div className="space-y-2">
                {ladder.sort((a, b) => (a.phase_rank || 0) - (b.phase_rank || 0)).map((r) => {
                  const active = r.phase_rank === data.reference_class.phase_rank;
                  return (
                    <div key={r.prior_key}>
                      <div className="flex items-center justify-between text-xs mb-0.5">
                        <span className={`font-semibold ${active ? 'text-brand' : 'text-slate-600'}`}>
                          {r.label}{active && <span className="ml-1.5 text-[9px] uppercase font-bold text-brand bg-brand-50 px-1 py-0.5 rounded">current</span>}
                        </span>
                        <span className="text-slate-500 font-semibold">{pct(r.p)}</span>
                      </div>
                      <div className="h-2 bg-slate-100 rounded-full overflow-hidden">
                        <div className={`h-full rounded-full ${active ? 'bg-brand' : 'bg-brand/40'}`} style={{ width: `${r.p * 100}%` }} />
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          )}

          {/* observed overlay */}
          <div className="bg-white border border-slate-200 rounded-xl p-4">
            <h3 className="text-sm font-bold text-slate-700 mb-1 flex items-center gap-1.5">
              <Activity className="w-4 h-4 text-brand" /> Observed in our coverage
              {data.observed_in_coverage.note && (
                <span className="text-[9px] uppercase font-bold text-amber-600 bg-amber-50 px-1.5 py-0.5 rounded">{data.observed_in_coverage.note}</span>
              )}
            </h3>
            <p className="text-xs text-slate-400 mb-3">Grounded in this platform's own tracked {data.reference_class.indication} trials.</p>
            <div className="grid grid-cols-2 md:grid-cols-4 gap-3" data-testid="forecast-observed">
              <Stat label="Tracked trials" value={String(data.observed_in_coverage.n_trials)} />
              <Stat label="Terminated" value={`${data.observed_in_coverage.terminated}${data.observed_in_coverage.terminated_rate != null ? ` · ${pct(data.observed_in_coverage.terminated_rate)}` : ''}`} />
              <Stat label="Recruiting" value={String(data.observed_in_coverage.recruiting)} />
              <Stat label="Completion slips" value={String(data.observed_in_coverage.completion_slips)} />
            </div>
          </div>

          <p className="text-[11px] text-slate-400 leading-snug">
            Source: {data.loa_from_phase.citation}
          </p>
        </div>
      ) : null}

      <TrackRecordPanel />
    </div>
  );
}

// ── Prediction track record (P4) — the self-scoring calibration loop ─────────────
function TrackRecordPanel() {
  const { isAdmin } = useAuth();
  const [tr, setTr] = useState<TrackRecord | null>(null);
  const [model, setModel] = useState<ModelInfo | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = async () => {
    try {
      setTr(await getTrackRecord());
      setModel(await getModelInfo().catch(() => null));
    } catch (e) { setError((e as Error).message); }
  };
  useEffect(() => { void load(); }, []);

  const doTrain = async () => {
    setBusy(true); setError(null);
    try { await trainModel(); await load(); } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  };

  const doBacktest = async () => {
    setBusy(true); setError(null);
    try { await runBacktest(); await load(); } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  };
  const doResolve = async () => {
    setBusy(true); setError(null);
    try { await runResolve(); await load(); } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  };

  const pctv = (p: number | null | undefined) => (p == null ? '—' : `${(p * 100).toFixed(0)}%`);

  return (
    <div className="mt-8 pt-6 border-t border-slate-200" data-testid="track-record">
      <div className="flex flex-wrap items-center justify-between gap-3 mb-4">
        <div className="flex items-center gap-2">
          <h2 className="text-sm font-bold text-slate-700 flex items-center gap-1.5">
            <Award className="w-4 h-4 text-brand" /> Prediction track record
          </h2>
          <span className="text-xs text-slate-400">the forecaster, scored against reality</span>
        </div>
        {isAdmin && (
          <div className="flex items-center gap-2">
            <button onClick={() => void doTrain()} disabled={busy} data-testid="train-model"
              className="flex items-center gap-1.5 px-3 py-1.5 rounded-md text-xs font-bold border border-brand-100 text-brand hover:bg-brand-50 disabled:opacity-50">
              <RefreshCw className={`w-3.5 h-3.5 ${busy ? 'animate-spin' : ''}`} /> Train model
            </button>
            <button onClick={() => void doBacktest()} disabled={busy} data-testid="backtest-run"
              className="flex items-center gap-1.5 px-3 py-1.5 rounded-md text-xs font-bold border border-brand-100 text-brand hover:bg-brand-50 disabled:opacity-50">
              <RefreshCw className={`w-3.5 h-3.5 ${busy ? 'animate-spin' : ''}`} /> Run backtest
            </button>
            <button onClick={() => void doResolve()} disabled={busy}
              className="flex items-center gap-1.5 px-3 py-1.5 rounded-md text-xs font-bold border border-slate-200 text-slate-500 hover:bg-slate-50 disabled:opacity-50">
              Resolve live
            </button>
          </div>
        )}
      </div>

      {model && model.trained && (
        <p className="text-xs text-slate-500 mb-3" data-testid="model-info">
          Trained outcome model: n={model.n_train}, train Brier {model.train_brier}, accuracy {model.train_acc != null ? `${(model.train_acc * 100).toFixed(0)}%` : '—'} — ensembled into every forecast's anchor.
        </p>
      )}

      <PendingResolve />

      {error && <div className="text-xs text-red-600 bg-red-50 border border-red-200 rounded-md px-3 py-2 mb-3">{error}</div>}

      {!tr ? (
        <div className="flex items-center justify-center py-10"><Loader2 className="w-5 h-5 animate-spin text-brand" /></div>
      ) : tr.resolved === 0 ? (
        <div className="text-center text-sm text-slate-400 bg-white border border-slate-200 rounded-xl p-8">
          {tr.note || 'No resolved predictions yet.'}{' '}
          {isAdmin && <>Hit <span className="font-semibold text-slate-600">Run backtest</span> to score the base-rate model on resolved trials.</>}
          <div className="text-xs text-slate-400 mt-1">{tr.pending} pending · {tr.total} logged</div>
        </div>
      ) : (
        <div className="space-y-4">
          <div className="grid grid-cols-2 md:grid-cols-4 gap-3" data-testid="track-record-scorecard">
            <ScoreStat label="Brier score" value={tr.brier != null ? tr.brier.toFixed(3) : '—'} hint="lower is better" />
            <ScoreStat label="Calibration gap"
              value={tr.calibration_gap != null ? `${tr.calibration_gap > 0 ? '+' : ''}${(tr.calibration_gap * 100).toFixed(0)} pts` : '—'}
              hint={tr.calibration_gap != null ? (tr.calibration_gap > 0 ? 'prior under-predicts' : tr.calibration_gap < 0 ? 'prior over-predicts' : 'well-calibrated') : 'observed − predicted'} />
            <ScoreStat label="Resolved" value={`${tr.resolved}`} hint={`${tr.pending} pending`} />
            <ScoreStat label="Observed advance rate" value={pctv(tr.base_outcome_rate)} hint="in tracked set" />
          </div>
          {tr.calibration_gap != null && Math.abs(tr.calibration_gap) >= 0.05 && (
            <p className="text-xs text-slate-500 bg-slate-50 rounded-lg px-3 py-2">
              The literature prior {tr.calibration_gap > 0 ? 'under' : 'over'}-predicts advancement for the tracked competitive set
              by {Math.abs(tr.calibration_gap * 100).toFixed(0)} pts — expected, since the watchlist is enriched for advancing
              assets (selection bias). The calibration loop recalibrates as live approval/readout outcomes resolve.
            </p>
          )}

          {tr.reliability.length > 0 && (
            <div className="bg-white border border-slate-200 rounded-xl p-4">
              <h3 className="text-sm font-bold text-slate-700 mb-1">Reliability diagram</h3>
              <p className="text-xs text-slate-400 mb-3">Predicted probability vs observed outcome rate per bin — a calibrated forecaster tracks the diagonal.</p>
              <div className="space-y-2">
                {tr.reliability.map((b) => (
                  <div key={b.bin}>
                    <div className="flex items-center justify-between text-xs mb-0.5">
                      <span className="font-semibold text-slate-600">{b.bin} <span className="text-slate-400 font-normal">(n={b.n})</span></span>
                      <span className="text-slate-500">predicted {pctv(b.mean_predicted)} · observed {pctv(b.observed_rate)}</span>
                    </div>
                    <div className="relative h-3 bg-slate-100 rounded-full overflow-hidden">
                      <div className="absolute h-full bg-slate-300/70" style={{ width: `${b.mean_predicted * 100}%` }} title="predicted" />
                      <div className="absolute h-full bg-brand rounded-full" style={{ width: `${b.observed_rate * 100}%`, opacity: 0.65 }} title="observed" />
                    </div>
                  </div>
                ))}
              </div>
              <div className="flex items-center gap-4 mt-3 text-[11px] text-slate-400">
                <span className="flex items-center gap-1"><span className="w-3 h-2 bg-slate-300 rounded-sm inline-block" /> predicted</span>
                <span className="flex items-center gap-1"><span className="w-3 h-2 bg-brand/65 rounded-sm inline-block" /> observed</span>
              </div>
            </div>
          )}

          {tr.outcome_definition && (
            <p className="text-[11px] text-slate-400 leading-snug">{tr.outcome_definition}</p>
          )}
        </div>
      )}
    </div>
  );
}

// Analyst-in-the-loop (T4): resolve pending live predictions → scores Brier.
function PendingResolve() {
  const [rows, setRows] = useState<PendingPrediction[]>([]);
  const [busy, setBusy] = useState(false);

  const load = async () => {
    try { setRows((await pendingPredictions()).predictions); } catch { /* ignore */ }
  };
  useEffect(() => { void load(); }, []);

  const resolve = async (id: string, outcome: number) => {
    setBusy(true);
    try { await resolvePrediction(id, outcome); await load(); } catch { /* ignore */ }
    finally { setBusy(false); }
  };

  if (rows.length === 0) return null;
  return (
    <div className="bg-white border border-slate-200 rounded-xl p-4 mb-4" data-testid="pending-resolve">
      <h3 className="text-sm font-bold text-slate-700 mb-1">Resolve outcomes <span className="text-xs font-normal text-slate-400">— analyst-in-the-loop; feeds the track record</span></h3>
      <div className="divide-y divide-slate-100">
        {rows.slice(0, 8).map((r) => (
          <div key={r.id} className="flex items-center gap-3 py-2">
            <div className="flex-1 min-w-0">
              <span className="text-sm font-semibold text-slate-700">{r.subject_value}</span>
              <span className="text-xs text-slate-400 ml-2 truncate">{r.horizon || r.question}{r.probability != null ? ` · predicted ${(r.probability * 100).toFixed(0)}%` : ''}</span>
            </div>
            <button onClick={() => void resolve(r.id, 1)} disabled={busy} data-testid="resolve-yes"
              className="px-2.5 py-1 rounded-md text-xs font-bold border border-emerald-200 text-emerald-700 hover:bg-emerald-50 disabled:opacity-50">Happened</button>
            <button onClick={() => void resolve(r.id, 0)} disabled={busy}
              className="px-2.5 py-1 rounded-md text-xs font-bold border border-rose-200 text-rose-700 hover:bg-rose-50 disabled:opacity-50">Didn't</button>
          </div>
        ))}
      </div>
    </div>
  );
}

function ScoreStat({ label, value, hint, good }: { label: string; value: string; hint?: string; good?: boolean }) {
  return (
    <div className="bg-white border border-slate-200 rounded-xl p-3">
      <div className="text-[10px] uppercase tracking-wider text-slate-400 font-bold">{label}</div>
      <div className={`text-2xl font-extrabold ${good === true ? 'text-emerald-600' : good === false ? 'text-rose-600' : 'text-slate-800'}`}>{value}</div>
      {hint && <div className="text-[11px] text-slate-400">{hint}</div>}
    </div>
  );
}

// ── Predict outcome (P2) — the grounded, calibrated forecast for one asset ──────
function PredictSection({ indication, initialAsset, onSubject }:
  { indication: string; initialAsset?: string | null; onSubject?: (s: ForecastResult['subject']) => void }) {
  const [asset, setAsset] = useState('');
  const [result, setResult] = useState<ForecastResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const run = async (override?: string) => {
    const a = (override ?? asset).trim();
    if (!a) return;
    setLoading(true);
    setError(null);
    try {
      const r = await predictOutcome({ subject_type: 'asset', subject_value: a, days: 120 });
      setResult(r);
      if (r?.subject?.found && onSubject) onSubject(r.subject);
    } catch (e) { setError((e as Error).message); }
    finally { setLoading(false); }
  };

  // Deep-link from another tab ("Forecast this" on a Landscape row): prefill + run.
  useEffect(() => {
    if (initialAsset && initialAsset.trim()) { setAsset(initialAsset); void run(initialAsset); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initialAsset]);

  return (
    <div className="mb-6">
      <div className="flex items-center gap-2 mb-3">
        <h2 className="text-sm font-bold text-slate-700 flex items-center gap-1.5">
          <Sparkles className="w-4 h-4 text-brand" /> Predict an outcome
        </h2>
        <span className="text-xs text-slate-400">grounded, calibrated, cited — anchored on the base rate below</span>
      </div>
      <div className="flex items-center gap-2 mb-4">
        <input value={asset} onChange={(e) => setAsset(e.target.value)}
          onKeyDown={(e) => { if (e.key === 'Enter') void run(); }}
          data-testid="predict-input"
          placeholder={`Asset to forecast in ${indication} — e.g. resmetirom, efruxifermin, survodutide`}
          className="flex-1 bg-white border border-slate-200 rounded-lg px-3 py-2 text-sm outline-none focus:ring-2 focus:ring-brand-100" />
        <button onClick={() => void run()} disabled={loading || !asset.trim()} data-testid="predict-run"
          className="flex items-center gap-1.5 px-4 py-2 rounded-lg text-sm font-bold bg-brand text-white hover:bg-brand-dark disabled:opacity-50">
          {loading ? <Loader2 className="w-4 h-4 animate-spin" /> : <Sparkles className="w-4 h-4" />}
          {loading ? 'Forecasting…' : 'Predict outcome'}
        </button>
      </div>
      {error && <div className="text-xs text-red-600 bg-red-50 border border-red-200 rounded-md px-3 py-2 mb-3">{error}</div>}
      {result && <ForecastCard f={result} />}
    </div>
  );
}

function MetricCard({ icon: Icon, title, value, sub }:
  { icon: typeof Gauge; title: string; value: string; sub: string }) {
  return (
    <div className="bg-white border border-slate-200 rounded-xl p-4">
      <div className="flex items-center gap-1.5 text-[11px] uppercase tracking-wider text-slate-400 font-bold mb-1">
        <Icon className="w-3.5 h-3.5 text-brand" /> {title}
      </div>
      <div className="text-2xl font-extrabold text-slate-800">{value}</div>
      <div className="text-xs text-slate-400 mt-0.5 leading-snug">{sub}</div>
    </div>
  );
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div className="bg-slate-50 rounded-lg px-3 py-2">
      <div className="text-[10px] uppercase tracking-wider text-slate-400 font-bold">{label}</div>
      <div className="text-lg font-bold text-slate-700">{value}</div>
    </div>
  );
}
