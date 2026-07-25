"""Curated auto-routing table — which skill owns which CI category.

With several MASH skills loaded, mining trigger words from each SKILL.md
``description`` is too fuzzy: the token sets overlap and an article body drags
in cross-category words, so an earnings release routes to "pipeline" and a deal
to "guidelines". Routing precision matters because the auto-alert path fires a
skill on its own (the manual dropdown is the override).

So each skill declares, here, the signals that actually mean "this is my
category": the enrichment ``event_type`` values it owns (a strong, already-
classified prior) and a set of *distinctive* keyword phrases. ``route_skill``
scores a skill as ``3 (event_type owned) + 1 per keyword hit`` against the
article's headline + summary (+ a little body), and picks the clear winner.

Keep phrases lowercase and distinctive — a phrase that shows up across
categories (bare "guidance", "data", "results") belongs to no one. When the
user adds a new skill, add its entry here; a skill with no entry falls back to
the fuzzier description-mined triggers in ``skills_runtime``.
"""
from __future__ import annotations

# skill_id -> {"event_types": set[str], "keywords": list[str]}
ROUTING: dict[str, dict] = {
    "mash-regulatory-alert": {
        "event_types": {"regulatory_approval", "regulatory_action", "safety_signal"},
        "keywords": [
            "approval", "approved", "approves", "fda", " ema", "chmp",
            "european commission", "marketing authori", "complete response letter",
            " crl", "breakthrough therapy", "fast track", "fast-track",
            "orphan drug", "priority review", "accelerated approval", "pdufa",
            "label update", "label expansion", "smpc", "designation",
            "authorised", "authorized", "refuse to", "rejection",
            "biologics license", "supplemental nda", "accelerated assessment",
        ],
    },
    "mash-partnerships-alert": {
        "event_types": {"ma_licensing"},
        "keywords": [
            "acquire", "acquisition", "acquires", "merger", "to acquire",
            "licensing", "license agreement", "out-licens", "in-licens",
            "collaboration", "partnership", "co-develop", "co-promot",
            "distribution agreement", "asset purchase", "upfront payment",
            "milestone payment", "definitive agreement", "strategic alliance",
            "joint venture", "option to", "royalty",
        ],
    },
    "mash-pipeline-alert": {
        "event_types": {"clinical_readout", "trial_update", "pipeline_update"},
        "keywords": [
            "phase 1", "phase 2", "phase 3", "phase i", "phase ii", "phase iii",
            "topline", "top-line", "primary endpoint", "met the primary",
            "met its primary", "enrollment", "enrolled", "initiates",
            "initiation", "first patient", "dosed", "dosing", "interim",
            "readout", "clinicaltrials.gov", "protocol", "cohort",
            "study design", "statistical significance", "new trial",
        ],
    },
    "mash-earnings-alert": {
        "event_types": set(),  # no dedicated event_type — keyword-driven
        "keywords": [
            "earnings", "financial results", "net sales", "net revenue",
            "total revenue", "product revenue", "quarterly results",
            "full-year results", "full year results", "fourth quarter",
            "third quarter", "second quarter", "first quarter", "run-rate",
            "run rate", "earnings call", "investor call", "fiscal",
            " eps", "revenue guidance", "sales guidance", "financial highlights",
            "cash position", "operating results",
        ],
    },
    "mash-guidelines-alert": {
        "event_types": set(),
        "keywords": [
            "guideline", "guidelines", "practice guideline", "clinical practice",
            "aasld guidance", "aasld guideline", "easl guideline",
            "aga guideline", "nice guideline", "consensus statement",
            "standard of care", "care pathway", "treatment algorithm",
            "position paper", "reflection paper", "medical affairs",
            "clinical care pathway", "diagnostic pathway", "recommends that",
            "recommendation for",
        ],
    },
    "mash-market-access-alert": {
        "event_types": set(),
        "keywords": [
            "reimbursement", "health technology assessment", " hta ", "icer",
            "formulary", "coverage", "payer", "pricing", "co-pay", "copay",
            "g-ba", " pbs ", "nice recommend", "market access", "patient access",
            "value assessment", "cost-effectiveness", "list price",
            "subscription model", "access program", "qaly", "budget impact",
        ],
    },
    # ── Stemline (breast cancer) ──────────────────────────────────────────────
    # These own the BC_HRP lane outright: ``skills_runtime.skills_for`` gives an
    # indication with its own house alert family exclusive candidacy, so on a breast-
    # cancer article the six generic MASH skills above are not even scored. The
    # keywords below therefore only ever compete against each other.
    #
    # News Flash is the family's CATCH-ALL: its own SKILL.md defers to the category
    # siblings. Broad keywords would let it outscore them, so it stays MANUAL-ONLY —
    # an empty entry scores 0, which keeps it out of auto-routing while still
    # overriding the description-mined trigger fallback (its description names every
    # category, so mining it would hijack whatever it touched). It remains fully
    # available from the article's "Run CI Skill" dropdown.
    "stemline-news-flash": {
        "event_types": set(),
        "keywords": [],
    },
    "stemline-regulatory-approvals": {
        "event_types": {"regulatory_approval", "regulatory_action", "safety_signal"},
        "keywords": [
            "approval", "approved", "approves", "fda", " ema", "chmp", "mhra",
            "european commission", "marketing authori", "complete response letter",
            " crl", "breakthrough therapy", "fast track", "fast-track", "prime designation",
            "orphan drug", "priority review", "accelerated approval", "pdufa",
            "label update", "label expansion", "designation", "advisory committee",
            "odac", "authorised", "authorized", "companion diagnostic", " cdx",
            "biologics license", "supplemental nda", " nda", " bla", " maa",
            "filing acceptance", "positive opinion", "nmpa", "pmda",
        ],
    },
    "stemline-earnings-call-summary": {
        "event_types": set(),  # no dedicated event_type — keyword-driven
        "keywords": [
            "earnings", "financial results", "net sales", "net revenue",
            "total revenue", "product revenue", "quarterly results",
            "full-year results", "full year results", "fourth quarter",
            "third quarter", "second quarter", "first quarter",
            "earnings call", "investor call", "fiscal", " eps",
            "revenue guidance", "sales guidance", "financial highlights",
            "cash position", "operating results", "q1 ", "q2 ", "q3 ", "q4 ",
        ],
    },
    "stemline-clinical-data-readouts": {
        "event_types": {"clinical_readout", "trial_update", "pipeline_update"},
        "keywords": [
            "phase 1", "phase 2", "phase 3", "phase i", "phase ii", "phase iii",
            "topline", "top-line", "primary endpoint", "met the primary",
            "met its primary", "secondary endpoint", "interim analysis",
            "readout", "clinicaltrials.gov", "cohort", "enrollment", "enrolled",
            "first patient", "dosed", "dosing", "statistical significance",
            "progression-free survival", " pfs", " os ", " orr", "hazard ratio",
            "objective response", "median pfs", "data cut", "trial initiation",
            "asco", "esmo", "sabcs", "aacr", "discontinu",
        ],
    },
    # Conference & Congress owns the congress PROGRAM (what will be presented), not
    # the data itself. It deliberately does NOT claim the bare congress names —
    # "asco"/"esmo"/"sabcs"/"aacr" stay with Clinical Data above, so a readout that
    # merely happens to be presented AT a congress still routes to the readout skill
    # (which also carries a +3 event_type prior). What lands here is the program:
    # abstract titles, session schedules, "data to watch" previews.
    # There is no conference event_type in enrichment, so this one is keyword-only.
    "stemline-conference-congress": {
        "event_types": set(),
        "keywords": [
            "abstract title", "abstract titles", "abstract number", "poster session",
            "oral presentation", "late-breaking", "late breaking", "lba",
            "annual meeting", "congress", "presentations at", "will present",
            "to be presented", "data to watch", "abstracts to watch",
            "session schedule", "presentation schedule", "titles released",
            "encore presentation", "plenary",
        ],
    },
    "stemline-partnerships-deals": {
        "event_types": {"ma_licensing"},
        "keywords": [
            "acquire", "acquisition", "acquires", "merger", "to acquire",
            "licensing", "license agreement", "out-licens", "in-licens",
            "collaboration", "partnership", "co-develop", "co-promot",
            "distribution agreement", "commercialization agreement",
            "asset purchase", "upfront payment", "milestone payment",
            "definitive agreement", "strategic alliance", "joint venture",
            "option to", "royalty", "equity stake",
        ],
    },
    # Social Media is a CHANNEL, not a category: a KOL thread about a readout is still
    # a readout. Broad keywords ("kol", "linkedin", "video") would let it hijack whatever
    # it touched, so — like News Flash above — it stays MANUAL-ONLY (scores 0, never
    # auto-routes) while remaining fully available from the "Run CI Skill" dropdown.
    "stemline-social-media-alert": {
        "event_types": set(),
        "keywords": [],
    },
}
