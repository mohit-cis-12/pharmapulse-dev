# BC_HRP keyword-string robustness audit

**Date:** 2026-07-03 · **Feed:** Breast Cancer HR+/HER2- (`BC_HRP`) · **Method:** multi-agent audit (8 drug-class landscape auditors + 2 trial-acronym mappers + 1 matcher-mechanics auditor + adversarial verification) cross-checked against WebSearch / ClinicalTrials.gov, plus deterministic reconciliation against the live `assets.json`.

> **STATUS: APPLIED TO PRODUCTION 2026-07-03** (live DB, no rebuild, backed up). After a second adversarial re-verification pass, 5 trials and 1 asset were dropped as mis-indicated/unverifiable (see §4a/§4b). Shipped: **+14 assets (→218 asset rules), 74 trial acronyms (8 new trial rules / 227 terms), +134 vocab (→169), Absorb false-positive removed.** Smoke-tested: acronym-only + new-asset headlines route; the Absorb/stent article no longer routes. Remaining P2 (51 alias/brand-name gaps) NOT yet applied.
>
> Ship-ready data + pre-apply DB backup live in [`_ship_ready/`](./_ship_ready/).

---

## 1. Verdict — NOT "perfect, ship as-is"

The Excel is a **genuine depth upgrade but not a shippable replacement.** Loading it *as a replacement* would regress the feed; loading its *depth into the existing set* plus the two missing dimensions below makes the feed materially more robust.

Three blocking reasons it is not ship-as-is:
1. **It would drop coverage.** The WIP sheet (196 assets) is not a superset of the live set (319 assets). Replacing loses **127 assets incl. 8 high-priority** (Enfortumab vedotin, Taselisib, GDC-0927, Ladiratuzumab vedotin, SGN-B7H4V, LX-039, Binimetinib, LOXO-783).
2. **No trial acronyms anywhere.** The single biggest routing gap (see §4a). An acronym-only headline ("*SERENA-6 hits primary endpoint*") routes **nowhere** today.
3. **No disease/biomarker vocabulary and no backbone brand names** in the Excel; Sheet 1 is also paste-corrupted (§6).

**The correct action is a MERGE (§5), not a replace.**

---

## 2. Scope of the BC_HRP feed

The feed must catch, for hormone-receptor-positive / HER2-negative (incl. **HER2-low & the new HER2-ultralow** subset) breast cancer:

- **Endocrine backbone / SoC** — AIs (letrozole, anastrozole, exemestane), tamoxifen/toremifene, fulvestrant, GnRH agonists (goserelin, leuprolide, triptorelin). *News constantly references these as combo partners.*
- **CDK4/6 + next-gen CDK2/4/7** — palbociclib, ribociclib, abemaciclib; atirmociclib, dalpiciclib, lerociclib, and CDK2 (BLU-222, NKT3447).
- **Oral SERDs / PROTAC degraders** — elacestrant (approved), camizestrant, giredestrant, imlunestrant, palazestrant, vepdegestrant + a large China cohort.
- **PI3K / AKT / mTOR** — alpelisib, capivasertib, inavolisib, everolimus, gedatolisib, ipatasertib, mutant-selective PI3Kα (LOXO-783, STX-478).
- **ADCs** — T-DXd, Dato-DXd, sacituzumab govitecan/tirumotecan, patritumab deruxtecan (HER3), plus HER2/TROP2/HER3/LIV-1 pipeline.
- **PARP / DDR** — olaparib, talazoparib, niraparib, saruparib; ATR/WEE1/POLQ.
- **Biomarker subsets** — ESR1-mut (Y537S/D538G), PIK3CA-mut (H1047R/E545K), AKT1 E17K, PTEN-loss, endocrine resistance, post-CDK4/6.
- **Trial acronyms** for every franchise above.

---

## 3. How the Excel compares to the live platform

| Dimension | Live (`assets.json`) | Excel WIP sheet | Net |
|---|---|---|---|
| Asset breadth | **319** | 196 | Excel would **lose 127** (incl. 8 high) |
| Per-asset alias variants (hyphen/space/concat) | inconsistent | **excellent** | Excel **wins** — fold in |
| Company legal-entity aliases | thin | **excellent** | Excel **wins** — helps Google discovery + entity graph |
| Trial acronyms | none | none | **both fail** — add (§4a) |
| Disease/biomarker vocabulary | in `bc_keyword_terms.txt` (basic) | none | **enrich** (§4c) |
| Priority / group / indication columns | present | dropped | keep live's |
| Data integrity | clean | **Sheet 1 paste-corrupted** | ingest neither sheet raw |

**Takeaway:** the Excel's value is *depth* (aliases + companies) on ~196 assets. Keep the 319-asset breadth; graft the depth on.

---

## 4. What must be ADDED to make the feed robust

### (a) P0 — Trial-acronym column (biggest gap) — 79 verified acronyms
Currently no acronym routes. Add a `trial_acronym` topical column (it can route on an acronym hit alone under `strict_topic_match`). Full map in [`_ship_ready/trial_acronyms.csv`](./_ship_ready/trial_acronyms.csv). Highlights:

- **CDK4/6:** monarchE, MONARCH-2/3, postMONARCH, NATALEE, MONALEESA-2/3/7, PALOMA-2/3, PALLAS, PENELOPE-B, SONIA, PADA-1, DAWNA-1/2
- **SERD/degrader:** EMERALD, ELEVATE, ELECTRA, ELCIN, ADELA (elacestrant); SERENA-1/2/4/6, CAMBRIA-1/2 (camizestrant); persevERA, lidERA, evERA, coopERA, acelERA, pionERA, heredERA (giredestrant); EMBER-3/4 (imlunestrant); OPERA-01/02 (palazestrant); VERITAC-2/3, TACTIVE-U (vepdegestrant); ELAINE-1/2/3 (lasofoxifene)
- **PI3K/AKT:** SOLAR-1, BYLieve (alpelisib); CAPItello-291/292 (capivasertib); INAVO120/121/122/123 (inavolisib); VIKTORIA-1/2 (gedatolisib)
- **ADC:** DESTINY-Breast04/06/08/09 (T-DXd); TROPION-Breast01/02 (Dato-DXd); ASCENT-07 (SG)
- **PARP/DDR:** OlympiA, OlympiAD, EMBRACA, PETRA, EvoPAR-Breast01

### (b) P1 — 15 verified new assets — [`_ship_ready/new_assets.json`](./_ship_ready/new_assets.json)
Confirmed real + in-scope via WebSearch/CT.gov (8 rejected as out-of-scope/hallucinated: Adavosertib, Azenosertib, FS-1502, LCB84, OBI-992, Senaparib, Trastuzumab botidotin/A166, Trilaciclib).

| Asset | Priority | Company | Note |
|---|---|---|---|
| Puxitatug samrotecan (AZD8205) | high | AstraZeneca | B7-H4 ADC, dedicated HR+/HER2- expansion, FDA Fast Track |
| DB-1310 | high | DualityBio/BioNTech | HER3 ADC, Fast Track for HR+/HER2- |
| Mocaciclib (Q901) | high | Qurient | CDK7i, Ph2 + fulvestrant post-CDK4/6 |
| Toremifene | high | Orion/GTx | approved SERM, 1L ER+ metastatic |
| Triptorelin | high | Ipsen/Debiopharm | GnRH backbone (SOFT/TEXT) |
| Emiltatug ledadotin (XMT-1660) | medium | Mersana | B7-H4 ADC, HR+ cohort |
| MRG002 | medium | Shanghai Miracogen | HER2 ADC, HER2-low |
| MEN1611 (izorlisib) | medium | Menarini | PI3Kα, Ph2 PIK3CA/PTEN-altered |
| Camonsertib | medium | Repare | ATR, +talazoparib DDR-mut |
| Lunresertib | medium | Repare/Debiopharm | PKMYT1, +camonsertib |
| Durvalumab | medium | AstraZeneca | IO combos ER+/HER2- |
| Borestrant (ZB716) | medium | EnhancedBio/Zenopharm | oral SERD, ENZENO |
| Venadaparib | low | Idience/Ildong | PARP, HRD/BRCA |
| Bazedoxifene (+CE) | low | Pfizer | risk-reduction / window-of-opportunity |
| IST-477 | low | Isosterix | ER degrader, IND-enabling |

### (c) P1 — 30 biomarker/subtype vocabulary phrases — [`_ship_ready/vocab_additions.txt`](./_ship_ready/vocab_additions.txt)
Append to `bc_keyword_terms.txt` (content routing). Key adds: **her2-ultralow**, endocrine resistance, **cdk4/6 inhibitor resistance / post-cdk4/6**, ESR1 hotspots (**Y537S, D538G, E380Q**), PIK3CA hotspots (**H1047R, E545K**), **AKT1 E17K**, **PTEN loss**, luminal A/B, Ki-67, Oncotype DX, adjuvant/neoadjuvant settings, pre/postmenopausal, visceral crisis.

### (d) P2 — 51 alias-variant fixes — [`_ship_ready/alias_gaps.csv`](./_ship_ready/alias_gaps.csv)
Mostly **missing brand names on the backbone** (Nolvadex, Arimidex, Zejula, Rubraca, Yervoy, Opdivo, Tecentriq, Imfinzi) and missing hyphen/space/concat variants. Also fixes a misspelled `Astrazenca` company and consolidates the `TYK-0540` vs `TYK-00540` duplicate.

### (e) P0 bug — remove false-positive asset terms **already live**
`"Absorb"` / `"Absorb BVS"` are ASSET match-terms on the Everolimus rule — but *Absorb BVS is Abbott's coronary stent.* Via the asset short-circuit, any cardiology article saying "absorb" routes into BC. **Fix independently of this Excel** (delete the two terms / add to `_META_STOP`).

---

## 5. The correct ship plan (MERGE, not replace) — pending approval

1. **Keep** the 319-asset `assets.json` as the breadth source of truth.
2. **Enrich** each existing asset with the WIP sheet's alias + company variants (idempotent update).
3. **Add** the 15 new assets (`new_assets.json`) via `load_keyword_rules_from_assets.py` (idempotent on slug).
4. **Add** the `trial_acronym` column + the 79 acronyms (needs a small loader addition — trial-acronym support — or a `set_trial_acronyms.py`).
5. **Append** the 30 vocab phrases to `bc_keyword_terms.txt` → `set_feed_keyword_terms.py`.
6. **Fix** the Absorb/Absorb-BVS false positive + the 51 alias gaps.
7. Auto-generate the three separator variants for every code in the loader (one-function fix, closes 45 gaps permanently).
8. Rebuild + verify on staging, then promote.

---

## 6. Mechanical caveats (matcher contract)

- Matching is word-boundary, case-insensitive, **terms < 4 chars silently skipped**, **asset column short-circuits**, `strict_topic_match` ON (company/other alone never routes; indication/trial_acronym are topical and can).
- **Every code needs 3 variant forms** (hyphen / space / concatenated) — `SGN-B6A` ≠ `SGN B6A` ≠ `SGNB6A`.
- **Company aliases are inert for routing** (valuable only for Google discovery recall + entity graph). This is why trial acronyms matter.
- **Do not ingest Sheet 1** — rows ~52 & ~86 collapsed ~80 assets into two CSV-corrupted cells. `assets.json` is the clean source.
