// PoS forecast card (P045 S002 / P025 S015) — probability of success for one
// trial, never a bare point: big calibrated percent + uncertainty band, the
// reference class it's anchored on (label, n, base rate, CI), a collapsible
// "Why this number" attribution view, and the model's calibration track record.
// Quietly absent (no error styling) when the backend has no forecast (404).
import { useEffect, useState } from 'react';
import { AlertTriangle, ChevronDown, ChevronRight, Gauge, Loader2 } from 'lucide-react';
import { getTrialForecast, type TrialForecast } from './api';

const pct = (p: number) => `${(p * 100).toFixed(0)}%`;

// Same probability color bands as intelligence/ForecastCard — keep the read consistent.
function band(p: number): string {
  if (p >= 0.5) return 'text-emerald-600';
  if (p >= 0.2) return 'text-amber-600';
  return 'text-rose-600';
}

export function TrialForecastCard({ nct }: { nct: string }) {
  const [data, setData] = useState<TrialForecast | null>(null);
  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState(false);
  const [whyOpen, setWhyOpen] = useState(false);

  useEffect(() => {
    let alive = true;
    setLoading(true);
    setFailed(false);
    setData(null);
    setWhyOpen(false);
    getTrialForecast(nct)
      .then((d) => { if (alive) setData(d); })
      .catch(() => { if (alive) setFailed(true); }) // 404 or any error → quiet empty state
      .finally(() => { if (alive) setLoading(false); });
    return () => { alive = false; };
  }, [nct]);

  const rc = data?.reference_class;
  const top = data
    ? [...data.feature_attributions]
        .sort((a, b) => Math.abs(b.contribution) - Math.abs(a.contribution))
        .slice(0, 5)
    : [];
  const maxAbs = Math.max(...top.map((a) => Math.abs(a.contribution)), 1e-9);

  return (
    <div className="bg-white border border-slate-200 rounded-xl p-4" data-testid="trial-forecast-card">
      <h3 className="text-sm font-bold text-slate-700 mb-3 flex items-center gap-1.5">
        <Gauge className="w-4 h-4 text-brand" /> Probability of success
      </h3>

      {loading ? (
        <div className="flex items-center justify-center py-8"><Loader2 className="w-5 h-5 animate-spin text-brand" /></div>
      ) : failed || !data || !rc ? (
        <p className="text-sm text-slate-400" data-testid="trial-forecast-empty">No forecast available for this trial.</p>
      ) : (
        <>
          {/* headline: probability + uncertainty band — never a bare point */}
          <div className="flex items-baseline gap-2 flex-wrap">
            <span className={`text-4xl font-extrabold ${band(data.probability)}`} data-testid="trial-forecast-probability">
              {pct(data.probability)}
            </span>
            <span className="text-sm font-semibold text-slate-400" data-testid="trial-forecast-band"
              title="Uncertainty band — the forecast is a range, not a point">
              ({pct(data.uncertainty.low)}–{pct(data.uncertainty.high)})
            </span>
          </div>

          {/* the reference class the number is anchored on */}
          <p className="text-xs text-slate-500 mt-1" data-testid="trial-forecast-refclass"
            title={rc.backoff_level > 0
              ? `Reference class backed off ${rc.backoff_level} level${rc.backoff_level === 1 ? '' : 's'} to find enough comparable trials`
              : undefined}>
            <span className="font-semibold text-slate-600">{rc.label}</span>
            {' — '}n={rc.n}, base rate {pct(rc.rate)} (CI {pct(rc.ci_low)}–{pct(rc.ci_high)})
          </p>

          {data.method === 'reference_class_fallback' && (
            <div className="flex items-start gap-1.5 text-xs text-amber-700 bg-amber-50 border border-amber-200 rounded-md px-2.5 py-1.5 mt-2"
              data-testid="trial-forecast-coldstart">
              <AlertTriangle className="w-3.5 h-3.5 mt-0.5 shrink-0" />
              Cold start — showing reference-class base rate
            </div>
          )}

          {/* collapsible attributions */}
          {top.length > 0 && (
            <div className="mt-3">
              <button onClick={() => setWhyOpen((v) => !v)} data-testid="trial-forecast-why-toggle"
                className="flex items-center gap-1 text-xs font-bold text-slate-500 hover:text-brand">
                {whyOpen ? <ChevronDown className="w-3.5 h-3.5" /> : <ChevronRight className="w-3.5 h-3.5" />}
                Why this number
              </button>
              {whyOpen && (
                <div className="mt-2 space-y-1.5" data-testid="trial-forecast-attributions">
                  {top.map((a, i) => {
                    const pos = a.contribution >= 0;
                    return (
                      <div key={`${a.feature}-${i}`} className="text-xs">
                        <div className="flex items-center justify-between gap-2 mb-0.5">
                          <span className="text-slate-600 truncate" title={`value ${a.value ?? '—'} · weight ${a.weight}`}>
                            {a.feature}
                          </span>
                          <span className={`font-semibold tabular-nums shrink-0 ${pos ? 'text-emerald-600' : 'text-rose-600'}`}>
                            {pos ? '+' : '−'}{Math.abs(a.contribution).toFixed(2)}
                          </span>
                        </div>
                        <div className="h-1.5 bg-slate-100 rounded-full overflow-hidden">
                          <div className={`h-full rounded-full ${pos ? 'bg-emerald-500' : 'bg-rose-500'}`}
                            style={{ width: `${(Math.abs(a.contribution) / maxAbs) * 100}%` }} />
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          )}

          {/* footer: calibration chip + model provenance */}
          <div className="mt-3 pt-3 border-t border-slate-100 flex items-center gap-2 flex-wrap">
            {data.track_record && (
              <span className="text-[11px] font-semibold bg-slate-100 text-slate-600 rounded px-2 py-0.5"
                data-testid="trial-forecast-calibration"
                title={data.track_record.last_resolved_at ? `Last resolved ${data.track_record.last_resolved_at}` : undefined}>
                Calibration: Brier {data.track_record.brier.toFixed(3)} over {data.track_record.n_resolved} resolved
              </span>
            )}
            <span className="text-[11px] text-slate-400 ml-auto">model {data.model_version}</span>
          </div>
        </>
      )}
    </div>
  );
}
