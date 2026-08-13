"""Per-feed content-SCOPE gates — narrow a feed to its true clinical scope.

Content routing (``materiality.tag_indications``) decides which feed an article is
ABOUT by a keyword scan, but a keyword scan cannot express a feed's *sub*-scope.
The Breast-Cancer feed is scoped to **HR+/HER2-** disease and to commercial /
clinical intelligence — yet a scan for "breast cancer" also tags triple-negative
and HER2-positive trials, plus a long tail of non-therapeutic noise (surgery-
technique, imaging/diagnostic, radiotherapy, survivorship, and bench science) and
cross-tagged *other*-cancer items. Those are exactly what an analyst calls noise.

This module supplies a high-precision, deterministic OUT-OF-SCOPE predicate that
enrichment applies to drop a feed's membership for an off-scope article, plus a
generic :func:`apply_scope_gates` dispatcher so other feeds can define a scope
later. It is deliberately conservative: an explicit IN-SCOPE signal (HR+/HER2-
receptor status or a tracked HR+/HER2- asset) ALWAYS keeps an item, so a real
development is never dropped for merely co-mentioning a modality word.

Calibrated against the live feed: of 718 members it dropped 173 (32 wrong-subtype,
113 non-therapeutic/bench, 19 regulator index-pages, 9 other-cancer) with zero
false-drops among items carrying a commercial signal (approval/deal/phase/readout).
"""
from __future__ import annotations

import re

# --- IN-SCOPE: HR+/HER2- receptor status, drug classes, tracked assets --------
# ANY of these keeps the item regardless of other signals — the anti-false-drop
# guard. Distinctive multi-char phrases (substring, case-insensitive; matches
# plural/compound forms). Brand + INN + code names for the tracked HR+/HER2-
# pipeline mirror the analyst's Google-Alert / CT.gov asset strings.
_IN_SCOPE = re.compile("|".join([
    r"er-positive", r"er positive", r"estrogen receptor[- ]positive",
    r"oestrogen receptor[- ]positive", r"hr-positive", r"hr positive",
    r"hormone[- ]receptor[- ]positive", r"her2-negative", r"her2 negative",
    r"her2-low", r"her2 low", r"her2-ultralow", r"luminal", r"endocrine therap",
    r"endocrine[- ]resistan", r"cdk4/6", r"cdk4", r"cdk 4/6", r"aromatase inhibitor",
    r"estrogen receptor degrader", r"selective estrogen receptor", r"pik3ca", r"pi3k",
    r"akt inhibitor",
    r"elacestrant", r"orserdu", r"ribociclib", r"kisqali", r"palbociclib", r"ibrance",
    r"abemaciclib", r"verzenio", r"fulvestrant", r"faslodex", r"letrozole", r"anastrozole",
    r"exemestane", r"tamoxifen", r"endoxifen", r"capivasertib", r"truqap", r"alpelisib",
    r"piqray", r"inavolisib", r"camizestrant", r"vepdegestrant", r"arv-471", r"arv471",
    r"imlunestrant", r"giredestrant", r"lasofoxifene", r"everolimus", r"afinitor",
    r"gedatolisib", r"taselisib", r"lerociclib", r"tucidinostat", r"datopotamab",
    r"dato-dxd", r"trastuzumab deruxtecan", r"enhertu",
    # HISTOLOGY (analyst decision 2026-08-13). The scope statement is written in RECEPTOR
    # language, but a large class of coverage is written in HISTOLOGY language and never states
    # receptor status at all — "Invasive Lobular Carcinoma: Diagnosis, Trials and What's Changing"
    # carried no in-scope signal, so the modality/bench lists were free to drop it. Roughly 70% of
    # invasive lobular carcinoma is HR+/HER2-, which makes it disproportionately the
    # endocrine-driven population the seven focus mechanisms target: keeping the majority that is
    # ours is the right trade against admitting the minority that is not.
    # SAFE because the HER2-positive and wrong-subtype hard-outs are evaluated BEFORE this list
    # (verdict steps 2-3 vs step 5), so a HER2+ or triple-negative lobular article still drops.
    r"invasive lobular", r"lobular carcinoma", r"lobular breast",
    r"invasive ductal", r"ductal carcinoma",
]), re.I)
# short/ambiguous in-scope tokens need a word boundary
# ILC/IDC/DCIS are the histology abbreviations; they are 3-4 chars and would collide as bare
# substrings ("ilc" inside "silcon", "idc" inside "midcycle"), so they live here rather than above.
_IN_SCOPE_WB = re.compile(
    r"(?<![a-z0-9])(er\+|hr\+|t-dxd|serds?|ilc|idc|dcis)(?![a-z0-9])", re.I)
# ASSET/CLASS-only in-scope — the drug names and drug classes from _IN_SCOPE, with the receptor
# and histology terms deliberately excluded. This is what "names a tracked asset" means for the
# franchise carve-out: a receptor status ("HR+") or a histology ("invasive lobular") describes a
# POPULATION, and a population can never be the thing that exempts an article FROM a population
# filter. Using the full _IN_SCOPE there let any HER2+ approval headline through.
_FRANCHISE_ASSET = re.compile("|".join([
    r"endocrine therap", r"endocrine[- ]resistan", r"cdk4/6", r"cdk4", r"cdk 4/6",
    r"aromatase inhibitor", r"estrogen receptor degrader", r"selective estrogen receptor",
    r"pik3ca", r"pi3k", r"akt inhibitor",
    r"elacestrant", r"orserdu", r"ribociclib", r"kisqali", r"palbociclib", r"ibrance",
    r"abemaciclib", r"verzenio", r"fulvestrant", r"faslodex", r"letrozole", r"anastrozole",
    r"exemestane", r"tamoxifen", r"endoxifen", r"capivasertib", r"truqap", r"alpelisib",
    r"piqray", r"inavolisib", r"camizestrant", r"vepdegestrant", r"arv-471", r"arv471",
    r"imlunestrant", r"giredestrant", r"lasofoxifene", r"everolimus", r"afinitor",
    r"gedatolisib", r"taselisib", r"lerociclib", r"tucidinostat", r"datopotamab",
    r"dato-dxd", r"trastuzumab deruxtecan", r"enhertu",
]), re.I)
_FRANCHISE_ASSET_WB = re.compile(r"(?<![a-z0-9])(t-dxd|serds?)(?![a-z0-9])", re.I)

# RECEPTOR-only in-scope (subtype status, NOT drug names) — the qualifier that
# rescues an item whose title names a wrong subtype (e.g. "HER2-Positive and
# HER2-Low" or "HR+/HER2+"), distinct from a bare tracked-drug name which must NOT.
_RECEPTOR_IN_SCOPE = re.compile("|".join([
    r"er-positive", r"er positive", r"estrogen receptor[- ]positive",
    r"oestrogen receptor[- ]positive", r"hr-positive", r"hr positive",
    r"hormone[- ]receptor[- ]positive", r"her2-negative", r"her2 negative",
    r"her2-low", r"her2 low", r"her2-ultralow", r"luminal",
]), re.I)

# --- HER2-POSITIVE: out of scope even when the tumour is ALSO HR+/ER+ ---------
# Scope statement (analyst, 2026-08-11): "Exclude HER2+ and TNBC." HR+/HER2+ is
# HER2-POSITIVE disease — it is treated on a HER2-directed backbone and belongs to
# a different competitive landscape — so the HR+ half must NOT re-admit it. This
# deliberately REVERSES the earlier behaviour (a bare `HR+` in "HR+/HER2+" hit
# _PAREN_RECEPTOR, which both defeated the HER2+ hard-drop and then rescued the
# item as in-scope; workbook defect #7).
#
# Only a genuine HER2-NEGATIVE / HER2-low signal rescues a HER2-positive title —
# never an HR+/ER+ one. So an article spanning BOTH populations ("HER2-Positive
# and HER2-Low") is still kept, because HER2-low IS HER2-negative disease.
_HER2_POSITIVE = re.compile("|".join([
    r"her2-positive", r"her2 positive", r"her2-enriched", r"her2 enriched",
    r"her2-amplified", r"her2 amplified", r"dual-positive", r"triple-positive",
]), re.I)
_HER2_POSITIVE_WB = re.compile(r"(?<![a-z0-9])her2\s*\(?\s*\+", re.I)
# HER2-NEGATIVE-specific (the ONLY rescue for a HER2-positive title). Kept separate
# from _RECEPTOR_IN_SCOPE, which also carries the HR+/ER+ terms that must not rescue.
_HER2_NEGATIVE = re.compile("|".join([
    r"her2-negative", r"her2 negative", r"her2-low", r"her2 low",
    r"her2-ultralow", r"her2 ultralow", r"her2-null", r"her2 null",
]), re.I)
_HER2_NEG_SIGN = re.compile(r"(?<![a-z0-9])her2\s*\(?\s*[\-–−](?![a-z(])", re.I)

# --- FRANCHISE CARVE-OUT: asset-level news is never lost to a population filter -
# Scope statement: "Ensure that you capture any relevant updates related to clinical
# trials, regulatory changes, pipelines, partnerships, or company developments that
# pertain to these mechanisms" — i.e. NO news about a tracked asset may be missed.
#
# That collides with "Exclude HER2+" exactly once in practice: a REGULATORY or
# CORPORATE event for an asset we track, in an adjacent population. "FDA Approves
# Pfizer's IBRANCE for HR+/HER2+ Metastatic Breast Cancer" is a label expansion for a
# tracked CDK4/6 drug — franchise news that moves the competitive picture — while
# "Targeting Aurora A Kinase in Advanced HR+/HER2+" is somebody else's trial.
#
# The discriminator is EVENT TYPE, not population: a material event (approval, CRL,
# designation, submission, deal) NAMING A TRACKED ASSET survives a population filter;
# ordinary clinical / trial / bench content in that population does not. Requires the
# event word in the TITLE (a real approval headline says so) — a passing "FDA" in a
# body paragraph is not enough.
_FRANCHISE_EVENT = re.compile("|".join([
    r"\bapprov", r"\bauthoris", r"\bauthoriz", r"\bclearance\b",
    r"complete response letter", r"\bcrl\b", r"priority review", r"breakthrough therapy",
    r"fast track", r"orphan drug", r"label expansion", r"accepts?\b.{0,24}\bfiling",
    r"\bsnda\b", r"\bbla\b", r"\bmaa\b", r"\bchmp\b", r"\bpdufa\b", r"\bwithdraw",
    r"acquisition", r"acquires?\b", r"partnership", r"collaborat", r"licensing",
    r"licence agreement", r"license agreement", r"merger", r"milestone payment",
]), re.I)

# parenthetical / sign receptor notation, SIGN-AWARE: hormone-receptor POSITIVE
# (ER+, HR+, PR+, incl. "ER(+)") or HER2-NEGATIVE (HER2-, "HER2(-)") are in scope.
# Must NOT treat "HER2+" (HER2-positive = out of scope) as an in-scope signal.
# The HER2-negative sign must be a STANDALONE minus (HER2-, HER2(-), ER+/HER2-),
# never the hyphen inside "HER2-positive" — so require a non-letter after it.
_PAREN_RECEPTOR = re.compile(
    r"\b(?:er|hr|pr)\s*\(?\s*\+|\bher2\s*\(?\s*[\-–−](?![a-z(])", re.I)

# --- IN-SCOPE: the mechanism classes this feed is specifically focused on ------
# Scope statement (analyst, 2026-08-11): KAT6 · CDK4/6 · SERD · PROTAC · CDK7 ·
# PI3K · PAM (PI3K/AKT/mTOR) — "do not miss any relevant clinical, regulatory,
# trial, pipeline, partnership, or company updates related to these mechanisms".
#
# WHY THIS EXISTS: _IN_SCOPE above is a hand-curated ~40-term list that has drifted
# far out of sync with the 333 assets in scripts/bc_config/assets.json. Discovery
# (keyword_rules) knows every KAT6/CDK7 asset; the SCOPE GATE did not know one of
# them. So these stories survived only by luck — "Samuraciclib plus fulvestrant"
# was kept only because *fulvestrant* is listed, while "Samuraciclib monotherapy
# mechanism of action in cell lines" was DROPPED as modality:cell line. A named
# mechanism is now an absolute in-scope signal, exactly like a tracked asset.
#
# DELIBERATELY SPECIFIC — class names and clinical asset codes only. Bare pathway
# words (`mtor`, `pten`, `akt`, `pi3k` alone) are NOT added as absolute rescues:
# they appear constantly in cell-biology abstracts, and rescuing on them would
# re-admit exactly the bench literature the July cleanup removed. Only qualified
# forms ("mTOR inhibitor", "PAM pathway") and real drug names. Asset names below
# were each verified present in assets.json, so this list tracks real programs.
# NB `pi3k` / `pik3ca` / `akt inhibitor` already live in _IN_SCOPE — not repeated.
_MOA_IN_SCOPE = re.compile("|".join([
    # KAT6
    r"kat6", r"kat 6", r"prifetrastat", r"pf-?07248144", r"op-?3136",
    # CDK7
    r"cdk7", r"cdk 7", r"samuraciclib", r"ct-?7001",
    # CDK4/6 (beyond the three marketed drugs already in _IN_SCOPE)
    r"cdk4/6 inhibitor", r"cdk 4/6 inhibitor", r"cdk6", r"atirmociclib",
    r"pf-?07220060", r"dalpiciclib", r"shr-?6390", r"culmerciclib", r"tqb-?3616",
    # SERD / oral SERD / CERAN (complete ER antagonist)
    r"oral serd", r"selective estrogen receptor degrader", r"palazestrant",
    r"op-?1250", r"amcenestrant", r"rintodestrant", r"borestrant", r"zn-?c5",
    r"complete estrogen receptor antagonist",
    # PROTAC / targeted protein degradation
    r"protac", r"proteolysis[- ]targeting chimera", r"targeted protein degrad",
    r"protein degrader",
    # PI3K (pathway-selective assets; the bare pathway words stay out)
    r"pi3k-?alpha", r"rly-?2608", r"zovegalisib", r"serabelisib",
    # PAM pathway (PI3K/AKT/mTOR) — qualified forms + named assets only
    r"pam pathway", r"pi3k/akt/mtor", r"pi3k-akt-mtor", r"mtor inhibitor",
    r"pan-?akt", r"akt1 ", r"ipatasertib",
]), re.I)

# --- OUT-OF-SCOPE: other subtype (not HR+/HER2-) ------------------------------
_SUBTYPE_OUT = re.compile("|".join([
    r"triple-negative", r"triple negative", r"her2-positive", r"her2 positive",
    r"her2-enriched", r"her2 enriched", r"her2-amplified", r"inflammatory breast",
    # HER2-directed therapy implies a HER2-POSITIVE population. An in-scope signal
    # (HER2-low, or a tracked HR+/HER2- asset such as trastuzumab DERUXTECAN) is
    # tested first and rescues the legitimate HER2-low ADC case.
    r"anti-her2", r"anti her2", r"her2-targeted", r"her2 targeted", r"anti-her2-targeted",
]), re.I)
_SUBTYPE_OUT_WB = re.compile(r"(?<![a-z0-9])(tnbc|her2\+)(?![a-z0-9])", re.I)
# SOFT wrong-subtype signals: drop an item that names a HER2-directed modality but
# carries NO in-scope signal — yet must NOT override the tracked-asset rescue (a
# tumor-agnostic Enhertu/T-DXd approval names "HER2-directed" but is franchise read-
# through for a tracked HR+/HER2- asset). So these run ONLY after the in-scope test,
# never in the hard title path.
_SUBTYPE_OUT_SOFT = re.compile(r"her2-directed|her2 directed", re.I)

# --- OUT-OF-SCOPE: non-therapeutic / non-commercial modality ------------------
# surgery · radiation · imaging/diagnostics · screening · survivorship/QoL ·
# bench science · epidemiology/health-services. Distinctive stems (substring).
_MODALITY_OUT = re.compile("|".join([
    r"axilla", r"lymph node dissection", r"sentinel lymph node", r"sentinel node",
    r"mastectomy", r"lumpectomy", r"breast reconstruction", r"oncoplastic", r"tissue expander",
    r"breast-conserving", r"breast conserving", r"conserving surgery", r"breast augmentation",
    r"intraoperative", r"nerve block", r"tumor margin", r"tumour margin",
    r"radiotherap", r"radiation therap", r"radiation technique", r"radiation-induced",
    r"irradiation", r"brachytherap", r"stereotactic",
    r"partial breast irradiation", r"mammograph", r"ultrasound", r"tomosynthesis", r"radiomics",
    r"breast density", r"cryoablation", r"elastography", r"gadolinium",
    # `screening` REMOVED (2026-08-13): it is ordinary trial-enrolment vocabulary — "screening
    # failure rate", "screened 1,200 patients" — so it dropped in-scope trial coverage. The
    # genuine screening/diagnostic sense is already carried by mammograph / tomosynthesis /
    # breast density / ultrasound above.
    r"survivor", r"quality of life", r"psychosocial", r"physical activity", r"lymphedema",
    r"patient navigation", r"neuropath", r"financial toxicity", r"palliativ", r"menopausal symptom",
    r"ferroptosis", r"in vitro", r"in silico", r"nanoparticle", r"nanodrug", r"nanomedicine",
    r"nanocomposite", r"nanoplatform", r"nanodroplet", r"transcriptomic", r"single-cell",
    r"microrna", r"circular rna", r"circrna", r"lncrna", r"exosom", r"extracellular vesicle",
    r"organoid", r"zebrafish",
    r"mouse model", r"cell line", r"photothermal", r"photocatalytic", r"microfluidic", r"crispr",
    r"methylation", r"autophagy", r"apoptosis", r"signaling pathway", r"immunohistochem",
    r"deubiquitinase", r"green-synthesized", r"prodrug micelle", r"tca cycle", r"glutamine",
    r"epithelial-to-mesenchymal", r"peptide inhibitor", r"chemical probe",
    r"disparities", r"epidemiolog", r"nomogram", r"socioeconomic",
    r"bibliometric", r"knowledge domains",
    # `mortality` and `prevalence` REMOVED (2026-08-13): both are ordinary commercial-intelligence
    # vocabulary, not modality signals. Every overall-survival readout discusses mortality, and
    # market-sizing inside a company development discusses prevalence. `epidemiolog` and
    # `socioeconomic` still carry the genuine health-services sense.
]), re.I)
_MODALITY_OUT_WB = re.compile(
    r"(?<![a-z0-9])(mri|pet/ct|pet-ct|pet/mr|68ga|18f|177lu|seer|cipn|diet|fasting|yoga|"
    r"exercise|biopsy|ablation|incidence|fatigue|cognitive|survey|dosimetry)(?![a-z0-9])", re.I)

# --- OUT-OF-SCOPE: pre-clinical / bench-science / discovery literature --------
# The broad "(Breast OR Mammary) AND Cancer" PubMed monitor surfaces a long tail
# of mechanism / cell-biology / discovery papers with no commercial-CI value.
# These fire ONLY on items with NO in-scope signal (the in-scope test runs first),
# so a genuine HR+/HER2- drug readout that happens to describe a mechanism is safe.
_BENCH_OUT = re.compile("|".join([
    r"breast cancer cells", r"cancer cell line", r"tumor microenvironment",
    r"tumour microenvironment", r"immune microenvironment", r"tumor-infiltrating",
    r"xenograft", r"\bin mice\b", r"\bmurine\b", r"cell proliferation", r"cell migration",
    r"cell invasion", r"cell viability", r"promotes breast cancer", r"inhibits breast cancer",
    r"suppresses breast cancer", r"drives breast cancer", r"breast cancer progression",
    r"prognostic biomarker", r"prognostic marker", r"prognostic signature",
    r"prognostic gene", r"prognostic model", r"prognostic value", r"prognostic nomogram",
    r"molecular mechanism", r"signalling", r"signaling pathway", r"gene expression",
    r"overexpression", r"knockdown", r"knockout",
    r"epithelial-mesenchymal", r"stemness", r"proliferation and migration", r"tumorigenesis",
    r"tumour growth", r"tumor growth", r"drug resistance mechanism", r"chemoresistance",
    # `bone metastasis` / `lung metastasis` REMOVED (2026-08-13): metastatic HR+/HER2- trial
    # coverage names these routinely — they describe the PATIENT POPULATION, not bench science.
    # The bench sense is already carried by xenograft / in mice / cell line above.
    r"microbiota", r"microbiome", r"osteocyte", r"m5c", r"m6a", r"non-coding rna",
    r"long non-coding", r"enterocolitis",
]), re.I)

# --- OUT-OF-SCOPE: regulator index / listing pseudo-articles ------------------
_BOILERPLATE = re.compile("|".join([
    r"accelerated approvals", r"drug submissions", r"medicinal products under additional",
    r"authorised route", r"previous month", r"^pdf$", r"untitled letters", r"prac meeting",
    r"^list of ", r"under review$", r"submissions completed",
]), re.I)

# --- OUT-OF-SCOPE: cross-tagged OTHER cancers (only when title is not breast) --
_BREAST = re.compile(r"breast|mammary|ductal carcinoma|lobular carcinoma", re.I)
_OTHER_CANCER = re.compile("|".join([
    r"cholangiocarcinoma", r"desmoid", r"gastrointestinal cancer", r"head and neck",
    r"\blung cancer\b", r"non-small cell", r"small cell lung", r"\bnsclc\b", r"\bsclc\b",
    r"melanoma", r"prostate", r"\bcrpc\b", r"\bmcrpc\b", r"ovarian", r"pancreatic",
    r"myeloma", r"leukemia", r"leukaemia", r"lymphoma", r"glioma", r"glioblastoma",
    r"colorectal", r"\bcrc\b", r"bladder cancer", r"urothelial", r"gastric", r"\bhcc\b",
    r"hepatocellular", r"renal cell", r"\brcc\b", r"esophageal", r"oesophageal",
    r"cervical", r"endometrial", r"sarcoma", r"nrg1", r"\baml\b", r"\bcll\b", r"\bmds\b",
    r"neuroblastoma", r"mesothelioma", r"thyroid cancer", r"merkel cell", r"skin cancer",
    r"neuroendocrine tum", r"neuroendocrine carcinoma", r"neuroendocrine cancer",
    r"carcinoid tumo", r"carcinoid syndrome", r"gep-net",
]), re.I)


def _is_franchise_news(title: str, hay: str) -> bool:
    """True for a material regulatory / corporate EVENT about a TRACKED asset.

    Used to exempt franchise news from the POPULATION filters (HER2+ / wrong subtype)
    so an approval or deal for an asset we track is never lost to the population it
    happened in. Deliberately narrow: the event word must be in the TITLE, and the
    item must name a tracked ASSET or focus MECHANISM.

    The asset test must NOT be `_IN_SCOPE`. That pattern also carries receptor status and (since
    2026-08-13) histology, so a bare `HR+` inside `HR+/HER2+` satisfied it and **any** approval
    headline in HER2-positive disease was rescued, whether or not it involved an asset we track —
    which is the "Exclude HER2+" clause being defeated by a competitor's news. This is the same
    defect the module header records as workbook defect #7, reappearing on a different path:
    a receptor token is not an asset. `_FRANCHISE_ASSET` is the drug/class subset only."""
    return bool(
        _FRANCHISE_EVENT.search(title)
        and (_FRANCHISE_ASSET.search(hay) or _FRANCHISE_ASSET_WB.search(hay)
             or _MOA_IN_SCOPE.search(hay))
    )


def bc_hrp_scope_verdict(
    title: str | None, products=None, molecules=None, body: str | None = None
) -> tuple[bool, str]:
    """(is_out_of_scope, reason) for the HR+/HER2- Breast-Cancer feed.

    ``title`` is the trustworthy signal (trial / PubMed titles are comprehensive);
    LLM-extracted ``products`` / ``molecules`` add an IN-SCOPE drug signal even when
    the title omits the receptor status. ``body`` (the CLEAN LLM summary / key-facts,
    NOT raw scraped text — which carries nav boilerplate) is scanned only for the
    UNAMBIGUOUS wrong-subtype signal (a bench paper that names its subtype in the
    abstract, not the title). An explicit in-scope signal (HR+/HER2- receptor status
    or a tracked HR+/HER2- asset) always wins — so the gate only ever drops items
    with a clear off-scope signal and NO in-scope signal."""
    t = title or ""
    prod = " ".join(products or []) if not isinstance(products, str) else products
    mol = " ".join(molecules or []) if not isinstance(molecules, str) else molecules
    bod = body or ""
    hay = f"{t} {prod} {mol}"
    # The IN-SCOPE rescue also honours the body (summary / abstract): a tracked
    # HR+/HER2- asset or receptor status named in the text — not just the title —
    # keeps the item. This is the SAFE direction (keep-when-in-scope), and it lets
    # the bulk callers (content_indications / tag_indications) that lack the
    # LLM products/molecules fields still rescue on a body drug/receptor mention.
    in_hay = f"{hay} {bod}"

    # HARD OUT (checked BEFORE the in-scope drug signal): the TITLE is explicitly
    # about ANOTHER cancer and never mentions breast. A tracked HR+/HER2- asset
    # (e.g. capivasertib) is also studied in prostate / endometrial / lung disease
    # — a Google-Alert on the drug then cross-tags that other-cancer item onto BC.
    # The title's own cancer type wins over the drug name here.
    if not _BREAST.search(t):
        m = _OTHER_CANCER.search(t)
        if m:
            return True, f"other-cancer:{m.group(0)}"

    # HARD OUT (before EVERY rescue): HER2-POSITIVE disease. "Exclude HER2+" is
    # unconditional — HR+/HER2+ is HER2-positive disease, so the HR+/ER+ half must not
    # re-admit it. ONLY a genuine HER2-negative / HER2-low signal rescues, which keeps
    # an article spanning both populations ("HER2-Positive and HER2-Low", where HER2-low
    # IS HER2-negative disease) while dropping "HR+/HER2+".
    if _HER2_POSITIVE.search(t) or _HER2_POSITIVE_WB.search(t):
        if not (
            _HER2_NEGATIVE.search(t) or _HER2_NEG_SIGN.search(t)
            or _is_franchise_news(t, hay)     # tracked-asset approval / deal survives
        ):
            return True, "her2-positive"

    # HARD OUT (before the drug in-scope rescue): the TITLE explicitly names a WRONG
    # subtype (HER2-positive / TNBC) and carries NO HR+/HER2- receptor qualifier. A
    # tracked cross-subtype ADC in the drug fields (T-DXd, Dato-DXd) must not rescue a
    # purely HER2+/TNBC-headlined item — but a receptor qualifier in the title
    # ("HER2-Positive AND HER2-Low", "HR+/HER2+") keeps it, and general drug news with
    # no subtype in the title is unaffected (still rescued by the in-scope test below).
    title_subtype = _SUBTYPE_OUT.search(t) or _SUBTYPE_OUT_WB.search(t)
    if title_subtype and not (
        _RECEPTOR_IN_SCOPE.search(t) or _PAREN_RECEPTOR.search(t)
        or _is_franchise_news(t, hay)     # same carve-out: a tracked asset's approval
                                          # / deal is franchise news in ANY population
    ):
        return True, f"subtype-title:{title_subtype.group(0)}"

    # HARD OUT (before the in-scope rescue): a regulator INDEX / listing pseudo-article
    # (a PRAC agenda, "Cancer Accelerated Approvals") is never a real story — and its
    # body lists many drugs, so an in-scope drug mention must NOT rescue it. Title-only.
    m = _BOILERPLATE.search(t)
    if m:
        return True, f"boilerplate:{m.group(0)}"

    # IN-SCOPE keeps (HR+/HER2- receptor status, a tracked HR+/HER2- asset, or one of
    # the mechanism classes the feed is specifically focused on — KAT6 / CDK4/6 / SERD /
    # PROTAC / CDK7 / PI3K / PAM). The MoA signal is what stops a KAT6 or CDK7 story
    # that names no legacy partner drug from being dropped by a bench/modality term.
    if (_IN_SCOPE.search(in_hay) or _IN_SCOPE_WB.search(in_hay)
            or _MOA_IN_SCOPE.search(in_hay) or _PAREN_RECEPTOR.search(in_hay)):
        return False, "in-scope"
    # Wrong subtype in the title/drug fields OR named in the clean abstract summary.
    # ``_SUBTYPE_OUT_SOFT`` (HER2-directed) only reaches here — a tracked-asset item
    # was already rescued by the in-scope test above, so this drops only the no-signal
    # HER2-directed items (e.g. an early HER2-directed antibody in solid tumors).
    m = (_SUBTYPE_OUT.search(hay) or _SUBTYPE_OUT_WB.search(hay)
         or _SUBTYPE_OUT_SOFT.search(hay))
    if m:
        return True, f"subtype:{m.group(0)}"
    m = _SUBTYPE_OUT.search(bod) or _SUBTYPE_OUT_WB.search(bod)
    if m:
        return True, f"subtype-body:{m.group(0)}"
    m = _MODALITY_OUT.search(hay) or _MODALITY_OUT_WB.search(hay)
    if m:
        return True, f"modality:{m.group(0)}"
    # Pre-clinical / bench-science literature (title or clean abstract summary).
    m = _BENCH_OUT.search(f"{t} {bod}")
    if m:
        return True, f"bench:{m.group(0)}"
    # Cross-tagged other-cancer item whose TITLE is not about breast — scan the body
    # too: a regulator/FDA notice often titles only the drug ("FDA approves
    # pembrolizumab … berahyaluronidase alfa") with the cancer type ("muscle invasive
    # bladder cancer") only in the abstract. The in-scope test above already ran on the
    # body, so an item naming a breast drug/receptor was kept first; only a purely
    # other-cancer item reaches here.
    if not _BREAST.search(t):
        m = _OTHER_CANCER.search(f"{hay} {bod}")
        if m:
            return True, f"other-cancer:{m.group(0)}"
    return False, "in-breast-scope"


# feed_key -> scope predicate returning (is_out_of_scope, reason)
_SCOPE_GATES = {
    "BC_HRP": bc_hrp_scope_verdict,
}


def apply_scope_gates(indications, title, products=None, molecules=None,
                      body: str | None = None, dropped: dict | None = None) -> list[str]:
    """Drop any feed key from ``indications`` whose scope gate says the article is
    out of that feed's scope. Feeds with no gate pass through unchanged.

    ``body`` should be the CLEAN LLM summary/key-facts (not raw scraped text).
    Returns the filtered list (order preserved). Pure/deterministic — no DB, no
    network — so it is safe to call inside the enrichment transaction.

    ``dropped`` is an optional dict the caller may pass in to RECEIVE ``{key: reason}``
    for every key this call rejected. The gates have always computed a precise reason
    ("her2-positive", "subtype-title:TNBC", "modality:mammograph", "bench:xenograft",
    "other-cancer:melanoma", "boilerplate:PRAC meeting") and this function threw every one
    of them away — so "why is this article not in my feed?" had no answer anywhere in the
    system, and the only way to find out was to re-run the gate by hand.

    Nothing is written to the database here. Because the gates are pure, a read-only
    diagnostic can recompute every historical verdict exactly (see
    ``scripts/measure_lane_distribution.py``), which is a strictly better audit trail than
    stored rows that could drift from the code that produced them.
    """
    out = []
    for key in indications or []:
        gate = _SCOPE_GATES.get(key)
        if gate is None:
            out.append(key)
            continue
        is_out, reason = gate(title, products, molecules, body)
        if not is_out:
            out.append(key)
        elif dropped is not None:
            dropped[key] = reason
    return out
