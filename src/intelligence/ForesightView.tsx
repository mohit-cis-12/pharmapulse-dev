// Foresight — the ask-anything agent + scenario simulator (P5, the H3 frontier).
import { useEffect, useState } from 'react';
import ReactMarkdown from 'react-markdown';
import { Loader2, Brain, Sparkles, GitBranch, ExternalLink, Crosshair, AlertTriangle, Bell } from 'lucide-react';
import { useAuth } from '../auth/AuthContext';
import {
  foresightAsk, foresightScenario, foresightPosition, foresightThreats, foresightScan,
  type ForesightAnswer, type ScenarioResult, type Position, type Threat,
} from './api';
import { ForecastCard } from './ForecastCard';

const INTENT_STYLE: Record<string, string> = {
  forecast: 'bg-emerald-100 text-emerald-700',
  scenario: 'bg-violet-100 text-violet-700',
  narrative: 'bg-sky-100 text-sky-700',
};

function Sources({ sources }: { sources: ForesightAnswer['sources'] }) {
  if (!sources || sources.length === 0) return null;
  return (
    <div className="mt-3">
      <h4 className="text-[10px] uppercase tracking-wider text-slate-400 font-bold mb-1">Sources</h4>
      <div className="space-y-0.5">
        {sources.map((s) => (
          <a key={s.n} href={s.url} target="_blank" rel="noreferrer"
            className="flex items-start gap-1.5 text-xs text-slate-500 hover:text-brand">
            <span className="font-bold text-brand shrink-0">[{s.n}]</span>
            <span className="truncate">{s.title}</span>
            <ExternalLink className="w-3 h-3 text-slate-300 mt-0.5 shrink-0" />
          </a>
        ))}
      </div>
    </div>
  );
}

export function ForesightView({ indication }: { indication: string }) {
  return (
    <div data-testid="foresight-view" className="space-y-8">
      <PositionWatch />
      <AskAgent />
      <ScenarioSimulator indication={indication} />
    </div>
  );
}

// ── Position watch + ahead-of-time alerting (T3) ─────────────────────────────────
function impactColor(i: number): string {
  if (i >= 0.7) return 'bg-rose-100 text-rose-700';
  if (i >= 0.5) return 'bg-amber-100 text-amber-700';
  return 'bg-slate-100 text-slate-600';
}

function PositionWatch() {
  const { isAdmin } = useAuth();
  const [data, setData] = useState<{ my_assets: string[]; threats: Record<string, Threat[]> } | null>(null);
  const [positions, setPositions] = useState<Record<string, Position>>({});
  const [loading, setLoading] = useState(true);
  const [scanning, setScanning] = useState(false);
  const [scanMsg, setScanMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = async () => {
    setLoading(true);
    try {
      const t = await foresightThreats();
      setData(t);
      const pos: Record<string, Position> = {};
      for (const a of t.my_assets.slice(0, 3)) {
        try { pos[a] = await foresightPosition(a); } catch { /* skip */ }
      }
      setPositions(pos);
      setError(null);
    } catch (e) { setError((e as Error).message); }
    finally { setLoading(false); }
  };
  useEffect(() => { void load(); }, []);

  const doScan = async () => {
    setScanning(true); setScanMsg(null);
    try { const r = await foresightScan(); setScanMsg(`Emitted ${r.emitted} threat alert(s) to the bell.`); }
    catch (e) { setError((e as Error).message); }
    finally { setScanning(false); }
  };

  return (
    <div data-testid="position-watch">
      <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
        <div className="flex items-center gap-2">
          <h2 className="text-sm font-bold text-slate-700 flex items-center gap-1.5">
            <Crosshair className="w-4 h-4 text-brand" /> Position watch
          </h2>
          <span className="text-xs text-slate-400">your assets' standing + upcoming competitor threats (ahead-of-time)</span>
        </div>
        {isAdmin && (
          <button onClick={() => void doScan()} disabled={scanning} data-testid="position-scan"
            className="flex items-center gap-1.5 px-3 py-1.5 rounded-md text-xs font-bold border border-brand-100 text-brand hover:bg-brand-50 disabled:opacity-50">
            <Bell className={`w-3.5 h-3.5 ${scanning ? 'animate-pulse' : ''}`} /> {scanning ? 'Scanning…' : 'Emit threat alerts'}
          </button>
        )}
      </div>
      {scanMsg && <div className="text-xs text-emerald-700 bg-emerald-50 border border-emerald-200 rounded-md px-3 py-2 mb-3">{scanMsg}</div>}
      {error && <div className="text-xs text-red-600 bg-red-50 border border-red-200 rounded-md px-3 py-2 mb-3">{error}</div>}

      {loading ? (
        <div className="flex items-center justify-center py-10"><Loader2 className="w-5 h-5 animate-spin text-brand" /></div>
      ) : !data || data.my_assets.length === 0 ? (
        <div className="text-center text-sm text-slate-400 bg-white border border-slate-200 rounded-xl p-6">
          Set your programs in <span className="font-semibold text-slate-600">So What? → My Assets</span> to watch their competitive position.
        </div>
      ) : (
        <div className="space-y-3">
          {data.my_assets.map((a) => {
            const pos = positions[a];
            const threats = (data.threats[a] || []).slice(0, 5);
            return (
              <div key={a} className="bg-white border border-slate-200 rounded-xl p-4">
                <div className="flex items-center gap-2 mb-2">
                  <span className="font-bold text-slate-800">{a}</span>
                  {pos && pos.rank != null && (
                    <span className="text-[11px] font-semibold text-brand bg-brand-50 px-2 py-0.5 rounded">
                      rank {pos.rank}/{pos.total} in {pos.indication || '—'}
                    </span>
                  )}
                  {pos && pos.ahead_of.length > 0 && (
                    <span className="text-[11px] text-rose-500">ahead of you: {pos.ahead_of.slice(0, 3).join(', ')}</span>
                  )}
                  {pos && pos.behind.length > 0 && (
                    <span className="text-[11px] text-emerald-600" data-testid="position-behind">you lead: {pos.behind.slice(0, 3).join(', ')}</span>
                  )}
                </div>
                {threats.length === 0 ? (
                  <p className="text-xs text-slate-400">No upcoming competitor catalysts in the watch window.</p>
                ) : (
                  <div className="space-y-1.5">
                    {threats.map((t, i) => (
                      <div key={i} className="flex items-start gap-2 text-sm">
                        <span className={`text-[10px] uppercase tracking-wider font-bold px-1.5 py-0.5 rounded shrink-0 ${impactColor(t.impact)}`}>
                          in {t.days_out}d
                        </span>
                        <AlertTriangle className="w-3.5 h-3.5 text-amber-500 mt-0.5 shrink-0" />
                        <span className="text-slate-700 min-w-0">
                          <span className="font-semibold">{t.competitor || 'Competitor'}</span>
                          {' — '}{t.url ? <a href={t.url} target="_blank" rel="noreferrer" className="hover:text-brand inline-flex items-center gap-1">{t.catalyst}<ExternalLink className="w-3 h-3 text-slate-300" /></a> : t.catalyst}
                          <span className="text-[11px] text-slate-400"> · {t.type.replace('_', ' ')} · {t.event_date}</span>
                        </span>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}

function AskAgent() {
  const [q, setQ] = useState('');
  const [res, setRes] = useState<ForesightAnswer | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const run = async () => {
    if (!q.trim()) return;
    setLoading(true); setError(null);
    try { setRes(await foresightAsk(q.trim())); }
    catch (e) { setError((e as Error).message); }
    finally { setLoading(false); }
  };

  return (
    <div>
      <div className="flex items-center gap-2 mb-2">
        <h2 className="text-sm font-bold text-slate-700 flex items-center gap-1.5">
          <Brain className="w-4 h-4 text-brand" /> Ask the foresight agent
        </h2>
        <span className="text-xs text-slate-400">it routes to a forecast, a scenario, or the archive — grounded & cited</span>
      </div>
      <div className="flex items-center gap-2 mb-3">
        <input value={q} onChange={(e) => setQ(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter') void run(); }}
          data-testid="foresight-ask-input"
          placeholder="e.g. What's the probability efruxifermin is approved in MASH? · What if Lilly's orforglipron wins?"
          className="flex-1 bg-white border border-slate-200 rounded-lg px-3 py-2 text-sm outline-none focus:ring-2 focus:ring-brand-100" />
        <button onClick={() => void run()} disabled={loading || !q.trim()} data-testid="foresight-ask-run"
          className="flex items-center gap-1.5 px-4 py-2 rounded-lg text-sm font-bold bg-brand text-white hover:bg-brand-dark disabled:opacity-50">
          {loading ? <Loader2 className="w-4 h-4 animate-spin" /> : <Sparkles className="w-4 h-4" />} Ask
        </button>
      </div>
      {error && <div className="text-xs text-red-600 bg-red-50 border border-red-200 rounded-md px-3 py-2 mb-3">{error}</div>}
      {res && (
        <div className="bg-white border border-slate-200 rounded-xl p-4" data-testid="foresight-answer">
          <div className="flex items-center gap-2 mb-2">
            <span className={`text-[10px] uppercase tracking-wider font-bold px-2 py-0.5 rounded ${INTENT_STYLE[res.intent] || INTENT_STYLE.narrative}`}>
              {res.intent}
            </span>
            {res.route?.subject && <span className="text-xs text-slate-400">{res.route.subject}</span>}
          </div>
          {res.forecast && !res.forecast.insufficient_signal ? (
            <ForecastCard f={res.forecast} />
          ) : (
            <div className="prose prose-sm prose-slate max-w-none">
              <ReactMarkdown>{res.answer}</ReactMarkdown>
            </div>
          )}
          {!res.forecast && <Sources sources={res.sources} />}
        </div>
      )}
    </div>
  );
}

function ScenarioSimulator({ indication }: { indication: string }) {
  const [asset, setAsset] = useState('');
  const [event, setEvent] = useState('');
  const [res, setRes] = useState<ScenarioResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const run = async () => {
    if (!asset.trim()) return;
    setLoading(true); setError(null);
    try { setRes(await foresightScenario(asset.trim(), event.trim())); }
    catch (e) { setError((e as Error).message); }
    finally { setLoading(false); }
  };

  return (
    <div>
      <div className="flex items-center gap-2 mb-2">
        <h2 className="text-sm font-bold text-slate-700 flex items-center gap-1.5">
          <GitBranch className="w-4 h-4 text-brand" /> Scenario simulator
        </h2>
        <span className="text-xs text-slate-400">"what if" → read-through to your assets, grounded in the graph + corpus</span>
      </div>
      <div className="flex flex-wrap items-center gap-2 mb-3">
        <input value={asset} onChange={(e) => setAsset(e.target.value)} data-testid="scenario-asset"
          placeholder={`Competitor asset in ${indication} — e.g. orforglipron`}
          className="flex-1 min-w-[180px] bg-white border border-slate-200 rounded-lg px-3 py-2 text-sm outline-none focus:ring-2 focus:ring-brand-100" />
        <input value={event} onChange={(e) => setEvent(e.target.value)} data-testid="scenario-event"
          placeholder="Hypothetical event — e.g. approved, Phase 3 fails"
          className="flex-1 min-w-[180px] bg-white border border-slate-200 rounded-lg px-3 py-2 text-sm outline-none focus:ring-2 focus:ring-brand-100" />
        <button onClick={() => void run()} disabled={loading || !asset.trim()} data-testid="scenario-run"
          className="flex items-center gap-1.5 px-4 py-2 rounded-lg text-sm font-bold bg-brand text-white hover:bg-brand-dark disabled:opacity-50">
          {loading ? <Loader2 className="w-4 h-4 animate-spin" /> : <GitBranch className="w-4 h-4" />} Run scenario
        </button>
      </div>
      {error && <div className="text-xs text-red-600 bg-red-50 border border-red-200 rounded-md px-3 py-2 mb-3">{error}</div>}
      {res && (
        <div className="bg-white border border-slate-200 rounded-xl p-4" data-testid="scenario-result">
          {res.competitors && res.competitors.length > 0 && (
            <div className="flex flex-wrap gap-1 mb-3">
              <span className="text-[10px] uppercase tracking-wider text-slate-400 font-bold mr-1">competitors</span>
              {res.competitors.map((c) => (
                <span key={c} className="text-[11px] bg-slate-100 text-slate-600 rounded px-2 py-0.5">{c}</span>
              ))}
            </div>
          )}
          <div className="prose prose-sm prose-slate max-w-none">
            <ReactMarkdown>{res.markdown}</ReactMarkdown>
          </div>
          <Sources sources={res.sources} />
        </div>
      )}
    </div>
  );
}
