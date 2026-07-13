// Feed content-category taxonomy — the reader-facing filter buckets.
//
// Two tiers: a small set of parent GROUPS, each expanding to leaf buckets. The
// leaf `value`s mirror app/materiality.py FEED_CATEGORY_VALUES exactly and are
// what the feed API filters on (?categories=news,regulatory,…). Keep the two in
// sync: adding a leaf here without the backend classifier producing it means an
// always-empty chip; adding one in the backend without listing it here means an
// un-selectable bucket that falls under "News" by the read-time NULL fallback.

export interface CategoryLeaf {
  value: string;   // wire value → Article.feed_category
  label: string;   // chip label
}

export interface CategoryGroup {
  key: string;         // stable id for expand state
  label: string;       // parent chip label
  hint: string;        // tooltip — what the group covers
  leaves: CategoryLeaf[];
}

export const CATEGORY_GROUPS: CategoryGroup[] = [
  {
    key: 'press',
    label: 'Press & PR',
    hint: 'Trade-press reporting, company press releases / IR, and newswire distributors',
    leaves: [
      { value: 'news', label: 'News' },
      { value: 'company_pr', label: 'Company PR/IR' },
      { value: 'newswire', label: 'Newswire' },
    ],
  },
  {
    key: 'regulatory',
    label: 'Regulatory',
    hint: 'Official agency sources (FDA/EMA/…) and SEC filings',
    leaves: [
      { value: 'regulatory', label: 'FDA/EMA' },
      { value: 'filing', label: 'SEC Filings' },
    ],
  },
  {
    key: 'science',
    label: 'Science',
    hint: 'Peer-reviewed literature (PubMed) and ClinicalTrials.gov trial updates',
    leaves: [
      { value: 'pubmed', label: 'PubMed' },
      { value: 'clinical_trial', label: 'Clinical Trials' },
    ],
  },
  {
    key: 'conference',
    label: 'Conferences',
    hint: 'Medical congresses, investor days, KOL webinars and captured live events',
    leaves: [
      { value: 'conference', label: 'Conferences' },
    ],
  },
];

// Every leaf value, in taxonomy order.
export const ALL_CATEGORY_VALUES: string[] = CATEGORY_GROUPS.flatMap((g) =>
  g.leaves.map((l) => l.value),
);

// value → short label, for summarising a selection.
const LEAF_LABEL: Record<string, string> = Object.fromEntries(
  CATEGORY_GROUPS.flatMap((g) => g.leaves.map((l) => [l.value, l.label])),
);

export type GroupState = 'all' | 'some' | 'none';

/** How much of a group is in the current selection. */
export function groupState(group: CategoryGroup, selected: Set<string>): GroupState {
  const inSel = group.leaves.filter((l) => selected.has(l.value)).length;
  if (inSel === 0) return 'none';
  if (inSel === group.leaves.length) return 'all';
  return 'some';
}

/** Toggle a whole group: if fully selected, remove it; otherwise add all its leaves. */
export function toggleGroup(group: CategoryGroup, selected: Set<string>): Set<string> {
  const next = new Set(selected);
  const state = groupState(group, selected);
  for (const l of group.leaves) {
    if (state === 'all') next.delete(l.value);
    else next.add(l.value);
  }
  return next;
}

/** Toggle a single leaf value. */
export function toggleLeaf(value: string, selected: Set<string>): Set<string> {
  const next = new Set(selected);
  if (next.has(value)) next.delete(value);
  else next.add(value);
  return next;
}

/** The `categories=` query value for a selection, or undefined when empty (= all). */
export function categoriesParam(selected: Set<string>): string | undefined {
  if (selected.size === 0) return undefined;
  // Emit in taxonomy order for a stable, cache-friendly URL.
  const ordered = ALL_CATEGORY_VALUES.filter((v) => selected.has(v));
  return ordered.length ? ordered.join(',') : undefined;
}

/** Short human summary of a selection for the collapsed-filters pill. */
export function summarizeCategories(selected: Set<string>): string {
  const ordered = ALL_CATEGORY_VALUES.filter((v) => selected.has(v));
  if (ordered.length === 0) return '';
  const labels = ordered.map((v) => LEAF_LABEL[v] ?? v);
  if (labels.length <= 2) return labels.join(', ');
  return `${labels.slice(0, 2).join(', ')} +${labels.length - 2}`;
}
