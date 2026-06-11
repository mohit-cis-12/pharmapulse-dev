// Trial screener (P019) — the generic Screener wired for trials. Default view
// is "next readouts": live trials sorted by soonest primary completion.
import { Screener } from './Screener';
import { TRIAL_COLUMNS, TRIAL_DEFAULT_SORT } from './configs/trial';
import type { Predicate, ScreenRow } from './api';

// Live (non-terminal) statuses — the "next readouts" default screen.
const NEXT_READOUT_STATUSES = [
  'RECRUITING', 'ACTIVE_NOT_RECRUITING', 'NOT_YET_RECRUITING', 'ENROLLING_BY_INVITATION',
];

export function TrialScreenerView({ indication }: { indication: string }) {
  const fixed: Predicate[] | undefined = indication && indication !== 'ALL'
    ? [{ field: 'indication', op: 'eq', value: indication }]
    : undefined;

  // TODO(P026): open the in-app trial page once it lands — until then a row
  // click opens the registry record (row.url) in a new tab.
  const openTrial = (row: ScreenRow) => {
    if (typeof row.url === 'string' && row.url) window.open(row.url, '_blank', 'noopener,noreferrer');
  };

  return (
    <Screener
      entityType="trial"
      title="Trial screener"
      columns={TRIAL_COLUMNS}
      fixedPredicates={fixed}
      defaultFilters={[{ field: 'status', op: 'in', value: NEXT_READOUT_STATUSES }]}
      defaultSort={TRIAL_DEFAULT_SORT}
      facets={['status', 'phase']}
      onRowClick={openTrial}
    />
  );
}
