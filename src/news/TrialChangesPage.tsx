// Trial Change Intelligence (Phase 3) — material, interpreted CT.gov record
// changes for a feed, grouped by trial into a trajectory, each with a diff,
// magnitude, so-what and version provenance.
import { useCallback, useEffect, useState } from 'react';
import { ExternalLink } from 'lucide-react';
import { newsApi, type TrialChange } from './api';
import { Loading, ErrorState, EmptyState } from './components';
import { Breadcrumb } from './RecipientsPage';
import { TrialChangeFieldRow, matBand } from './TrialChangeDiff';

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
                      <TrialChangeFieldRow c={c} showSoWhat showProvenance />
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
