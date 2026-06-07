// Forecast card — renders one grounded, calibrated prediction (P2).
// Shows the calibrated probability vs the base-rate anchor, the cited drivers,
// analogs, leading indicators, "what would change my mind", the so-what, and the
// numbered sources. Honours grounded-or-silent (an "insufficient signal" state).
import { ExternalLink, TrendingUp, TrendingDown, Gauge, Eye, Lightbulb, ShieldQuestion, Dna } from 'lucide-react';
import type { ForecastResult } from './api';

const pct = (p: number | null | undefined) => (p == null ? '—' : `${(p * 100).toFixed(0)}%`);
function band(p: number): string {
  if (p >= 0.5) return 'text-emerald-600';
  if (p >= 0.2) return 'text-amber-600';
  return 'text-rose-600';
}
const CONF_STYLE: Record<string, string> = {
  high: 'bg-emerald-100 text-emerald-700',
  medium: 'bg-amber-100 text-amber-700',
  low: 'bg-slate-200 text-slate-600',
};

export function ForecastCard({ f }: { f: ForecastResult }) {
  if (f.insufficient_signal) {
    return (
      <div className="bg-white border border-slate-200 rounded-xl p-6" data-testid="forecast-card">
        <div className="flex items-center gap-2 text-slate-500">
          <ShieldQuestion className="w-5 h-5" />
          <span className="font-semibold">Insufficient signal</span>
        </div>
        <p className="text-sm text-slate-400 mt-1">
          {f.note || 'Not enough grounded evidence or a matching reference class to forecast this subject.'}
        </p>
      </div>
    );
  }

  // Delta vs the reference-class base rate — the CI read a director wants up front:
  // is this asset out- or under-performing its class, and by how much?
  const delta = f.probability != null && f.base_rate ? f.probability - f.base_rate.p : null;

  return (
    <div className="bg-white border border-slate-200 rounded-xl overflow-hidden" data-testid="forecast-card">
      {/* headline */}
      <div className="p-5 border-b border-slate-100">
        <div className="flex flex-wrap items-center gap-2 mb-2">
          <span className="text-sm font-bold text-slate-800">{f.subject.asset || f.subject.value}</span>
          {f.subject.phase_label && <Chip>{f.subject.phase_label}</Chip>}
          {f.subject.indication && <Chip>{f.subject.indication}</Chip>}
          {f.subject.moa_class && <Chip>{f.subject.moa_class}</Chip>}
          {f.confidence && (
            <span className={`text-[10px] uppercase tracking-wider font-bold px-2 py-0.5 rounded ml-auto ${CONF_STYLE[f.confidence] || CONF_STYLE.low}`}>
              {f.confidence} confidence
            </span>
          )}
        </div>
        <div className="flex items-end gap-4 flex-wrap">
          <div>
            <div className="flex items-baseline gap-2">
              <div className={`text-5xl font-extrabold ${f.probability != null ? band(f.probability) : 'text-slate-400'}`} data-testid="forecast-probability">
                {pct(f.probability)}
              </div>
              {f.confidence_interval && (
                <span className="text-sm font-semibold text-slate-400" data-testid="forecast-band">
                  [{pct(f.confidence_interval.lo)}–{pct(f.confidence_interval.hi)}]
                </span>
              )}
              {delta != null && (
                <span data-testid="forecast-delta"
                  title="Calibrated probability vs the reference-class base rate"
                  className={`text-xs font-bold px-1.5 py-0.5 rounded ${
                    Math.abs(delta) < 0.03 ? 'bg-slate-100 text-slate-500'
                      : delta > 0 ? 'bg-emerald-100 text-emerald-700' : 'bg-rose-100 text-rose-700'}`}>
                  {Math.abs(delta) < 0.03
                    ? 'in line with base rate'
                    : `${delta > 0 ? '+' : '−'}${Math.abs(Math.round(delta * 100))} pts vs base rate`}
                </span>
              )}
            </div>
            <div className="text-xs text-slate-500 mt-0.5">{f.horizon || f.question}</div>
            {f.confidence_interval && f.confidence_interval.drivers.length > 0 && (
              <div className="text-[11px] text-slate-400 mt-0.5">band: {f.confidence_interval.drivers.join('; ')}</div>
            )}
          </div>
          {f.base_rate && (
            <div className="text-xs text-slate-400 mb-1 border-l border-slate-200 pl-4 space-y-0.5">
              <div>base rate <span className="font-bold text-slate-600">{pct(f.base_rate.p)}</span></div>
              {f.model_probability != null && <div>trained model <span className="font-bold text-slate-600">{pct(f.model_probability)}</span></div>}
              {f.llm_probability != null && <div>LLM {pct(f.llm_probability)} · calibrated → <span className="font-bold text-slate-600">{pct(f.probability)}</span></div>}
            </div>
          )}
        </div>
        {f.rationale && <p className="text-sm text-slate-600 mt-3 leading-snug">{f.rationale}</p>}
      </div>

      <div className="p-5 space-y-4">
        {/* drivers */}
        {f.drivers.length > 0 && (
          <Section icon={Gauge} title="What's driving this">
            <div className="space-y-1.5">
              {f.drivers.map((d, i) => (
                <div key={i} className="flex items-start gap-2 text-sm">
                  {d.direction === '+'
                    ? <TrendingUp className="w-4 h-4 text-emerald-500 mt-0.5 shrink-0" />
                    : <TrendingDown className="w-4 h-4 text-rose-500 mt-0.5 shrink-0" />}
                  <span className="text-slate-700">
                    <span className="font-semibold">{d.factor}</span>
                    {d.note ? ` — ${d.note}` : ''}
                    {d.evidence.length > 0 && (
                      <span className="text-brand font-semibold ml-1">{d.evidence.map((e) => `[${e}]`).join('')}</span>
                    )}
                  </span>
                </div>
              ))}
            </div>
          </Section>
        )}

        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          {f.leading_indicators.length > 0 && (
            <Section icon={Eye} title="What to watch">
              <ul className="list-disc list-inside text-sm text-slate-600 space-y-0.5">
                {f.leading_indicators.map((s, i) => <li key={i}>{s}</li>)}
              </ul>
            </Section>
          )}
          {f.analogs.length > 0 && (
            <Section icon={Lightbulb} title="Analogs / precedent">
              <div className="flex flex-wrap gap-1">
                {f.analogs.map((a, i) => (
                  <span key={i} className="text-[11px] bg-slate-100 text-slate-600 rounded px-2 py-0.5">{a}</span>
                ))}
              </div>
            </Section>
          )}
        </div>

        {f.what_would_change_my_mind && (
          <div className="text-xs text-slate-500 bg-slate-50 rounded-lg px-3 py-2">
            <span className="font-bold uppercase tracking-wider text-slate-400">What would change my mind: </span>
            {f.what_would_change_my_mind}
          </div>
        )}

        {f.so_what && (
          <div className="text-sm bg-brand-50/50 border border-brand-100 rounded-lg px-3 py-2 text-slate-700">
            <span className="font-bold text-brand">So what for my assets: </span>{f.so_what}
          </div>
        )}

        {f.class_readthrough && f.class_readthrough.class_success_rate != null && (
          <div className="text-sm bg-violet-50/60 border border-violet-100 rounded-lg px-3 py-2 text-slate-700" data-testid="forecast-readthrough">
            <span className="font-bold text-violet-700">Class read-through ({f.class_readthrough.moa_class}): </span>
            {f.class_readthrough.note}
          </div>
        )}

        {f.biology && f.biology.top_targets.length > 0 && (
          <div>
            <h4 className="text-[10px] uppercase tracking-wider text-slate-400 font-bold mb-1.5 flex items-center gap-1.5">
              <Dna className="w-3.5 h-3.5 text-brand" /> Genetic evidence — {f.biology.disease}
            </h4>
            <div className="flex flex-wrap gap-1">
              {f.biology.top_targets.slice(0, 8).map((t) => (
                <span key={t.symbol} className="text-[11px] bg-violet-50 text-violet-700 rounded px-2 py-0.5" title={`association score ${t.score}`}>
                  {t.symbol} <span className="text-violet-400">{t.score.toFixed(2)}</span>
                </span>
              ))}
            </div>
            <a href={f.biology.url} target="_blank" rel="noreferrer" className="text-[11px] text-slate-400 hover:text-brand mt-1 inline-block">
              {f.biology.source} →
            </a>
          </div>
        )}

        {/* sources */}
        {f.sources.length > 0 && (
          <div>
            <h4 className="text-[10px] uppercase tracking-wider text-slate-400 font-bold mb-1">Sources</h4>
            <div className="space-y-0.5">
              {f.sources.map((s) => (
                <a key={s.n} href={s.url} target="_blank" rel="noreferrer"
                  className="flex items-start gap-1.5 text-xs text-slate-500 hover:text-brand">
                  <span className="font-bold text-brand shrink-0">[{s.n}]</span>
                  <span className="truncate">{s.title}</span>
                  <ExternalLink className="w-3 h-3 text-slate-300 mt-0.5 shrink-0" />
                </a>
              ))}
            </div>
          </div>
        )}

        {f.base_rate && (
          <p className="text-[11px] text-slate-400 leading-snug">
            Base rate: {f.base_rate.basis}. Source: {f.base_rate.citation}
          </p>
        )}
      </div>
    </div>
  );
}

function Chip({ children }: { children: React.ReactNode }) {
  return <span className="text-[10px] uppercase tracking-wider font-bold bg-slate-100 text-slate-600 px-2 py-0.5 rounded">{children}</span>;
}

function Section({ icon: Icon, title, children }: { icon: typeof Gauge; title: string; children: React.ReactNode }) {
  return (
    <div>
      <h4 className="text-[11px] uppercase tracking-wider text-slate-400 font-bold mb-1.5 flex items-center gap-1.5">
        <Icon className="w-3.5 h-3.5 text-brand" /> {title}
      </h4>
      {children}
    </div>
  );
}
