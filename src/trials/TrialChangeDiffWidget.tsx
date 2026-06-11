// Trial-change diff widget (P026 S016) — the per-trial sibling of the feed-level
// TrialChangesPage: graded CT.gov edits for one trial (field, old→new, direction,
// materiality, so-what, version provenance) + on-demand change detection.
import { useCallback, useEffect, useState } from 'react';
import { Activity, ArrowRight, Loader2, Minus, RefreshCw, Repeat, TrendingDown, TrendingUp } from 'lucide-react';
import { detectChangesNow, getTrialChanges, type TrialChange } from './api';

const MATERIAL_THRESHOLD = 50;

const FIELD_LABEL: Record<string, string> = {
  status: 'Status', enrollment: 'Enrollment', primary_completion: 'Primary completion',
  completion: 'Completion', start: 'Start date', phase: 'Phase', sites: 'Sites',
  sponsor: 'Sponsor', primary_outcomes: 'Primary endpoints', eligibility: 'Eligibility',
};

// Direction cue: slips are the bad tell (rose), acceleration/additions good
// (emerald), flips ambiguous-but-loud (amber), everything else neutral.
function DirIcon({ direction }: { direction: string | null }) {
  if (direction === 'slip' || direction === 'down') return <TrendingDown className="w-3.5 h-3.5 text-rose-500 shrink-0" />;
  if (direction === 'accel' || direction === 'up' || direction === 'add') return <TrendingUp className="w-3.5 h-3.5 text-emerald-500 shrink-0" />;
  if (direction === 'flip') return <Repeat className="w-3.5 h-3.5 text-amber-500 shrink-0" />;
  return <Minus className="w-3.5 h-3.5 text-slate-400 shrink-0" />;
}

function matBand(m: number) {
  return m >= 75 ? 'bg-rose-100 text-rose-700' : m >= 50 ? 'bg-amber-100 text-amber-700' : 'bg-slate-100 text-slate-500';
}

export function TrialChangeDiffWidget({ nct, indication }: { nct: string; indication?: string | null }) {
  const [changes, setChanges] = useState<TrialChange[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [materialOnly, setMaterialOnly] = useState(true);
  const [detecting, setDetecting] = useState(false);
  // Result of the last on-demand detection ("+N new"); cleared on nct change.
  const [detected, setDetected] = useState<number | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try { setChanges(await getTrialChanges(nct)); }
    catch (e) { setError((e as Error).message); }
    finally { setLoading(false); }
  }, [nct]);

  useEffect(() => { setDetected(null); void load(); }, [load]);

  const detect = async () => {
    setDetecting(true);
    setError(null);
    try {
      const r = await detectChangesNow(nct, indication);
      setDetected(r.new_changes);
      await load();
    } catch (e) { setError((e as Error).message); }
    finally { setDetecting(false); }
  };

  const material = changes.filter((c) => c.materiality >= MATERIAL_THRESHOLD);
  const visible = materialOnly ? material : changes;

  const detectBtn = (
    <button onClick={() => void detect()} disabled={detecting} data-testid="trial-detect-changes"
      className="flex items-center gap-1.5 px-3 py-1.5 rounded-md text-xs font-bold border border-brand-100 text-brand hover:bg-brand-50 disabled:opacity-50">
      {detecting ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <RefreshCw className="w-3.5 h-3.5" />}
      {detecting ? 'Detecting…' : 'Detect changes now'}
    </button>
  );
  const detectedNote = detected !== null && !detecting && (
    <span className={`text-xs font-semibold ${detected > 0 ? 'text-emerald-600' : 'text-slate-400'}`} data-testid="trial-detect-result">
      {detected > 0 ? `+${detected} new` : 'No new changes'}
    </span>
  );

  return (
    <div className="bg-white border border-slate-200 rounded-xl p-4" data-testid="trial-change-widget">
      <div className="flex items-center justify-between gap-2 mb-1">
        <h3 className="text-sm font-bold text-slate-700 flex items-center gap-1.5">
          <Activity className="w-4 h-4 text-brand" /> Trial changes
        </h3>
        <button onClick={() => setMaterialOnly((v) => !v)} data-testid="trial-material-toggle"
          className={`text-[11px] font-bold px-2 py-0.5 rounded border ${
            materialOnly ? 'bg-amber-100 text-amber-700 border-amber-200' : 'border-slate-200 text-slate-500 hover:text-brand'}`}>
          {materialOnly ? '✓ ' : ''}Material only
        </button>
      </div>
      <p className="text-xs text-slate-400 mb-3">
        {material.length} material change{material.length === 1 ? '' : 's'} / {changes.length} total
      </p>

      {error && <div className="text-xs text-red-600 bg-red-50 border border-red-200 rounded-md px-3 py-2 mb-3">{error}</div>}

      {loading ? (
        <div className="flex items-center justify-center py-8"><Loader2 className="w-5 h-5 animate-spin text-brand" /></div>
      ) : changes.length === 0 ? (
        <div className="text-center py-6">
          <p className="text-sm text-slate-400 mb-3">No changes recorded yet —</p>
          <div className="flex items-center justify-center gap-2">{detectBtn}{detectedNote}</div>
        </div>
      ) : (
        <>
          {visible.length === 0 ? (
            <p className="text-sm text-slate-400 text-center py-4">
              No material changes — {changes.length} below the threshold.{' '}
              <button onClick={() => setMaterialOnly(false)} className="font-semibold text-brand hover:underline">Show all</button>
            </p>
          ) : (
            <div className="space-y-2">
              {visible.map((c) => (
                <div key={c.id} className="border border-slate-100 rounded-lg px-3 py-2 bg-slate-50/50">
                  <div className="flex items-center gap-2 flex-wrap">
                    <DirIcon direction={c.direction} />
                    <span className="text-[13px] font-bold text-slate-700">{FIELD_LABEL[c.field] ?? c.field}</span>
                    <span className="text-[13px] text-slate-500 flex items-center gap-1.5 min-w-0">
                      <span className="line-through decoration-slate-300 text-slate-400">{c.old_value ?? '—'}</span>
                      <ArrowRight className="w-3 h-3 text-slate-400 shrink-0" />
                      <span className="font-semibold text-slate-700">{c.new_value ?? '—'}</span>
                    </span>
                    <span className={`ml-auto px-1.5 py-0.5 rounded text-[10px] font-bold tabular-nums shrink-0 ${matBand(c.materiality)}`}>
                      m {c.materiality}
                    </span>
                  </div>
                  {c.so_what && <p className="text-[12px] italic text-slate-600 mt-1 ml-5">{c.so_what}</p>}
                  <p className="text-[11px] text-slate-400 mt-1 ml-5">
                    Compared CT.gov v{c.version_from ?? '?'}→v{c.version_to ?? '?'}{c.version_to_date ? ` · ${c.version_to_date}` : ''}
                  </p>
                </div>
              ))}
            </div>
          )}
          <div className="mt-3 pt-3 border-t border-slate-100 flex items-center gap-2">
            {detectBtn}{detectedNote}
          </div>
        </>
      )}
    </div>
  );
}
