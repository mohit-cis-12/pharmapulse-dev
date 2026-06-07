// Trial Change Intelligence (Phase 3) — material, interpreted CT.gov record
// changes for a feed, grouped by trial into a trajectory, each with a diff,
// magnitude, so-what and version provenance.
import { useCallback, useEffect, useState } from 'react';
import { Activity, ArrowRight, ExternalLink, TrendingDown, TrendingUp, AlertOctagon, MapPin } from 'lucide-react';
import { newsApi, type TrialChange } from './api';
import { Loading, ErrorState, EmptyState } from './components';
import { Breadcrumb } from './RecipientsPage';

const FIELD_LABEL: Record<string, string> = {
  status: 'Status', enrollment: 'Enrollment', primary_completion: 'Primary completion',
  completion: 'Completion', start: 'Start date', phase: 'Phase', sites: 'Sites',
  sponsor: 'Sponsor', primary_outcomes: 'Primary endpoints', eligibility: 'Eligibility',
};

function DirIcon({ field, direction }: { field: string; direction: string | null }) {
  if (field === 'status' && direction === 'flip') return <AlertOctagon className="w-3.5 h-3.5 text-rose-500" />;
  if (field === 'sites') return <MapPin className="w-3.5 h-3.5 text-indigo-500" />;
  if (direction === 'down' || direction === 'slip') return <TrendingDown className="w-3.5 h-3.5 text-amber-500" />;
  if (direction === 'up' || direction === 'accel') return <TrendingUp className="w-3.5 h-3.5 text-emerald-500" />;
  return <Activity className="w-3.5 h-3.5 text-slate-400" />;
}

function matBand(m: number) {
  return m >= 75 ? 'bg-rose-100 text-rose-700' : m >= 50 ? 'bg-amber-100 text-amber-700' : 'bg-slate-100 text-slate-500';
}

export function TrialChangesPage({
  indication, onHome, onOpenFeed,
}: {
  indication: string;
  onHome: () => void;
  onOpenFeed: (indication: string) => void;
}) {
  const [changes, setChanges] = useState<TrialChange[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [minMat, setMinMat] = useState(0);

  const load = useCallback(() => {
    setLoading(true);
    setError(null);
    newsApi.feedTrialChanges(indication, minMat)
      .then(setChanges)
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  }, [indication, minMat]);

  useEffect(() => { load(); }, [load]);

  // Group by NCT (trajectory), order groups by their most material change.
  const groups = new Map<string, TrialChange[]>();
  for (const c of changes) {
    const g = groups.get(c.nct_id) ?? [];
    g.push(c);
    groups.set(c.nct_id, g);
  }
  const ordered = [...groups.entries()].sort((a, b) => {
    const am = Math.max(...a[1].map((c) => c.materiality));
    const bm = Math.max(...b[1].map((c) => c.materiality));
    return bm - am;
  });

  return (
    <div className="flex-1 min-h-0 overflow-y-auto">
      <div className="max-w-4xl mx-auto px-8 py-8">
        <Breadcrumb indication={indication} onHome={onHome} onOpenFeed={onOpenFeed} crumb="Trial changes" />
        <div className="flex items-start justify-between gap-4 mt-1">
          <div>
            <h1 className="text-2xl font-extrabold text-brand-dark tracking-tight mb-1">Trial changes — {indication}</h1>
            <p className="text-sm text-slate-500 max-w-2xl">
              What actually changed in tracked CT.gov trials — status flips, enrollment moves, date slips, site
              shifts — graded for materiality and interpreted, with the exact version comparison.
            </p>
          </div>
          <select
            value={minMat}
            onChange={(e) => setMinMat(Number(e.target.value))}
            className="text-[13px] border border-slate-200 rounded-md px-2 py-1.5 outline-none focus:border-brand shrink-0"
          >
            <option value={0}>All changes</option>
            <option value={50}>Material (≥50)</option>
            <option value={75}>High impact (≥75)</option>
          </select>
        </div>

        <div className="mt-6 space-y-5">
          {loading && <Loading label="Loading trial changes…" />}
          {error && <ErrorState message={error} />}
          {!loading && !error && ordered.length === 0 && (
            <EmptyState title="No trial changes yet" hint="Run the trial-change detector (CT.gov history) to populate this." />
          )}
          {!loading && ordered.map(([nct, list]) => {
            const top = list[0];
            const peak = Math.max(...list.map((c) => c.materiality));
            return (
              <div key={nct} className="bg-white border border-slate-200 rounded-xl overflow-hidden">
                <div className="px-5 py-3 border-b border-slate-100 flex items-start justify-between gap-3">
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <span className={`px-1.5 py-0.5 rounded text-[11px] font-bold tabular-nums ${matBand(peak)}`}>{peak}</span>
                      <span className="text-[14px] font-bold text-slate-800 truncate">{top.title || nct}</span>
                    </div>
                    <div className="text-[12px] text-slate-400 mt-0.5">
                      {top.asset && <span className="text-brand font-medium">{top.asset}</span>}
                      {top.asset && top.sponsor && ' · '}
                      {top.sponsor}
                      {' · '}
                      <a href={`https://clinicaltrials.gov/study/${nct}`} target="_blank" rel="noreferrer"
                        className="hover:text-brand inline-flex items-center gap-0.5">{nct}<ExternalLink className="w-3 h-3" /></a>
                    </div>
                  </div>
                </div>
                <div className="divide-y divide-slate-50">
                  {list.map((c) => (
                    <div key={c.id} className="px-5 py-3">
                      <div className="flex items-center gap-2 flex-wrap">
                        <DirIcon field={c.field} direction={c.direction} />
                        <span className="text-[13px] font-bold text-slate-700">{FIELD_LABEL[c.field] ?? c.field}</span>
                        <span className="text-[13px] text-slate-500 flex items-center gap-1.5">
                          <span className="line-through decoration-slate-300">{c.old_value ?? '—'}</span>
                          <ArrowRight className="w-3 h-3 text-slate-400" />
                          <span className="font-semibold text-slate-700">{c.new_value ?? '—'}</span>
                        </span>
                        {c.magnitude && (
                          <span className="text-[11px] font-bold text-slate-600 bg-slate-100 px-1.5 py-0.5 rounded">{c.magnitude}</span>
                        )}
                        <span className={`ml-auto px-1.5 py-0.5 rounded text-[10px] font-bold tabular-nums ${matBand(c.materiality)}`}>m {c.materiality}</span>
                      </div>
                      {c.so_what && <p className="text-[12.5px] text-brand-dark/80 italic mt-1 ml-5"><span className="font-semibold not-italic">So what:</span> {c.so_what}</p>}
                      <p className="text-[11px] text-slate-400 mt-1 ml-5">
                        Compared CT.gov v{c.version_from ?? '?'}{c.version_from_date ? ` (${c.version_from_date})` : ''}
                        {' → '}v{c.version_to ?? '?'}{c.version_to_date ? ` (${c.version_to_date})` : ''}
                      </p>
                    </div>
                  ))}
                </div>
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}
