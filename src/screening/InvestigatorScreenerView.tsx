// Investigator/KOL screener (P020/P027) — the generic Screener wired for
// entity_type 'investigator'. CT.gov-PI-only per product decision; default view
// is the most prolific PIs (trial_count desc). Row click opens the in-app
// investigator page — the screener twin of TrialScreenerView.
import { useEffect, useState } from 'react';
import { Screener } from './Screener';
import { INVESTIGATOR_COLUMNS, INVESTIGATOR_DEFAULT_SORT } from './configs/investigator';
import { screenSchema, type Predicate, type ScreenRow } from './api';

export function InvestigatorScreenerView({ indication, onOpenInvestigator }: {
  indication: string;
  /** Open the in-app investigator page (P027). */
  onOpenInvestigator?: (name: string) => void;
}) {
  const fixed: Predicate[] | undefined = indication && indication !== 'ALL'
    ? [{ field: 'indication', op: 'eq', value: indication }]
    : undefined;

  // Facet on max phase only if the (parallel-built) schema marks it facetable —
  // requesting a non-facetable field would fail the whole screen.
  const [facets, setFacets] = useState<string[]>([]);
  useEffect(() => {
    let alive = true;
    screenSchema('investigator')
      .then((s) => {
        if (!alive) return;
        const f = s.fields.find((x) => (x.name === 'max_phase' || x.name === 'max_phase_rank') && x.facetable);
        setFacets(f ? [f.name] : []);
      })
      .catch(() => { /* schema failure surfaces inside the Screener itself */ });
    return () => { alive = false; };
  }, []);

  const openInvestigator = onOpenInvestigator
    ? (row: ScreenRow) => {
        if (typeof row.name === 'string' && row.name) onOpenInvestigator(row.name);
      }
    : undefined;

  return (
    <Screener
      entityType="investigator"
      title="KOL screener"
      columns={INVESTIGATOR_COLUMNS}
      fixedPredicates={fixed}
      defaultSort={INVESTIGATOR_DEFAULT_SORT}
      facets={facets}
      onRowClick={openInvestigator}
    />
  );
}
