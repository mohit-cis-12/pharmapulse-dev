// Trial function page (P026 S001) — one trial, point-in-time correct: header
// (NCT/phase/status/sponsor), status timeline, the PoS forecast card (P045 S002),
// the change-diff widget (S016), latest-version outcomes/eligibility and
// sites/investigators.
import { useEffect, useState, type ReactNode } from 'react';
import {
  ArrowLeft, CalendarDays, ExternalLink, FileText, Globe, History, Loader2, MapPin, Users,
} from 'lucide-react';
import { getTrialPage, getTrialRegistries, type TrialPageData, type TrialRegistryEntry } from './api';
import { TrialChangeDiffWidget } from './TrialChangeDiffWidget';
import { TrialForecastCard } from './TrialForecastCard';

// "ACTIVE_NOT_RECRUITING" → "Active not recruiting"
function prettyStatus(v: string): string {
  const s = v.replaceAll('_', ' ');
  return s.charAt(0).toUpperCase() + s.slice(1).toLowerCase();
}

// Same color rules as the screener config (screening/configs/trial.tsx):
// halted = rose (the competitive tell), recruiting = emerald, completed = slate.
function statusPillCls(status: string): string {
  const s = status.toUpperCase();
  return s === 'TERMINATED' || s === 'SUSPENDED' || s === 'WITHDRAWN' ? 'bg-rose-100 text-rose-700'
    : s === 'RECRUITING' || s === 'ENROLLING_BY_INVITATION' ? 'bg-emerald-100 text-emerald-700'
    : s === 'COMPLETED' ? 'bg-slate-100 text-slate-600'
    : 'bg-amber-100 text-amber-700';
}

// Timeline dot: terminal statuses rose, recruiting emerald, else slate.
function dotCls(status: string): string {
  const s = status.toUpperCase();
  if (s === 'TERMINATED' || s === 'SUSPENDED' || s === 'WITHDRAWN') return 'bg-rose-500';
  if (s === 'RECRUITING' || s === 'ENROLLING_BY_INVITATION') return 'bg-emerald-500';
  return 'bg-slate-300';
}

function phaseLabel(phase: string | null, rank: number | null): string {
  if (phase) return phase.replaceAll('PHASE', 'Phase ').replaceAll('_', ' ').replace(/\s+/g, ' ').trim();
  return rank != null && rank >= 1 ? `Phase ${rank}` : '';
}

function fmtDate(iso: string | null): string {
  if (!iso) return '—';
  const d = new Date(iso.length <= 10 ? `${iso}T00:00:00` : iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' });
}

function Card({ title, icon: Icon, children }: { title: string; icon: typeof FileText; children: ReactNode }) {
  return (
    <div className="bg-white border border-slate-200 rounded-xl p-4">
      <h3 className="text-sm font-bold text-slate-700 mb-3 flex items-center gap-1.5">
        <Icon className="w-4 h-4 text-brand" /> {title}
      </h3>
      {children}
    </div>
  );
}

export function TrialPage({ nct, onBack, onOpenInvestigator }: {
  nct: string;
  onBack: () => void;
  /** Slice 3.4 (P020/P027): open the in-app investigator page for a PI name. */
  onOpenInvestigator?: (name: string) => void;
}) {
  const [data, setData] = useState<TrialPageData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    setLoading(true);
    setError(null);
    setData(null);
    getTrialPage(nct)
      .then((d) => { if (alive) setData(d); })
      .catch((e) => { if (alive) setError((e as Error).message); })
      .finally(() => { if (alive) setLoading(false); });
    return () => { alive = false; };
  }, [nct]);

  const backBtn = (
    <button onClick={onBack} data-testid="trial-page-back"
      className="inline-flex items-center gap-1 text-xs font-semibold text-slate-500 hover:text-brand">
      <ArrowLeft className="w-3.5 h-3.5" /> Trials
    </button>
  );

  if (loading) {
    return <div className="flex items-center justify-center py-16"><Loader2 className="w-6 h-6 animate-spin text-brand" /></div>;
  }
  if (error || !data) {
    return (
      <div className="text-center bg-white border border-slate-200 rounded-xl p-10" data-testid="trial-page-error">
        <p className="text-sm text-slate-500 mb-3">{error ?? `Trial ${nct} not found.`}</p>
        {backBtn}
      </div>
    );
  }

  const t = data.trial;
  const lv = data.latest_version;
  const ctGovUrl = t.url || `https://clinicaltrials.gov/study/${t.nct_id}`;
  const phase = phaseLabel(t.phase, t.phase_rank);
  const latePhase = Number(t.phase_rank ?? 0) >= 3;

  return (
    <div data-testid="trial-page">
      <div className="mb-3">{backBtn}</div>

      {/* Header card */}
      <div className="bg-white border border-slate-200 rounded-xl p-5 mb-5">
        <div className="flex items-center gap-1.5 flex-wrap">
          <span className="font-mono text-xs text-slate-500">{t.nct_id}</span>
          <a href={ctGovUrl} target="_blank" rel="noreferrer" title="View on ClinicalTrials.gov"
            className="text-slate-300 hover:text-brand"><ExternalLink className="w-3.5 h-3.5" /></a>
          {t.last_synced_at && (
            <span className="ml-auto text-[11px] text-slate-400" title="Most recent CT.gov sync for this trial">
              synced {fmtDate(t.last_synced_at)}
            </span>
          )}
        </div>
        <h1 className="text-base font-bold text-slate-800 leading-snug mt-1">{t.title || t.nct_id}</h1>

        <div className="flex items-center gap-1.5 flex-wrap mt-2.5">
          {phase && (
            <span className={`text-[11px] font-bold px-1.5 py-0.5 rounded whitespace-nowrap ${
              latePhase ? 'bg-slate-800 text-white' : 'bg-slate-100 text-slate-600'}`}>
              {phase}
            </span>
          )}
          {t.status && (
            <span className={`text-[11px] font-bold px-1.5 py-0.5 rounded whitespace-nowrap ${statusPillCls(t.status)}`}>
              {prettyStatus(t.status)}
            </span>
          )}
          {t.indication && (
            <span className="text-[10px] bg-slate-100 text-slate-600 rounded px-1.5 py-0.5 whitespace-nowrap">{t.indication}</span>
          )}
          {t.asset && (
            <span className="text-[11px] font-semibold bg-brand-50/60 border border-brand-100 text-brand rounded px-1.5 py-0.5 whitespace-nowrap">{t.asset}</span>
          )}
          {t.sponsor && <span className="text-xs text-slate-500">{t.sponsor}</span>}
        </div>

        <div className="flex items-center gap-x-5 gap-y-1 flex-wrap mt-3 text-xs text-slate-500">
          <span className="inline-flex items-center gap-1">
            <Users className="w-3.5 h-3.5 text-slate-400" />
            {t.enrollment != null ? <span className="tabular-nums font-semibold text-slate-700">{t.enrollment.toLocaleString()}</span> : '—'} enrolled
          </span>
          <span className="inline-flex items-center gap-1">
            <MapPin className="w-3.5 h-3.5 text-slate-400" />
            <span className="tabular-nums font-semibold text-slate-700">{t.locations_count ?? '—'}</span> sites
          </span>
          <span className="inline-flex items-center gap-1">
            <CalendarDays className="w-3.5 h-3.5 text-slate-400" /> Start {fmtDate(t.start_date)}
          </span>
          <span>Primary completion <span className="text-slate-700">{fmtDate(t.primary_completion_date)}</span></span>
          <span>Completion <span className="text-slate-700">{fmtDate(t.completion_date)}</span></span>
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-5 items-start">
        {/* (a) Status timeline */}
        <Card title="Status timeline" icon={History}>
          {data.status_history.length === 0 ? (
            <p className="text-sm text-slate-400">No status history recorded yet.</p>
          ) : (
            <ol className="border-l-2 border-slate-100 ml-1 space-y-4" data-testid="trial-status-timeline">
              {data.status_history.map((h, i) => (
                <li key={i} className="relative pl-4">
                  <span className={`absolute -left-[5px] top-1 w-2 h-2 rounded-full ${dotCls(h.status)}`} />
                  <div className="flex items-center gap-2 flex-wrap">
                    <span className={`text-[11px] font-bold px-1.5 py-0.5 rounded whitespace-nowrap ${statusPillCls(h.status)}`}>
                      {prettyStatus(h.status)}
                    </span>
                    {h.phase_rank != null && h.phase_rank >= 1 && (
                      <span className="text-[10px] bg-slate-100 text-slate-600 rounded px-1.5 py-0.5">Phase {h.phase_rank}</span>
                    )}
                  </div>
                  <p className="text-[11px] text-slate-400 mt-0.5">{fmtDate(h.recorded_at)}</p>
                </li>
              ))}
            </ol>
          )}
        </Card>

        {/* (b) Probability of success — the P045 S002 PoS forecast (renders its own card) */}
        <TrialForecastCard nct={t.nct_id} />

        {/* (c) Trial changes — the S016 diff widget (renders its own card) */}
        <TrialChangeDiffWidget nct={t.nct_id} indication={t.indication} />

        {/* (d) Outcomes & eligibility */}
        <Card title="Outcomes & eligibility" icon={FileText}>
          {!lv ? (
            <p className="text-sm text-slate-400">Not captured yet</p>
          ) : (
            <>
              <h4 className="text-[11px] uppercase tracking-wider text-slate-400 font-bold mb-1">Primary outcomes</h4>
              {lv.primary_outcomes && lv.primary_outcomes.length > 0 ? (
                <ul className="list-disc ml-4 space-y-1 text-[13px] text-slate-600">
                  {lv.primary_outcomes.map((o, i) => <li key={i}>{o}</li>)}
                </ul>
              ) : (
                <p className="text-sm text-slate-300">—</p>
              )}
              <h4 className="text-[11px] uppercase tracking-wider text-slate-400 font-bold mt-3 mb-1">Eligibility</h4>
              {lv.eligibility ? (
                <p className="text-[13px] text-slate-600 whitespace-pre-line max-h-56 overflow-y-auto">
                  {typeof lv.eligibility === 'string'
                    ? lv.eligibility
                    : `Ages ${lv.eligibility.min_age || '—'} to ${lv.eligibility.max_age || '—'}`}
                </p>
              ) : (
                <p className="text-sm text-slate-300">—</p>
              )}
              <p className="text-[11px] text-slate-400 mt-3">
                from CT.gov v{lv.version_no}{lv.version_date ? ` · ${lv.version_date}` : ''}
              </p>
            </>
          )}
        </Card>

        {/* (e) Sites & investigators */}
        <Card title="Sites & investigators" icon={Users}>
          <p className="text-xs text-slate-500 mb-3 inline-flex items-center gap-1">
            <MapPin className="w-3.5 h-3.5 text-slate-400" />
            <span className="tabular-nums font-semibold text-slate-700">{t.locations_count ?? 0}</span>
            site{(t.locations_count ?? 0) === 1 ? '' : 's'} on ClinicalTrials.gov
          </p>
          {data.investigators.length === 0 ? (
            <p className="text-sm text-slate-400">No investigators recorded yet.</p>
          ) : (
            <ul className="space-y-2">
              {data.investigators.map((p, i) => (
                <li key={`${p.name}-${i}`}>
                  {onOpenInvestigator ? (
                    <button onClick={() => onOpenInvestigator(p.name)} title={`Open ${p.name}`} data-testid="trial-investigator-open"
                      className="text-[13px] font-bold text-slate-700 hover:text-brand hover:underline text-left">
                      {p.name}
                    </button>
                  ) : (
                    <span className="text-[13px] font-bold text-slate-700">{p.name}</span>
                  )}
                  {p.role && (
                    <span className="ml-1.5 text-[9px] uppercase font-bold text-slate-500 bg-slate-100 px-1 py-0.5 rounded align-middle">
                      {p.role.replaceAll('_', ' ')}
                    </span>
                  )}
                  {p.affiliation && <p className="text-[12px] text-slate-500">{p.affiliation}</p>}
                </li>
              ))}
            </ul>
          )}
        </Card>

        {/* (f) Registries — Slice 4.x: cross-registry presence (EU CTIS / WHO ICTRP) */}
        <RegistriesCard nct={t.nct_id} />
      </div>
    </div>
  );
}

// ── Registries card (Slice 4.x) ───────────────────────────────────────────────
// Muted registry badges that sit inside the slate/brand palette: CTIS leans
// indigo, ICTRP leans teal — never louder than the status chips.
const REGISTRY_BADGE: Record<string, string> = {
  ctis: 'bg-indigo-50 text-indigo-700 border border-indigo-100',
  ictrp: 'bg-teal-50 text-teal-700 border border-teal-100',
};

// Registry status vocabularies differ from CT.gov ("Ongoing", "Authorised"…) —
// keep the same color rules by keyword: halted rose, running emerald, else slate.
function registryStatusCls(status: string): string {
  const s = status.toUpperCase();
  if (/TERMINAT|SUSPEND|WITHDRAW|HALT|PREMATUR/.test(s)) return 'bg-rose-100 text-rose-700';
  if (/RECRUIT|ONGOING|ACTIVE|AUTHORI/.test(s)) return 'bg-emerald-100 text-emerald-700';
  return 'bg-slate-100 text-slate-600';
}

function RegistriesCard({ nct }: { nct: string }) {
  const [rows, setRows] = useState<TrialRegistryEntry[] | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let alive = true;
    setRows(null);
    setFailed(false);
    getTrialRegistries(nct)
      .then((r) => { if (alive) setRows(r); })
      .catch(() => { if (alive) setFailed(true); });
    return () => { alive = false; };
  }, [nct]);

  return (
    <Card title="Registries" icon={Globe}>
      {failed ? (
        <p className="text-sm text-slate-400">Registry lookup unavailable right now.</p>
      ) : rows === null ? (
        <div className="flex items-center gap-2 text-xs text-slate-400 py-1">
          <Loader2 className="w-4 h-4 animate-spin text-brand" /> Checking CTIS & WHO ICTRP…
        </div>
      ) : rows.length === 0 ? (
        <p className="text-sm text-slate-400">Only on ClinicalTrials.gov so far.</p>
      ) : (
        <ul className="space-y-2" data-testid="trial-registries">
          {rows.map((r, i) => (
            <li key={`${r.registry}-${r.registry_id}-${i}`} className="flex items-center gap-2 min-w-0">
              <span className={`text-[9px] uppercase tracking-wider font-bold px-1.5 py-0.5 rounded shrink-0 ${
                REGISTRY_BADGE[r.registry.toLowerCase()] ?? 'bg-slate-100 text-slate-600'}`}>
                {r.registry}
              </span>
              {r.url ? (
                <a href={r.url} target="_blank" rel="noreferrer" title={r.title || r.registry_id}
                  className="font-mono text-xs text-slate-700 hover:text-brand inline-flex items-center gap-1 shrink-0">
                  {r.registry_id}<ExternalLink className="w-3 h-3 text-slate-300" />
                </a>
              ) : (
                <span className="font-mono text-xs text-slate-700 shrink-0" title={r.title || undefined}>{r.registry_id}</span>
              )}
              {r.status && (
                <span className={`text-[10px] font-bold px-1.5 py-0.5 rounded whitespace-nowrap shrink-0 ${registryStatusCls(r.status)}`}>
                  {r.status}
                </span>
              )}
              <span className="text-xs text-slate-500 truncate flex-1 min-w-0" title={r.sponsor || undefined}>
                {r.sponsor || ''}
              </span>
              {r.fetched_at && (
                <span className="text-[10px] text-slate-300 shrink-0" title="Last fetched from the registry">
                  {fmtDate(r.fetched_at)}
                </span>
              )}
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}
