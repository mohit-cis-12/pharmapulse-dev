// Investigator/KOL function page (P020/P027) — one principal investigator,
// CT.gov-PI-only per product decision: header (name, affiliation, trial count /
// max phase / centrality chips), the trials they lead and their co-investigator
// network. Layout and loading/error idioms follow trials/TrialPage.tsx.
import { useEffect, useState, type ReactNode } from 'react';
import { ArrowLeft, Building2, ExternalLink, Loader2, Microscope, Users } from 'lucide-react';
import { getInvestigator, type InvestigatorPageData } from './api';

// "ACTIVE_NOT_RECRUITING" → "Active not recruiting"
function prettyStatus(v: string): string {
  const s = v.replaceAll('_', ' ');
  return s.charAt(0).toUpperCase() + s.slice(1).toLowerCase();
}

// Same color rules as the trial screener config (screening/configs/trial.tsx):
// halted = rose (the competitive tell), recruiting = emerald, completed = slate.
function statusPillCls(status: string): string {
  const s = status.toUpperCase();
  return s === 'TERMINATED' || s === 'SUSPENDED' || s === 'WITHDRAWN' ? 'bg-rose-100 text-rose-700'
    : s === 'RECRUITING' || s === 'ENROLLING_BY_INVITATION' ? 'bg-emerald-100 text-emerald-700'
    : s === 'COMPLETED' ? 'bg-slate-100 text-slate-600'
    : 'bg-amber-100 text-amber-700';
}

// "PHASE2" → "Phase 2"; the rank digit drives the dark late-stage badge.
function phaseLabel(phase: string | null): string {
  if (!phase) return '';
  return phase.replaceAll('PHASE', 'Phase ').replaceAll('_', ' ').replace(/\s+/g, ' ').trim();
}

function phaseRankOf(phase: string | null): number {
  const m = (phase || '').match(/\d+/);
  return m ? Number(m[0]) : 0;
}

function phaseBadge(phase: string | null) {
  const label = phaseLabel(phase);
  if (!label) return <span className="text-slate-300">—</span>;
  const late = phaseRankOf(phase) >= 3;
  return (
    <span className={`text-[11px] font-bold px-1.5 py-0.5 rounded whitespace-nowrap ${
      late ? 'bg-slate-800 text-white' : 'bg-slate-100 text-slate-600'}`}>
      {label}
    </span>
  );
}

function fmtDate(iso: string | null): string {
  if (!iso) return '—';
  const d = new Date(iso.length <= 10 ? `${iso}T00:00:00` : iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' });
}

function Card({ title, icon: Icon, children, className }:
  { title: string; icon: typeof Users; children: ReactNode; className?: string }) {
  return (
    <div className={`bg-white border border-slate-200 rounded-xl p-4 ${className ?? ''}`}>
      <h3 className="text-sm font-bold text-slate-700 mb-3 flex items-center gap-1.5">
        <Icon className="w-4 h-4 text-brand" /> {title}
      </h3>
      {children}
    </div>
  );
}

export function InvestigatorPage({ name, onBack }: { name: string; onBack: () => void }) {
  const [data, setData] = useState<InvestigatorPageData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    setLoading(true);
    setError(null);
    setData(null);
    getInvestigator(name)
      .then((d) => { if (alive) setData(d); })
      .catch((e) => { if (alive) setError((e as Error).message); })
      .finally(() => { if (alive) setLoading(false); });
    return () => { alive = false; };
  }, [name]);

  const backBtn = (
    <button onClick={onBack} data-testid="investigator-page-back"
      className="inline-flex items-center gap-1 text-xs font-semibold text-slate-500 hover:text-brand">
      <ArrowLeft className="w-3.5 h-3.5" /> KOLs
    </button>
  );

  if (loading) {
    return <div className="flex items-center justify-center py-16"><Loader2 className="w-6 h-6 animate-spin text-brand" /></div>;
  }
  if (error || !data) {
    return (
      <div className="text-center bg-white border border-slate-200 rounded-xl p-10" data-testid="investigator-page-error">
        <p className="text-sm text-slate-500 mb-3">{error ?? `Investigator ${name} not found.`}</p>
        {backBtn}
      </div>
    );
  }

  const p = data.profile;
  const lateMax = Number(p.max_phase_rank ?? 0) >= 3;

  return (
    <div data-testid="investigator-page">
      <div className="mb-3">{backBtn}</div>

      {/* Header card */}
      <div className="bg-white border border-slate-200 rounded-xl p-5 mb-5">
        <h1 className="text-base font-bold text-slate-800 leading-snug">{p.name}</h1>
        {p.affiliation && (
          <p className="text-xs text-slate-500 mt-0.5 inline-flex items-center gap-1">
            <Building2 className="w-3.5 h-3.5 text-slate-400" /> {p.affiliation}
          </p>
        )}

        <div className="flex items-center gap-1.5 flex-wrap mt-2.5">
          <span className="text-[11px] font-semibold bg-brand-50/60 border border-brand-100 text-brand rounded px-1.5 py-0.5 whitespace-nowrap">
            {p.trial_count.toLocaleString()} trial{p.trial_count === 1 ? '' : 's'}
          </span>
          {Number(p.max_phase_rank ?? 0) >= 1 && (
            <span className={`text-[11px] font-bold px-1.5 py-0.5 rounded whitespace-nowrap ${
              lateMax ? 'bg-slate-800 text-white' : 'bg-slate-100 text-slate-600'}`}>
              Phase {p.max_phase_rank} max
            </span>
          )}
          {p.centrality != null && Number.isFinite(Number(p.centrality)) && (
            <span className="text-[11px] bg-slate-100 text-slate-600 rounded px-1.5 py-0.5 whitespace-nowrap"
              title="Co-investigator network centrality">
              centrality <span className="font-mono font-semibold">{Number(p.centrality).toFixed(2)}</span>
            </span>
          )}
          {p.indications.slice(0, 5).map((ind) => (
            <span key={ind} className="text-[10px] bg-slate-100 text-slate-600 rounded px-1.5 py-0.5 whitespace-nowrap">{ind}</span>
          ))}
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-5 items-start">
        {/* Trials led */}
        <Card title="Trials led" icon={Microscope} className="lg:col-span-2">
          {data.trials.length === 0 ? (
            <p className="text-sm text-slate-400">No trials recorded yet.</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm" data-testid="investigator-trials">
                <thead>
                  <tr className="text-[11px] uppercase tracking-wider text-slate-400 font-bold">
                    <th className="text-left py-1.5 pr-3">NCT ID</th>
                    <th className="text-left py-1.5 pr-3 min-w-[200px]">Title</th>
                    <th className="text-left py-1.5 pr-3">Phase</th>
                    <th className="text-left py-1.5 pr-3">Status</th>
                    <th className="text-left py-1.5 pr-3">Indication</th>
                    <th className="text-left py-1.5">Start</th>
                  </tr>
                </thead>
                <tbody>
                  {data.trials.map((t) => (
                    <tr key={t.nct_id} className="border-t border-slate-100">
                      <td className="py-2 pr-3 align-top">
                        <a href={`https://clinicaltrials.gov/study/${t.nct_id}`} target="_blank" rel="noreferrer"
                          className="font-mono text-xs text-brand hover:underline inline-flex items-center gap-1 whitespace-nowrap">
                          {t.nct_id}<ExternalLink className="w-3 h-3 text-slate-300" />
                        </a>
                      </td>
                      <td className="py-2 pr-3 align-top">
                        {t.title
                          ? <p className="line-clamp-2 text-[13px] text-slate-700 leading-snug" title={t.title}>{t.title}</p>
                          : <span className="text-slate-300">—</span>}
                      </td>
                      <td className="py-2 pr-3 align-top">{phaseBadge(t.phase)}</td>
                      <td className="py-2 pr-3 align-top">
                        {t.status ? (
                          <span className={`text-[11px] font-bold px-1.5 py-0.5 rounded whitespace-nowrap ${statusPillCls(t.status)}`}>
                            {prettyStatus(t.status)}
                          </span>
                        ) : <span className="text-slate-300">—</span>}
                      </td>
                      <td className="py-2 pr-3 align-top">
                        {t.indication
                          ? <span className="text-[10px] bg-slate-100 text-slate-600 rounded px-1.5 py-0.5 whitespace-nowrap">{t.indication}</span>
                          : <span className="text-slate-300">—</span>}
                      </td>
                      <td className="py-2 align-top text-[13px] text-slate-600 whitespace-nowrap">{fmtDate(t.start_date)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>

        {/* Co-investigators */}
        <Card title="Co-investigators" icon={Users}>
          {data.co_investigators.length === 0 ? (
            <p className="text-sm text-slate-400">No co-investigators recorded yet.</p>
          ) : (
            <ul className="space-y-1.5" data-testid="investigator-coinvestigators">
              {data.co_investigators.map((c) => (
                <li key={c.name} className="flex items-center justify-between gap-2 bg-slate-50 rounded-lg px-3 py-1.5">
                  <span className="text-[13px] font-semibold text-slate-700 truncate" title={c.name}>{c.name}</span>
                  <span className="text-[11px] text-slate-400 whitespace-nowrap shrink-0">
                    {c.shared_trials} shared trial{c.shared_trials === 1 ? '' : 's'}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>
    </div>
  );
}
