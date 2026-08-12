// Shared renderer for a CT.gov version-to-version trial change — the exact
// field-level delta (old → new) with magnitude, materiality, so-what and the
// "Compared CT.gov vX → vY" version provenance. Used BOTH inline in the news
// feed (NewsRow) and on the dedicated Trial changes page, so the two surfaces
// stay byte-identical.
import {
  Activity, ArrowRight, TrendingDown, TrendingUp, AlertOctagon, MapPin,
} from 'lucide-react';

export const FIELD_LABEL: Record<string, string> = {
  status: 'Status',
  enrollment: 'Enrollment',
  primary_completion: 'Primary completion date',
  completion: 'Study completion date',
  start: 'Study start date',
  phase: 'Phase',
  sites: 'Locations',
  sponsor: 'Lead sponsor',
  primary_outcomes: 'Primary endpoint(s)',
  eligibility: 'Eligibility',
};

// One graded field change — the shape is shared by the feed sidecar
// (TrialChangeField) and the per-trial timeline (TrialChange). Version fields
// are optional: the feed groups them at the card level, the page shows per row.
export interface DiffChange {
  field: string;
  old_value: string | null;
  new_value: string | null;
  magnitude: string | null;
  direction: string | null;
  // Optional on purpose. The inline sidecar carried on a NEWS card no longer sends it — the
  // 0-100 score is gone from the feed — while the standalone Trial Changes page still does,
  // because trial_changes.materiality is a different, per-field score that survives. One
  // component, and the presence of the field decides whether the chip renders.
  materiality?: number | null;
  so_what?: string | null;
  version_from?: number | null;
  version_to?: number | null;
  version_from_date?: string | null;
  version_to_date?: string | null;
}

export function DirIcon({ field, direction }: { field: string; direction: string | null }) {
  if (field === 'status' && direction === 'flip') return <AlertOctagon className="w-3.5 h-3.5 text-rose-500" />;
  if (field === 'sites') return <MapPin className="w-3.5 h-3.5 text-indigo-500" />;
  if (direction === 'down' || direction === 'slip') return <TrendingDown className="w-3.5 h-3.5 text-amber-500" />;
  if (direction === 'up' || direction === 'accel') return <TrendingUp className="w-3.5 h-3.5 text-emerald-500" />;
  return <Activity className="w-3.5 h-3.5 text-slate-400" />;
}

export function matBand(m: number) {
  return m >= 75 ? 'bg-rose-100 text-rose-700' : m >= 50 ? 'bg-amber-100 text-amber-700' : 'bg-slate-100 text-slate-500';
}

// The "Compared CT.gov v7 (2026-04) → v8 (2026-06)" provenance line.
export function ChangeProvenance({
  versionFrom, versionTo, versionFromDate, versionToDate, className,
}: {
  versionFrom: number | null | undefined;
  versionTo: number | null | undefined;
  versionFromDate: string | null | undefined;
  versionToDate: string | null | undefined;
  className?: string;
}) {
  return (
    <p className={className ?? 'text-[11px] text-slate-400 mt-1 ml-5'}>
      Compared CT.gov v{versionFrom ?? '?'}{versionFromDate ? ` (${versionFromDate})` : ''}
      {' → '}v{versionTo ?? '?'}{versionToDate ? ` (${versionToDate})` : ''}
    </p>
  );
}

// One field-change row: icon · label · old (strikethrough) → new · magnitude ·
// materiality, with an optional so-what and (for the per-trial page) per-row
// version provenance.
export function TrialChangeFieldRow({
  c, showSoWhat = true, showProvenance = false,
}: {
  c: DiffChange;
  showSoWhat?: boolean;
  showProvenance?: boolean;
}) {
  return (
    <div>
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
        {c.materiality != null && (
          <span className={`ml-auto px-1.5 py-0.5 rounded text-[10px] font-bold tabular-nums ${matBand(c.materiality)}`}>m {c.materiality}</span>
        )}
      </div>
      {showSoWhat && c.so_what && (
        <p className="text-[12.5px] text-brand-dark/80 italic mt-1 ml-5">
          <span className="font-semibold not-italic">So what:</span> {c.so_what}
        </p>
      )}
      {showProvenance && (
        <ChangeProvenance
          versionFrom={c.version_from}
          versionTo={c.version_to}
          versionFromDate={c.version_from_date}
          versionToDate={c.version_to_date}
        />
      )}
    </div>
  );
}
