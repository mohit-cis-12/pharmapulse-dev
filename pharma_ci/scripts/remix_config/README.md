# Remix Therapeutics — onboarding pack

Client: **Remix Therapeutics (RMTX)**. Defended asset: **REM-422**, an RNA MYB degrader,
in adenoid cystic carcinoma (NCT06118086, trial ARIA) and AML.

Built from the 7 Aug 2026 handover in `C:/Dikshant/remix/` by
[`../build_remix_assets.py`](../build_remix_assets.py). **Nothing in this pack is
hand-edited** — regenerate it rather than patching a file, or the next rebuild silently
reverts you.

## Three flat feeds, no parent

`AML` and `ACC` are unrelated diseases sharing exactly one asset (REM-422, the client's
own). `MYB` is the target class Remix competes in — 9 of its 11 assets appear on no other
sheet. There is no parent key and no broadcast gate: the union scan in
`materiality.content_indications` already routes an article to every feed whose vocabulary
it matches, which is all three flat feeds need.

| feed | label | assets | company monitors | sources | routing terms |
|---|---|---|---|---|---|
| `AML` | Acute Myeloid Leukemia | 183 | 156 | 270 | 8 |
| `ACC` | Adenoid Cystic Carcinoma | 33 | 31 | 44 | 17 |
| `MYB` | MYB (target class) | 11 | 8 | 8 | 9 |

422 records total → 422 Google monitors + 422 PubMed sources.

## Regulator coverage — `remix_regulator_reuse.csv`

The bookmark export contains **no regulator sources** (the one Drugs@FDA link sits in an
unrouted root folder, and it is the bare `index.cfm` landing page rather than the
`?event=report.page` form every shipped pack uses). So the three feeds would have had zero
FDA/EMA/MHRA/PMDA coverage.

This file re-points BC_HRP's 58 curated regulator sources at AML/ACC/MYB — the same trick
`kras_config/kras_regulator_reuse.csv` uses. `import_sources_csv.py` is idempotent on
`Source.url`, so the 58 URLs that already exist are **skipped**, and only the
`source_feeds` links are added: **0 new Sources, 174 new links**. Zero curation cost, zero
duplicate crawling — the page is fetched once and routed to every feed it is about.

## Regenerate

```sh
cd pharma_ci
python scripts/build_remix_assets.py --keywords "C:/Dikshant/remix/AML & ACC Keyowrds-Final (1).xlsx" --outdir scripts/remix_config
python scripts/build_remix_assets.py --bookmarks "C:/Dikshant/remix/bookmarks_8_7_26.html"           --outdir scripts/remix_config
python scripts/build_remix_assets.py --keywords "C:/Dikshant/remix/AML & ACC Keyowrds-Final (1).xlsx" --trials --outdir scripts/remix_config
```

Optional cross-check against the client's 245 Google Alerts (read-only, writes nothing):

```sh
python scripts/build_remix_assets.py --keywords "…xlsx" --alerts "…Google_Alerts_Search_Strings.xlsx" --audit-alerts
```

## The 3-character trap — read before changing the vocabulary

Two independent filters drop short tokens:

* `load_keyword_rules_from_assets._is_asset_like` — needs a digit, a hyphen, or ≥6 chars,
  else the term is deleted from the compiled query. Silently.
* `materiality.content_indications` (`:193`) — only matches `keyword_terms` of ≥4 chars.

**`AML`, `ACC` and `MYB` are all 3 characters** with no digit and no hyphen, so all three
feed names fail *both*. KRAS escaped this by being exactly 4 characters.

Consequence, stated plainly because it is a real coverage limit and not something code can
fix: an article whose only disease token is the bare acronym will not content-route. In
practice the body almost always spells the disease out at least once and the scan reads
title+body, so inclusion mostly survives; what degrades is the `subject` flag, which is
title-only. Assets still route via their own `keyword_rule` regardless.

The generated `*_keyword_terms.txt` files **omit** the bare acronym rather than emit a term
that gets silently dropped, and say so in a header comment.

## Data repairs applied at build time

The client's workbook is the hand-off of record and stays byte-identical to what they sent;
every repair lives in the converter where it is reviewable and reversible.

| repair | where | why |
|---|---|---|
| `RVU120Romaciclib` → two terms | ACC r10 | missing semicolon fused two aliases into an unmatchable token |
| `LP-118LP118` → two terms | AML r67 | same |
| `IL-3` / `IL 3` dropped | AML | IL-3Rα **is** CD123 and the sheet carries ~8 CD123-directed assets; a bare IL-3 term mis-attributes all of them to one row |
| `SHR-1921`, `IMMU0132`, `SLS-0009`, `E-708` dropped | various | typos of a canonical form already in the same OR-group — zero recall cost |
| `Jansen` → Janssen | ACC r20 | sponsor typo; breaks the company monitor. **Flagged to the client for confirmation** |
| `Cellesta biotech` → Cellestia Biotech | ACC r7 | same; correct spelling appears in the client's own bookmarks |
| `Merck & Co.` → `Merck & Co` / `MSD` / `Merck Sharp & Dohme` | AML r160 | the legal-suffix strip left a dangling `Merck &`, unmatchable once `re.escape`'d |
| `CAR-γδT cells` → ASCII siblings | AML r48 | matching is Unicode-aware so the stored form works, but every ASCII rendering a publisher prints would miss |
| 15 ordinary-English acronyms → compound form only | all sheets | `keyword_rules.feeds_for_text` scans system-wide with no per-source scoping, so a bare `ACHIEVE` tags any article containing that word |
| non-trial values ignored | AML r70/r136, others | `Base Therapeutics` (a company), `INA03` (the asset), `HOVON`, `PrECOG` (cooperative groups) sat in the trial column |

Two bugs in the reference converter were found and fixed here rather than inherited:

* **`_LEGAL` regex** — `Co\.\b` can never match a `Co.` that ends the string (a period is
  not a word character, so there is no boundary to its right). That leaked 7 unmatchable
  company tokens. The boundary now goes *before* the alternation with an optional trailing
  period.
* **`_merge_duplicates`** keyed on the *first* alias only, so real same-drug pairs listed
  under different lead names survived as two records. Keying on **any** shared alias merged
  `INQOVI`→`ASTX727` and `Anlotinib`→`AL-3818`.

## Company monitors are grouped per CELL, not per token

The client writes the company column as `Astex Pharmaceuticals;ASTX;Taiho Oncology;Otsuka
Holdings` — name, ticker, partners. Treating each token as its own company (what the KRAS
converter did, its sheet carrying no tickers) produced **both** `Astex Pharmaceuticals
(co-only)` **and** `ASTX (co-only)`; 49 of AML's 212 company records were bare stock
tickers standing alone. Grouping by the cell's first token and folding the rest in as
aliases removed 69 duplicate queries and keeps the ticker as a legitimate OR-alternative —
press releases really do print `(NASDAQ: RMTX)`.

Short tokens are safe *here* in a way they would not be alone: the emitted query is
`(disease vocabulary) AND (company group)`, so even a 3-letter ticker can only match inside
an article that already satisfies the feed guard.

## Deliberately not loaded

* **9 patent links** (`patentscope.wipo.int` ×6, `ppubs.uspto.gov` ×2, `wipo.int` ×1).
  There is no patent connector in `pharma_ci/crawler/`, and two carry expired `requestToken`
  JWTs that are dead outside the analyst's browser. Skipped and *reported* with document
  numbers — `WO2025019318`, `WO2025230951`, `WO2025198961`, `EP459880219`, `WO2024238793`,
  `US12233072`, `US20200022990` — the same treatment `build_kras_assets` gives EU CTIS. A
  category the client explicitly curated must not vanish silently.
* **23 bookmarks outside the AML/ACC/MYB folders** (root level and `To check`). Not routed
  rather than guessed at; a wrong `feed_key` is worse than none.
* **138 social links**, **169 duplicates**, **9 query-string URLs**, **1 EU CTIS page**,
  **4 junk** (an auth-walled SharePoint doc, the client's own admin panel, a typo'd host
  whose correct spelling is also bookmarked).

## Known gaps

* **4 trials are registered outside ClinicalTrials.gov**, so CT.gov history-based change
  detection cannot see them. Loadable as trial-identity match terms.
  `ACTRN12624000180516` is **Balamenib's only trial id**; also `KCT0011322` (PIN-5018) and
  EUCT `2023-505828-58-00` (which also has a CT.gov id, so nothing is lost there).
* **Open client questions** — feed structure, whether the AML book is all-comers, the
  missing AML chemotherapy backbone, and the all-`High` priority on ACC/MYB. See the
  question list sent 7 Aug 2026.

## Load order (staging first — NOT yet run)

```sh
python scripts/register_indication.py AML "Acute Myeloid Leukemia" --ct-gov-query '…'
python scripts/register_indication.py ACC "Adenoid Cystic Carcinoma" --ct-gov-query '…'
python scripts/register_indication.py MYB "MYB (target class)"
python scripts/import_sources_csv.py scripts/remix_config/remix_sources.csv
for F in AML ACC MYB; do
  python scripts/set_feed_keyword_terms.py $F scripts/remix_config/$(echo $F | tr A-Z a-z)_keyword_terms.txt
  python scripts/load_keyword_rules_from_assets.py $F scripts/remix_config/$(echo $F | tr A-Z a-z)_assets.json
  python scripts/load_query_sources_from_assets.py $F scripts/remix_config/$(echo $F | tr A-Z a-z)_assets.json --no-ctgov
done
python scripts/set_trial_acronyms.py AML scripts/remix_config/remix_trial_acronyms.csv
```

**`register_indication.py` must run before `import_sources_csv.py`** — the source importer
resolves `feed_key` against `therapy_areas`, and a feed that does not exist yet takes the
sources with it.
