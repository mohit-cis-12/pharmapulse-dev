# Phase-2 Frontend Spec — Congress Vertical (inline-only + thin page)

All anchors verified against real source on `main`. Mirrors the shipped CT.gov trial-change vertical exactly. Color swap: trial = `indigo-100/50`, congress = `violet-100/50`. Wire field `congress_change` (sidecar) parallels `trial_change`. Provenance label: `Presented at <congress> · <session_code> · <session_type>`.

---

## FILE 1 (NEW) — `c:\Dikshant\Platform\pharmapulse-ci v5\src\news\CongressAbstractDiff.tsx`

Line-for-line clone of `TrialChangeDiff.tsx` (verified 111 lines). Reuses the same `DiffChange` shape and `matBand()` banding, swaps `FIELD_LABEL` for congress fields, and replaces `ChangeProvenance` (CT.gov version line) with `CongressProvenance` (the "Presented at …" line). The shared row is `CongressAbstractDiffRow` (the name the v2 appendix §H E2E and the FeedPage/ArticlePage blocks below import).

```tsx
// Shared renderer for a congress abstract readout — the field-level delta
// (old → new) with magnitude, materiality, so-what and the
// "Presented at <congress> · <session_code> · <session_type>" provenance.
// Used BOTH inline in the news feed (NewsRow) and on the dedicated Congress
// page, so the two surfaces stay byte-identical. Clone of TrialChangeDiff.tsx.
import {
  Activity, ArrowRight, TrendingDown, TrendingUp, AlertOctagon, FlaskConical,
} from 'lucide-react';

// Re-export the shared band so callers can `import { matBand } from
// './CongressAbstractDiff'` symmetrically with TrialChangeDiff (same function).
export { matBand } from './TrialChangeDiff';
import { matBand } from './TrialChangeDiff';

export const FIELD_LABEL: Record<string, string> = {
  session_promotion: 'Session billing',
  primary_endpoint: 'Primary endpoint',
  secondary_endpoint: 'Secondary endpoint',
  safety: 'Safety',
  patient_n: 'Patients (N)',
  conclusion: 'Author conclusion',
  session_type: 'Session type',
  comparator: 'Comparator arm',
  nct_link: 'Linked trial',
  presenter: 'Presenter',
  title: 'Title',
};

// One graded field change — shape shared by the feed sidecar
// (CongressAbstractField) and the per-congress timeline (CongressAbstract).
// Version fields are optional: the feed groups them at the card level, the
// page shows per row.
export interface DiffChange {
  field: string;
  old_value: string | null;
  new_value: string | null;
  magnitude: string | null;
  direction: string | null;
  materiality: number;
  so_what?: string | null;
  version_from?: number | null;
  version_to?: number | null;
  version_from_date?: string | null;
  version_to_date?: string | null;
}

export function DirIcon({ field, direction }: { field: string; direction: string | null }) {
  if (field === 'safety') return <AlertOctagon className="w-3.5 h-3.5 text-rose-500" />;
  if (field === 'primary_endpoint' || field === 'secondary_endpoint') return <FlaskConical className="w-3.5 h-3.5 text-violet-500" />;
  if (direction === 'down' || direction === 'worsen' || direction === 'slip') return <TrendingDown className="w-3.5 h-3.5 text-amber-500" />;
  if (direction === 'up' || direction === 'improve' || direction === 'accel') return <TrendingUp className="w-3.5 h-3.5 text-emerald-500" />;
  return <Activity className="w-3.5 h-3.5 text-slate-400" />;
}

// The "Presented at ESMO 2026 · LBA4 · Oral" provenance line. Mirrors
// ChangeProvenance's prop/className contract; takes meeting/session metadata
// instead of CT.gov version numbers.
export function CongressProvenance({
  congress, sessionCode, sessionType, className,
}: {
  congress: string | null | undefined;
  sessionCode: string | null | undefined;
  sessionType: string | null | undefined;
  className?: string;
}) {
  const parts = [
    congress ? `Presented at ${congress}` : 'Presented at congress',
    sessionCode || null,
    sessionType ? sessionType.replace(/_/g, ' ') : null,
  ].filter(Boolean);
  return (
    <p className={className ?? 'text-[11px] text-slate-400 mt-1 ml-5'}>
      {parts.join(' · ')}
    </p>
  );
}

// One field-change row: icon · label · old (strikethrough) → new · magnitude ·
// materiality, with an optional so-what. Same signature/markup as
// TrialChangeFieldRow; showProvenance renders the per-row congress provenance
// on the dedicated page. The row-level congress/session fields ride on the
// DiffChange via the page's denormalized rows (see CongressPage).
export function CongressAbstractDiffRow({
  c, showSoWhat = true, showProvenance = false, congress, sessionCode, sessionType,
}: {
  c: DiffChange;
  showSoWhat?: boolean;
  showProvenance?: boolean;
  congress?: string | null;
  sessionCode?: string | null;
  sessionType?: string | null;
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
        <span className={`ml-auto px-1.5 py-0.5 rounded text-[10px] font-bold tabular-nums ${matBand(c.materiality)}`}>m {c.materiality}</span>
      </div>
      {showSoWhat && c.so_what && (
        <p className="text-[12.5px] text-brand-dark/80 italic mt-1 ml-5">
          <span className="font-semibold not-italic">So what:</span> {c.so_what}
        </p>
      )}
      {showProvenance && (
        <CongressProvenance congress={congress} sessionCode={sessionCode} sessionType={sessionType} />
      )}
    </div>
  );
}
```

Note: the feed/article sidecar carries `session_code`/`session_type` at the card level (not per change row), so on those surfaces `CongressProvenance` is rendered once beneath the rows (mirroring how `ChangeProvenance` sits beneath the trial rows). On the dedicated page each denormalized `CongressAbstract` row carries its own congress/session, so `showProvenance` passes them per row.

---

## FILE 2 — `c:\Dikshant\Platform\pharmapulse-ci v5\src\news\api.ts`

### 2a. Types — insert after `TrialChangeSidecar` (after real line 88)

```tsx
export interface CongressAbstractField {
  field: string;
  old_value: string | null;
  new_value: string | null;
  magnitude: string | null;
  direction: string | null;
  materiality: number;
  so_what?: string | null;
}

export interface CongressAbstractSidecar {
  meeting_code: string;
  abstract_number: string;
  nct_id: string | null;
  congress: string | null;        // display name, e.g. "ESMO 2026"
  session_code: string | null;    // "LBA4" | "GS1-05" | "Abstract 1003"
  session_type: string | null;    // oral | late_breaker | plenary | poster …
  version_from: number | null;
  version_to: number | null;
  version_from_date: string | null;
  version_to_date: string | null;
  embargo_at: string | null;      // present only after read-side gate passes
  changes: CongressAbstractField[];
}
```

### 2b. `FeedNewsItem` — add field beside `trial_change` (after real line 117)

```tsx
  // Present on trial-update items: the exact CT.gov version-to-version diff.
  trial_change?: TrialChangeSidecar | null;
  // Present on congress items: the graded abstract readout (embargo-gated).
  congress_change?: CongressAbstractSidecar | null;
```

### 2c. `CongressAbstract` timeline type — insert after `TrialChange` (after real line 175)

```tsx
export interface CongressAbstract {
  id: string;
  meeting_code: string;
  abstract_number: string;
  congress: string | null;        // display name for provenance
  indication: string | null;
  asset: string | null;
  company: string | null;
  nct_id: string | null;
  title: string | null;
  session_type: string | null;
  session_code: string | null;
  presenter: string | null;
  affiliation: string | null;
  field: string;
  old_value: string | null;
  new_value: string | null;
  magnitude: string | null;
  direction: string | null;
  materiality: number;
  so_what: string | null;
  version_from: number | null;
  version_to: number | null;
  version_from_date: string | null;
  version_to_date: string | null;
}
```

### 2d. `ArticleDetail` — add field beside `trial_change` (after real line 249)

```tsx
  // For CT.gov trial-update articles: the exact version-to-version change.
  trial_change?: TrialChangeSidecar | null;
  // For congress items: the graded abstract readout (embargo-gated).
  congress_change?: CongressAbstractSidecar | null;
```

### 2e. `KeywordTab` — widen (real line 263)

```tsx
export type KeywordTab = 'asset' | 'company' | 'trial_id' | 'congress';
```

### 2f. API methods — insert after `detectTrialChanges` (after real line 482), mirroring the trial block exactly

```tsx
  // ── Congress Abstract Intelligence (Phase 2) ──────────────────────────
  feedCongressChanges: (indication: string, minMateriality = 0) =>
    request<CongressAbstract[]>(
      `/feed/${encodeURIComponent(indication)}/congress-abstracts?min_materiality=${minMateriality}&limit=100`),

  congressAbstractTimeline: (meetingCode: string, abstractNumber: string) =>
    request<CongressAbstract[]>(
      `/congress/${encodeURIComponent(meetingCode)}/abstracts/${encodeURIComponent(abstractNumber)}/changes`),

  detectCongressAbstracts: (meetingCode: string, abstractNumber: string, indication?: string, asset?: string) =>
    request<{ meeting_code: string; abstract_number: string; new_changes: number }>(
      `/abstracts/${encodeURIComponent(meetingCode)}/${encodeURIComponent(abstractNumber)}/detect${qs({ indication, asset })}`,
      { method: 'POST' }),
```

(Endpoint paths align with v2 appendix §B router spec: `GET /feed/{indication}/congress-abstracts`, `POST /abstracts/{meeting_code}/{abstract_number}/detect`.)

---

## FILE 3 — `c:\Dikshant\Platform\pharmapulse-ci v5\src\news\FeedPage.tsx`

### 3a. Import — extend real line 16

```tsx
import { TrialChangeFieldRow, ChangeProvenance } from './TrialChangeDiff';
import { CongressAbstractDiffRow, CongressProvenance } from './CongressAbstractDiff';
```

### 3b. Inline block in `NewsRow` — insert immediately after the trial-change block (after real line 307, before the `: facts.length > 0 ?` branch on line 308)

The existing chain is `trial_change ? (...) : facts.length>0 ? (...) : summary ? (...) : null`. Insert the congress block as a second sidecar branch so a congress item renders its card and a non-congress item falls through to key_facts unchanged:

```tsx
        {item.trial_change && item.trial_change.changes.length > 0 ? (
          // CT.gov version-to-version diff — the EXACT field-level change(s).
          <div className="mt-2.5 rounded-lg border border-indigo-100 bg-indigo-50/40 px-3 py-2.5 space-y-2">
            {item.trial_change.changes.map((c, i) => (
              <TrialChangeFieldRow key={i} c={c} showSoWhat={false} />
            ))}
            <ChangeProvenance
              versionFrom={item.trial_change.version_from}
              versionTo={item.trial_change.version_to}
              versionFromDate={item.trial_change.version_from_date}
              versionToDate={item.trial_change.version_to_date}
              className="text-[11px] text-slate-400 pt-0.5"
            />
          </div>
        ) : item.congress_change && item.congress_change.changes.length > 0 ? (
          // Congress abstract readout — graded endpoint/safety deltas, inline,
          // embargo-gated server-side (numeric rows only appear post-lift).
          <div className="mt-2.5 rounded-lg border border-violet-100 bg-violet-50/40 px-3 py-2.5 space-y-2">
            {item.congress_change.changes.map((c, i) => (
              <CongressAbstractDiffRow key={i} c={c} showSoWhat={false} />
            ))}
            <CongressProvenance
              congress={item.congress_change.congress}
              sessionCode={item.congress_change.session_code}
              sessionType={item.congress_change.session_type}
              className="text-[11px] text-slate-400 pt-0.5"
            />
          </div>
        ) : facts.length > 0 ? (
          <ul className="mt-2 space-y-1">
```

### 3c. `ContentTypeChip` — add congress case (real lines 410–412), violet tone

```tsx
function ContentTypeChip({ kind }: { kind: string }) {
  const label = kind === 'trial_update' ? 'Trial update'
    : kind === 'filing' ? 'Filing'
    : kind === 'congress' ? 'Congress'
    : kind === 'conference' ? 'Conference' : kind;
  const tone = kind === 'congress'
    ? 'bg-violet-50 text-violet-600 border-violet-100'
    : 'bg-indigo-50 text-indigo-600 border-indigo-100';
  return (
    <span className={`px-1.5 py-0.5 rounded text-[11px] font-semibold border ${tone}`}>
      {label}
    </span>
  );
}
```

### 3d. `FeedSettingsMenu` — add nav entry beside "Trial changes" (real line 435), widen the two `Action`/`onSettings` literal unions (real lines 424, 429)

```tsx
// real line 424 — onSettings prop union:
  onSettings: (screen: 'keywords' | 'criteria' | 'recipients' | 'filter' | 'allowlist' | 'sources' | 'coverage' | 'muted' | 'trialchanges' | 'congress') => void;

// real line 429 — Action type:
  type Action = 'keywords' | 'criteria' | 'recipients' | 'filter' | 'allowlist' | 'sources' | 'coverage' | 'muted' | 'trialchanges' | 'congress' | 'update';

// real line 435 — allItems, immediately after the Trial changes entry:
    { icon: Activity, label: 'Trial changes', action: 'trialchanges' },
    { icon: FlaskConical, label: 'Congress', action: 'congress' },
```

`FlaskConical` must be added to the lucide-react import (real lines 3–7). The existing `items` permission filter (real lines 448–453) already gates the new entry via `SETTINGS_PERMISSION['congress']` (added in NewsApp below), and the menu click handler (real lines 471–475) already calls `onSettings(action)`, which routes to `setView({ name: action, indication })` — no further wiring in this component.

---

## FILE 4 — `c:\Dikshant\Platform\pharmapulse-ci v5\src\news\ArticlePage.tsx`

### 4a. Import — extend real line 19

```tsx
import { TrialChangeFieldRow, ChangeProvenance } from './TrialChangeDiff';
import { CongressAbstractDiffRow, CongressProvenance } from './CongressAbstractDiff';
```

### 4b. Inline block — insert in `ArticleBody` immediately after the trial-change block (after real line 427, before the `{/* AI summary */}` block on line 429)

```tsx
      {/* Congress abstract readout — the graded endpoint/safety/session deltas
          for this presentation, shown inline (embargo-gated server-side). */}
      {article.congress_change && article.congress_change.changes.length > 0 && (
        <div className="mt-6 rounded-xl border border-violet-100 bg-violet-50/40 p-5">
          <div className="flex items-center gap-2 mb-3">
            <span className="text-[13px] font-bold text-brand-dark">
              What was presented at {article.congress_change.congress || 'this congress'}
            </span>
          </div>
          <div className="space-y-2.5">
            {article.congress_change.changes.map((c, i) => (
              <CongressAbstractDiffRow key={i} c={c} showSoWhat />
            ))}
          </div>
          <CongressProvenance
            congress={article.congress_change.congress}
            sessionCode={article.congress_change.session_code}
            sessionType={article.congress_change.session_type}
            className="text-[11px] text-slate-400 mt-3 pt-2 border-t border-violet-100"
          />
        </div>
      )}
```

Matches the trial block's `p-5` padding, `mb-3` title row, `space-y-2.5` rows container, and `mt-3 pt-2 border-t` provenance separator — only the color (`indigo`→`violet`), title text, and provenance component differ.

---

## FILE 5 (NEW) — `c:\Dikshant\Platform\pharmapulse-ci v5\src\news\CongressPage.tsx`

Clone of `TrialChangesPage.tsx` (verified 112 lines). Same props `{ indication, onHome, onOpenFeed }`, same state quartet, same `load`/`useEffect`, same group-by-then-order-by-peak logic. Groups by `(meeting_code, abstract_number)` composite key instead of `nct_id`; links to the abstract canonical page; provenance uses `CongressProvenance` per row.

```tsx
// Congress Abstract Intelligence (Phase 2) — material, interpreted congress
// readouts for a feed, grouped by abstract into a trajectory, each with a diff,
// magnitude, so-what and the "Presented at <congress> · <code> · <type>"
// provenance. Mirror of TrialChangesPage.tsx (inline-only + thin page model).
import { useCallback, useEffect, useState } from 'react';
import { ExternalLink } from 'lucide-react';
import { newsApi, type CongressAbstract } from './api';
import { Loading, ErrorState, EmptyState } from './components';
import { Breadcrumb } from './RecipientsPage';
import { CongressAbstractDiffRow, matBand } from './CongressAbstractDiff';

export function CongressPage({
  indication, onHome, onOpenFeed,
}: {
  indication: string;
  onHome: () => void;
  onOpenFeed: (indication: string) => void;
}) {
  const [changes, setChanges] = useState<CongressAbstract[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [minMat, setMinMat] = useState(0);

  const load = useCallback(() => {
    setLoading(true);
    setError(null);
    newsApi.feedCongressChanges(indication, minMat)
      .then(setChanges)
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  }, [indication, minMat]);

  useEffect(() => { load(); }, [load]);

  // Group by abstract (trajectory), order groups by their most material change.
  const groups = new Map<string, CongressAbstract[]>();
  for (const c of changes) {
    const key = `${c.meeting_code}::${c.abstract_number}`;
    const g = groups.get(key) ?? [];
    g.push(c);
    groups.set(key, g);
  }
  const ordered = [...groups.entries()].sort((a, b) => {
    const am = Math.max(...a[1].map((c) => c.materiality));
    const bm = Math.max(...b[1].map((c) => c.materiality));
    return bm - am;
  });

  return (
    <div className="flex-1 min-h-0 overflow-y-auto">
      <div className="max-w-4xl mx-auto px-8 py-8">
        <Breadcrumb indication={indication} onHome={onHome} onOpenFeed={onOpenFeed} crumb="Congress" />
        <div className="flex items-start justify-between gap-4 mt-1">
          <div>
            <h1 className="text-2xl font-extrabold text-brand-dark tracking-tight mb-1">Congress — {indication}</h1>
            <p className="text-sm text-slate-500 max-w-2xl">
              What was actually presented at tracked congresses — endpoint readouts, safety signals,
              session promotions, late-breakers — graded for materiality and interpreted, with the
              exact session provenance. Embargoed numbers appear only once each session's embargo lifts.
            </p>
          </div>
          <select
            value={minMat}
            onChange={(e) => setMinMat(Number(e.target.value))}
            className="text-[13px] border border-slate-200 rounded-md px-2 py-1.5 outline-none focus:border-brand shrink-0"
          >
            <option value={0}>All readouts</option>
            <option value={50}>Material (≥50)</option>
            <option value={75}>High impact (≥75)</option>
          </select>
        </div>

        <div className="mt-6 space-y-5">
          {loading && <Loading label="Loading congress readouts…" />}
          {error && <ErrorState message={error} />}
          {!loading && !error && ordered.length === 0 && (
            <EmptyState title="No congress readouts yet" hint="Run the congress-abstract detector (post-embargo) to populate this." />
          )}
          {!loading && ordered.map(([key, list]) => {
            const top = list[0];
            const peak = Math.max(...list.map((c) => c.materiality));
            return (
              <div key={key} className="bg-white border border-slate-200 rounded-xl overflow-hidden">
                <div className="px-5 py-3 border-b border-slate-100 flex items-start justify-between gap-3">
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <span className={`px-1.5 py-0.5 rounded text-[11px] font-bold tabular-nums ${matBand(peak)}`}>{peak}</span>
                      <span className="text-[14px] font-bold text-slate-800 truncate">{top.title || `${top.meeting_code} ${top.abstract_number}`}</span>
                    </div>
                    <div className="text-[12px] text-slate-400 mt-0.5">
                      {top.asset && <span className="text-brand font-medium">{top.asset}</span>}
                      {top.asset && top.company && ' · '}
                      {top.company}
                      {' · '}
                      <span className="text-slate-500">{top.congress || top.meeting_code}</span>
                      {top.session_code && <span> · {top.session_code}</span>}
                      {top.nct_id && (
                        <>
                          {' · '}
                          <a href={`https://clinicaltrials.gov/study/${top.nct_id}`} target="_blank" rel="noreferrer"
                            className="hover:text-brand inline-flex items-center gap-0.5">{top.nct_id}<ExternalLink className="w-3 h-3" /></a>
                        </>
                      )}
                    </div>
                  </div>
                </div>
                <div className="divide-y divide-slate-50">
                  {list.map((c) => (
                    <div key={c.id} className="px-5 py-3">
                      <CongressAbstractDiffRow
                        c={c}
                        showSoWhat
                        showProvenance
                        congress={c.congress || c.meeting_code}
                        sessionCode={c.session_code}
                        sessionType={c.session_type}
                      />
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
```

---

## FILE 6 — `c:\Dikshant\Platform\pharmapulse-ci v5\src\news\NewsApp.tsx`

### 6a. Import — beside the `TrialChangesPage` import (after real line 16)

```tsx
import { TrialChangesPage } from './TrialChangesPage';
import { CongressPage } from './CongressPage';
```

### 6b. `SettingsScreen` union — add `'congress'` (real line 21)

```tsx
export type SettingsScreen =
  | 'keywords' | 'criteria' | 'recipients' | 'filter' | 'allowlist' | 'sources'
  | 'coverage' | 'muted' | 'trialchanges' | 'congress';
```

### 6c. `SETTINGS_PERMISSION` — add entry beside `trialchanges` (real line 34)

```tsx
  muted: 'config.filters',
  trialchanges: 'config.filters',
  congress: 'config.congress',
```

(The prompt specifies `config.congress`; if the backend permission registry doesn't yet define it, fall back to `'config.filters'` as the v1/v2 plan suggested — both are one-line. Using the dedicated `config.congress` per the explicit instruction.)

The `View` union needs no edit: it already includes `| { name: SettingsScreen; indication: string }` (real line 41), so `'congress'` is automatically a valid view; and `SETTINGS_SCREENS` (real line 43) is derived from `SETTINGS_PERMISSION` keys, so the defense-in-depth permission bounce (real lines 59–63) covers it for free.

### 6d. Routing dispatch — insert after the `trialchanges` block (after real line 167)

```tsx
      {activeView.name === 'trialchanges' && (
        <TrialChangesPage
          indication={activeView.indication}
          onHome={() => setView({ name: 'home' })}
          onOpenFeed={(indication) => setView({ name: 'feed', indication })}
        />
      )}

      {activeView.name === 'congress' && (
        <CongressPage
          indication={activeView.indication}
          onHome={() => setView({ name: 'home' })}
          onOpenFeed={(indication) => setView({ name: 'feed', indication })}
        />
      )}
```

---

## Summary of touched files

| File | Kind | Anchor |
|---|---|---|
| `src\news\CongressAbstractDiff.tsx` | NEW | clone of `TrialChangeDiff.tsx` (111 lines) |
| `src\news\CongressPage.tsx` | NEW | clone of `TrialChangesPage.tsx` (112 lines) |
| `src\news\api.ts` | EDIT | types after L88/L175, `FeedNewsItem` L117, `ArticleDetail` L249, `KeywordTab` L263, methods after L482 |
| `src\news\FeedPage.tsx` | EDIT | import L16, inline block after L307, `ContentTypeChip` L409–412, `FeedSettingsMenu` unions L424/L429 + entry L435, `FlaskConical` import L3–7 |
| `src\news\ArticlePage.tsx` | EDIT | import L19, inline block after L427 |
| `src\news\NewsApp.tsx` | EDIT | import L16, `SettingsScreen` L21, `SETTINGS_PERMISSION` L34, routing after L167 |

## Key fidelity notes

- **Inline-only + thin-page model preserved**: congress data attaches as a `congress_change` sidecar on existing `FeedNewsItem`/`ArticleDetail` (no parallel feed); the dedicated `CongressPage` is a read-only trajectory view reached via the feed-settings menu, exactly like `TrialChangesPage`. No new App mode, no separate feed tab.
- **Embargo gate is server-side only** (v2 appendix §F): the frontend renders whatever `congress_change.changes[]` the API returns. Pre-lift, the API omits numeric rows, so the same component naturally shows bibliographic-only cards — the §H.1 E2E embargo assertion tests this without any frontend branch.
- **Shared-shape reuse**: `CongressAbstract` (timeline) is structurally a superset of the `DiffChange` the row renders, so it passes directly to `CongressAbstractDiffRow` just as `TrialChange` passes to `TrialChangeFieldRow` — no adapter.
- **Provenance label** exactly as specified: `Presented at <congress> · <session_code> · <session_type>`, built in `CongressProvenance` with null-filtering so a title-only (pre-data) card degrades to `Presented at ESMO 2026`.
- One verify-before-build caveat: confirm `config.congress` exists in the backend permission registry (RBAC seed); if absent, either seed it or use `config.filters` for the `SETTINGS_PERMISSION.congress` value — the only non-frontend dependency in this spec.
