// Trial screener column config (P019/S001) — cell renderers over /screen rows.
// Row fields: nct_id, title, indication, asset, moa_class, sponsor, phase,
// phase_rank, status, enrollment, locations_count, start_date,
// primary_completion_date, url.
import { ExternalLink } from 'lucide-react';
import type { ScreenRow, SortSpec } from '../api';
import type { ColumnConfig } from '../Screener';

// Trial-over statuses — no readout countdown for these.
const TERMINAL_STATUSES = new Set(['TERMINATED', 'SUSPENDED', 'WITHDRAWN', 'COMPLETED']);

const dash = <span className="text-slate-300">—</span>;

// "ACTIVE_NOT_RECRUITING" → "Active not recruiting"
function prettyStatus(v: string): string {
  const s = v.replaceAll('_', ' ');
  return s.charAt(0).toUpperCase() + s.slice(1).toLowerCase();
}

function nctCell(row: ScreenRow) {
  if (!row.nct_id) return dash;
  if (!row.url) return <span className="font-mono text-xs text-slate-600 whitespace-nowrap">{row.nct_id}</span>;
  return (
    <a href={row.url} target="_blank" rel="noreferrer" onClick={(e) => e.stopPropagation()}
      className="font-mono text-xs text-brand hover:underline inline-flex items-center gap-1 whitespace-nowrap">
      {row.nct_id}<ExternalLink className="w-3 h-3 text-slate-300" />
    </a>
  );
}

function titleCell(row: ScreenRow) {
  if (!row.title) return dash;
  return <p className="line-clamp-2 text-[13px] text-slate-700 leading-snug" title={String(row.title)}>{row.title}</p>;
}

function phaseLabel(row: ScreenRow): string {
  const raw = typeof row.phase === 'string' ? row.phase : '';
  if (raw) return raw.replaceAll('PHASE', 'Phase ').replaceAll('_', ' ').replace(/\s+/g, ' ').trim();
  const rank = Number(row.phase_rank ?? 0);
  return rank >= 1 ? `Phase ${rank}` : '';
}

function phaseCell(row: ScreenRow) {
  const label = phaseLabel(row);
  if (!label) return dash;
  const late = Number(row.phase_rank ?? 0) >= 3; // late-stage = the dark badge
  return (
    <span className={`text-[11px] font-bold px-1.5 py-0.5 rounded whitespace-nowrap ${
      late ? 'bg-slate-800 text-white' : 'bg-slate-100 text-slate-600'}`}>
      {label}
    </span>
  );
}

// Terminated/suspended/withdrawn = rose — the high-signal competitive tell.
function statusCell(row: ScreenRow) {
  const s = String(row.status || '').toUpperCase();
  if (!s) return dash;
  const cls = s === 'TERMINATED' || s === 'SUSPENDED' || s === 'WITHDRAWN' ? 'bg-rose-100 text-rose-700'
    : s === 'RECRUITING' || s === 'ENROLLING_BY_INVITATION' ? 'bg-emerald-100 text-emerald-700'
    : s === 'COMPLETED' ? 'bg-slate-100 text-slate-600'
    : 'bg-amber-100 text-amber-700';
  return <span className={`text-[11px] font-bold px-1.5 py-0.5 rounded whitespace-nowrap ${cls}`}>{prettyStatus(s)}</span>;
}

function sponsorCell(row: ScreenRow) {
  if (!row.sponsor) return dash;
  return <span className="block text-[13px] text-slate-600 max-w-[180px] truncate" title={String(row.sponsor)}>{row.sponsor}</span>;
}

function enrollmentCell(row: ScreenRow) {
  if (row.enrollment == null) return dash;
  return <span className="text-[13px] text-slate-700 tabular-nums">{Number(row.enrollment).toLocaleString()}</span>;
}

// Readout countdown: a primary completion within ~4 months on a live trial is
// what a director is actually watching — flag it amber with "in Nd".
function completionCell(row: ScreenRow) {
  const iso = typeof row.primary_completion_date === 'string' ? row.primary_completion_date : null;
  if (!iso) return dash;
  const d = new Date(iso.length <= 10 ? `${iso}T00:00:00` : iso);
  if (Number.isNaN(d.getTime())) return dash;
  const days = Math.round((d.getTime() - Date.now()) / 86400000);
  const label = d.toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' });
  const terminal = TERMINAL_STATUSES.has(String(row.status || '').toUpperCase());
  const imminent = !terminal && days >= 0 && days <= 120;
  return (
    <span className={`text-[13px] whitespace-nowrap ${imminent ? 'text-amber-600 font-semibold' : 'text-slate-600'}`}>
      {label}{imminent ? ` · in ${days}d` : ''}
    </span>
  );
}

function indicationCell(row: ScreenRow) {
  if (!row.indication) return dash;
  return <span className="text-[10px] bg-slate-100 text-slate-600 rounded px-1.5 py-0.5 whitespace-nowrap">{row.indication}</span>;
}

export const TRIAL_COLUMNS: ColumnConfig[] = [
  { field: 'nct_id', label: 'NCT ID', render: nctCell },
  { field: 'title', label: 'Title', widthClass: 'min-w-[260px]', render: titleCell },
  { field: 'phase', label: 'Phase', render: phaseCell },
  { field: 'status', label: 'Status', render: statusCell },
  { field: 'sponsor', label: 'Sponsor', render: sponsorCell },
  { field: 'enrollment', label: 'Enrollment', align: 'right', render: enrollmentCell },
  { field: 'primary_completion_date', label: 'Primary completion', render: completionCell },
  { field: 'indication', label: 'Indication', render: indicationCell },
];

// Default screen = next readouts: soonest primary completion first.
export const TRIAL_DEFAULT_SORT: SortSpec = { field: 'primary_completion_date', dir: 'asc' };
