// Investigator/KOL screener column config (P020/P027) — cell renderers over
// /screen rows for entity_type 'investigator'. CT.gov-PI-only per product
// decision. Row fields: name, affiliation, trial_count, max_phase_rank,
// indications: string[], sponsors: string[], centrality, last_trial_start.
import type { ScreenRow, SortSpec } from '../api';
import type { ColumnConfig } from '../Screener';

const dash = <span className="text-slate-300">—</span>;

function nameCell(row: ScreenRow) {
  if (!row.name) return dash;
  return <span className="text-[13px] font-bold text-slate-800 whitespace-nowrap">{row.name}</span>;
}

function affiliationCell(row: ScreenRow) {
  if (!row.affiliation) return dash;
  return (
    <span className="block text-[13px] text-slate-500 max-w-[220px] truncate" title={String(row.affiliation)}>
      {row.affiliation}
    </span>
  );
}

function trialCountCell(row: ScreenRow) {
  if (row.trial_count == null) return dash;
  return <span className="text-[13px] text-slate-700 font-semibold tabular-nums">{Number(row.trial_count).toLocaleString()}</span>;
}

// Max phase reached across the investigator's PI trials — late-stage (rank>=3)
// gets the dark badge, same convention as the trial screener.
function maxPhaseCell(row: ScreenRow) {
  const rank = Number(row.max_phase_rank ?? 0);
  if (!(rank >= 1)) return dash;
  return (
    <span className={`text-[11px] font-bold px-1.5 py-0.5 rounded whitespace-nowrap ${
      rank >= 3 ? 'bg-slate-800 text-white' : 'bg-slate-100 text-slate-600'}`}>
      Phase {rank}
    </span>
  );
}

function indicationsCell(row: ScreenRow) {
  const list = Array.isArray(row.indications) ? (row.indications as unknown[]).map(String).filter(Boolean) : [];
  if (list.length === 0) return dash;
  return (
    <span className="inline-flex items-center gap-1 flex-wrap">
      {list.slice(0, 3).map((ind) => (
        <span key={ind} className="text-[10px] bg-slate-100 text-slate-600 rounded px-1.5 py-0.5 whitespace-nowrap">{ind}</span>
      ))}
      {list.length > 3 && (
        <span className="text-[10px] text-slate-400 whitespace-nowrap" title={list.slice(3).join(', ')}>
          +{list.length - 3}
        </span>
      )}
    </span>
  );
}

// Co-investigator network centrality — relative influence, 2 decimals.
function centralityCell(row: ScreenRow) {
  const v = Number(row.centrality);
  if (row.centrality == null || !Number.isFinite(v)) return dash;
  return <span className="font-mono text-xs text-slate-500 tabular-nums">{v.toFixed(2)}</span>;
}

function lastTrialStartCell(row: ScreenRow) {
  const iso = typeof row.last_trial_start === 'string' ? row.last_trial_start : null;
  if (!iso) return dash;
  const d = new Date(iso.length <= 10 ? `${iso}T00:00:00` : iso);
  if (Number.isNaN(d.getTime())) return dash;
  return (
    <span className="text-[13px] text-slate-600 whitespace-nowrap">
      {d.toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' })}
    </span>
  );
}

export const INVESTIGATOR_COLUMNS: ColumnConfig[] = [
  { field: 'name', label: 'Investigator', render: nameCell },
  { field: 'affiliation', label: 'Affiliation', widthClass: 'min-w-[180px]', render: affiliationCell },
  { field: 'trial_count', label: 'Trials', align: 'right', render: trialCountCell },
  { field: 'max_phase_rank', label: 'Max phase', render: maxPhaseCell },
  { field: 'indications', label: 'Indications', widthClass: 'min-w-[160px]', render: indicationsCell },
  { field: 'centrality', label: 'Centrality', align: 'right', render: centralityCell },
  { field: 'last_trial_start', label: 'Last trial start', render: lastTrialStartCell },
];

// Default screen = the most prolific PIs first.
export const INVESTIGATOR_DEFAULT_SORT: SortSpec = { field: 'trial_count', dir: 'desc' };
