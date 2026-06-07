"""Grounded prediction engine (P2) — the foresight core.

For a chosen subject (an asset / molecule / company / trial) it answers
"what happens next, how likely, and why" by fusing three grounded inputs:

1. **Reference class** (P1, ``app.forecast.priors``) — the historical base rate
   for the subject's phase × therapy area × mechanism. This is the probability
   *anchor*.
2. **Knowledge-graph neighborhood** (P0, ``app.graph``) — competitors in the same
   mechanism, the subject's trials, and upcoming catalysts (structural context).
3. **Corpus evidence** (reuses ``app.rag`` numbered-source context) — recent
   coverage, so every claim can cite [n].

A calibrated LLM then reasons to a final probability + drivers (each cited) +
"what would change my mind" + leading indicators + so-what for MY ASSETS. The
LLM's raw probability is **regularised toward the base rate** (LLMs are
miscalibrated/overconfident; the reference class is the prior) and clamped.

GROUNDED OR SILENT (Plan §V3.0.C): if we can resolve neither a reference class nor
any corpus evidence for the subject, we return ``insufficient_signal`` and never
invent a number. The system prompt also forbids attributing one company's asset to
another (the same rule the battlecard/synthesis regressions enforce).
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.forecast.priors import reference_class
from app.graph.store import get_store
from app.llm import PROFILE_ALERT, classify_json
from app.models.article import Article, ArticleEntity, EntityType
from app.models.enrichment import ArticleAIAnalysis
from app.models.intelligence import Catalyst, LandscapeTrial
from app.rag import HIDDEN_STATUSES, PRIORITY_WEIGHT, build_numbered_context

logger = logging.getLogger(__name__)

_RETRIEVE_K = 50
_CONTEXT_K = 12
_RECENCY_DAYS = 120.0
# How much of the LLM's deviation from the base rate to keep (shrink the rest back
# toward the reference class). 1.0 = trust the LLM fully; 0.0 = ignore it.
_CALIBRATION_KEEP = 0.7

_PHASE_LABEL = {1: "Phase 1", 2: "Phase 2", 3: "Phase 3", 4: "Phase 4"}

_FORECAST_SYSTEM = """\
You are a senior pharmaceutical competitive-intelligence forecaster. You produce
calibrated, grounded probability forecasts for drug-development outcomes.

You are given: the SUBJECT, a BASE RATE (the historical reference class — your
anchor), GRAPH CONTEXT (competitors, trials, catalysts), numbered SOURCES (recent
coverage), and MY ASSETS (the reader's programs).

Rules — GROUNDED OR SILENT:
- Anchor your probability on the BASE RATE. Move away from it only for reasons you
  can cite to a numbered source [n] or the graph/base-rate context. Do not invent
  facts or numbers.
- Attribute every asset/trial to the CORRECT company. Never assign one company's
  asset to another. If a rival appears only in passing, do not treat it as the
  subject's pipeline.
- Every driver must reference its evidence: source numbers in "evidence" (e.g.
  [2]), or "base_rate"/"graph" when it rests on those.
- If the sources and base rate contain nothing decision-relevant for this subject,
  set "insufficient_signal": true and leave probability null.

Return ONE JSON object, no prose, with EXACTLY these keys:
  "probability": number 0..1 — your calibrated likelihood of the stated outcome (or null)
  "confidence": "low" | "medium" | "high"
  "horizon": short phrase for what is being predicted (e.g. "approval from Phase 3")
  "drivers": array of {"factor": str, "direction": "+"|"-", "evidence": [int],
       "note": str} — the forces pushing the probability up/down
  "analogs": array of short strings — comparable assets/precedents that inform this
  "leading_indicators": array of short strings — what to watch that would update the call
  "what_would_change_my_mind": short string
  "so_what": one sentence on the implication for MY ASSETS
  "rationale": 2-4 sentence grounded explanation, citing [n]
  "insufficient_signal": true|false
"""


def _resolve_subject(db: Session, subject_type: str, subject_value: str) -> dict:
    """Resolve a subject to its development context from landscape_trials."""
    st = (subject_type or "").strip().lower()
    sv = (subject_value or "").strip()
    out: dict = {
        "found": False, "type": st, "value": sv, "asset": sv, "indication": None,
        "phase_rank": None, "phase_label": None, "moa_class": None, "sponsor": None,
        "nct_id": None, "status": None, "primary_completion_date": None,
        "trial_count": 0, "nct_ids": [], "enrollment": None, "is_recruiting": False,
    }
    # product/molecule → asset
    if st in ("product", "molecule", "asset"):
        svl = sv.lower()
        trials = db.execute(
            select(LandscapeTrial).where(LandscapeTrial.asset_norm.isnot(None))
        ).scalars().all()
        match = [t for t in trials if t.asset_norm and (svl in t.asset_norm.lower() or t.asset_norm.lower() in svl)]
        if match:
            out["found"] = True
            out["asset"] = max((t.asset for t in match if t.asset), key=lambda a: len(a or ""), default=sv)
            out["phase_rank"] = max((t.phase_rank or 0) for t in match) or None
            out["moa_class"] = next((t.moa_class for t in match if t.moa_class), None)
            out["indication"] = next((t.indication for t in match if t.indication), None)
            out["sponsor"] = next((t.sponsor_raw for t in match if t.sponsor_raw), None)
            out["trial_count"] = len(match)
            out["nct_ids"] = [t.nct_id for t in match][:8]
            out["enrollment"] = max((t.enrollment or 0) for t in match) or None
            out["is_recruiting"] = any((t.status or "").upper() == "RECRUITING" for t in match)
    elif st == "trial":
        t = db.execute(select(LandscapeTrial).where(LandscapeTrial.nct_id == sv)).scalars().first()
        if t:
            out.update(found=True, asset=t.asset or sv, phase_rank=t.phase_rank,
                       moa_class=t.moa_class, indication=t.indication, sponsor=t.sponsor_raw,
                       nct_id=t.nct_id, status=t.status, trial_count=1, nct_ids=[t.nct_id],
                       enrollment=t.enrollment,
                       is_recruiting=(t.status or "").upper() == "RECRUITING",
                       primary_completion_date=t.primary_completion_date.isoformat()
                       if t.primary_completion_date else None)
    elif st == "company":
        svl = sv.lower()
        trials = db.execute(select(LandscapeTrial)).scalars().all()
        match = [t for t in trials if (t.sponsor_norm or t.sponsor_raw or "").lower().find(svl) >= 0]
        if match:
            lead = max(match, key=lambda t: t.phase_rank or 0)
            out.update(found=True, asset=lead.asset or sv, phase_rank=lead.phase_rank,
                       moa_class=lead.moa_class, indication=lead.indication,
                       sponsor=lead.sponsor_raw, trial_count=len(match),
                       nct_ids=[t.nct_id for t in match][:8], enrollment=lead.enrollment,
                       is_recruiting=any((t.status or "").upper() == "RECRUITING" for t in match))
    if out["phase_rank"]:
        out["phase_label"] = _PHASE_LABEL.get(out["phase_rank"])
    return out


def _graph_context(db: Session, subject: dict) -> str:
    """Competitors (same MoA), trials and upcoming catalysts — from the KG spine."""
    bits: list[str] = []
    store = get_store()
    if subject.get("asset"):
        hood = store.neighborhood(db, node_type="asset", key=subject["asset"].lower(),
                                  label=subject["asset"], hops=1)
        if hood.get("center"):
            comp = [n["label"] for n in hood["nodes"]
                    if n["node_type"] == "asset" and n["id"] != hood["center"]["id"]][:8]
            cats = [n["label"] for n in hood["nodes"] if n["node_type"] == "catalyst"][:5]
            if comp:
                bits.append(f"Same-mechanism competitors: {', '.join(comp)}.")
            if cats:
                bits.append(f"Linked catalysts: {'; '.join(cats)}.")
    # upcoming catalysts for the asset, straight from the calendar
    if subject.get("asset"):
        today = datetime.now(timezone.utc).date()
        cats = db.execute(
            select(Catalyst).where(Catalyst.asset.isnot(None))
        ).scalars().all()
        al = subject["asset"].lower()
        up = sorted(
            [c for c in cats if c.asset and al in c.asset.lower() and c.event_date and c.event_date >= today],
            key=lambda c: c.event_date,
        )[:4]
        if up:
            bits.append("Upcoming catalysts: " + "; ".join(
                f"{c.title} ({c.event_date.isoformat()})" for c in up))
    return " ".join(bits)


def _retrieve_evidence(db: Session, subject: dict, days: int) -> list[tuple]:
    """Recent corpus coverage about the subject, scored for citing."""
    cutoff = datetime.now(timezone.utc).timestamp() - days * 86400
    asset = subject.get("asset") or subject.get("value") or ""
    filters = [Article.status.notin_(HIDDEN_STATUSES)]

    # match the asset/company by normalized entity value (substring-tolerant)
    et = EntityType.company if subject.get("type") == "company" else EntityType.product
    like = f"%{asset.lower()}%"
    art_ids = (
        select(ArticleEntity.article_id)
        .where(ArticleEntity.normalized_value.isnot(None))
        .where(ArticleEntity.normalized_value.ilike(like))
        .distinct()
        .subquery()
    )
    filters.append(Article.id.in_(select(art_ids.c.article_id)))

    rows = db.execute(
        select(Article, ArticleAIAnalysis)
        .outerjoin(ArticleAIAnalysis, ArticleAIAnalysis.article_id == Article.id)
        .where(*filters)
        .order_by(Article.scraped_at.desc())
        .limit(_RETRIEVE_K)
    ).all()

    now_ts = datetime.now(timezone.utc).timestamp()
    scored: list[tuple] = []
    for article, analysis in rows:
        when = article.published_at or article.scraped_at
        when_ts = when.timestamp() if when else 0.0
        if when_ts and when_ts < cutoff:
            continue
        age = max(0.0, (now_ts - when_ts) / 86400) if when_ts else _RECENCY_DAYS
        recency = max(0.0, 1.0 - age / _RECENCY_DAYS)
        pri = PRIORITY_WEIGHT.get(analysis.priority, 0.5) if analysis else 0.5
        score = pri * 0.7 + recency * 0.3
        scored.append((score, article, analysis, round(score, 4)))
    scored.sort(key=lambda x: x[0], reverse=True)
    return scored[:_CONTEXT_K]


def _calibrate(llm_p: float | None, base_p: float | None) -> float | None:
    """Regularise the LLM probability toward the base rate, then clamp."""
    if llm_p is None:
        return None
    if base_p is None:
        return max(0.01, min(0.99, llm_p))
    blended = base_p + _CALIBRATION_KEEP * (llm_p - base_p)
    return max(0.01, min(0.99, blended))


def _drivers_with_readthrough(drivers: list[dict], readthrough: dict | None) -> list[dict]:
    """Append a class read-through driver when the class signal is directional."""
    if readthrough and readthrough.get("class_success_rate") is not None \
            and readthrough.get("direction") in ("+", "-"):
        drivers = drivers + [{
            "factor": f"Class read-through ({readthrough['moa_class']})",
            "direction": readthrough["direction"],
            "evidence": [],
            "note": readthrough["note"],
        }]
    return drivers


def predict(
    db: Session,
    *,
    subject_type: str,
    subject_value: str,
    question: str | None = None,
    my_assets: list[str] | None = None,
    days: int = 120,
    biomarker: bool = False,
) -> dict:
    """Produce a grounded, calibrated forecast for a subject."""
    days = max(7, min(int(days or 120), 365))
    assets = [a.strip() for a in (my_assets or []) if a and a.strip()]
    subject = _resolve_subject(db, subject_type, subject_value)

    base = {
        "subject": subject,
        "question": (question or "").strip() or f"Likelihood of approval for {subject.get('asset') or subject_value}",
        "my_assets": assets,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }

    # reference class (only when we know a phase)
    ref = None
    if subject.get("phase_rank"):
        ref = reference_class(
            db, phase_rank=subject["phase_rank"], indication=subject.get("indication"),
            moa=subject.get("moa_class"), biomarker=biomarker,
        )
    base_p = ref["adjusted_estimate"]["p"] if ref else None

    # trained outcome model (P3) — an ensemble member alongside the base rate
    model_p = None
    try:
        from app.forecast.model import get_outcome_model

        model_p = get_outcome_model(db).predict_proba(subject)
    except Exception:  # noqa: BLE001 — a missing/untrained model just drops out of the ensemble
        model_p = None
    # the anchor the LLM is regularised toward = mean of available quant signals
    anchor_parts = [p for p in (base_p, model_p) if p is not None]
    anchor_p = sum(anchor_parts) / len(anchor_parts) if anchor_parts else None

    reranked = _retrieve_evidence(db, subject, days)
    context, sources = build_numbered_context(reranked) if reranked else ("", [])
    graph_ctx = _graph_context(db, subject)

    # biology backdrop (P5, best-effort) — genetic-evidence targets for the indication
    biology = None
    try:
        from app.forecast.biology import disease_biology

        biology = disease_biology(subject.get("indication")) if subject.get("indication") else None
    except Exception:  # noqa: BLE001
        biology = None
    bio_ctx = ""
    if biology and biology.get("top_targets"):
        bio_ctx = (f"BIOLOGY ({biology['source']}, {biology['disease']}): top genetically-"
                   f"associated targets — " + ", ".join(
                       f"{t['symbol']} ({t['score']})" for t in biology["top_targets"][:6]) + ".")

    # class read-through (T1) — condition on the MoA class's realized outcomes
    readthrough = None
    try:
        from app.forecast.readthrough import class_readthrough

        readthrough = class_readthrough(db, subject)
    except Exception:  # noqa: BLE001
        readthrough = None
    rt_ctx = f"CLASS READ-THROUGH: {readthrough['note']}" if (readthrough and readthrough.get("note")) else ""

    # GROUNDED OR SILENT: nothing to stand on.
    if ref is None and not sources:
        return {
            **base, "insufficient_signal": True, "grounded": False,
            "probability": None, "base_rate": None, "drivers": [], "analogs": [],
            "leading_indicators": [], "so_what": None, "rationale": None,
            "sources": [], "model": None, "graph_context": graph_ctx or None,
            "note": "No reference class and no corpus evidence for this subject.",
        }

    base_rate_block = (
        f"BASE RATE (anchor): {base_p:.1%} — {ref['adjusted_estimate']['basis']} "
        f"[{subject.get('phase_label')}, {ref['reference_class']['ta_area']}]. "
        f"Cited source: {ref['loa_from_phase']['citation']}"
        if ref else "BASE RATE: none available (no development-stage match)."
    )
    if model_p is not None:
        base_rate_block += (
            f"\nTRAINED MODEL: {model_p:.1%} — an in-house logistic model on tracked-trial "
            f"advancement (phase, therapy area, sponsor, enrollment). Blended anchor = {anchor_p:.1%}."
        )
    assets_line = ", ".join(assets) if assets else "none specified"
    user = (
        f"SUBJECT: {subject.get('asset') or subject_value} "
        f"({subject.get('phase_label') or 'stage unknown'}, "
        f"indication {subject.get('indication') or 'n/a'}, mechanism {subject.get('moa_class') or 'n/a'}, "
        f"developer {subject.get('sponsor') or 'n/a'}).\n\n"
        f"QUESTION: {base['question']}\n\n"
        f"{base_rate_block}\n\n"
        f"GRAPH CONTEXT: {graph_ctx or 'none'}\n\n"
        + (f"{bio_ctx}\n\n" if bio_ctx else "")
        + (f"{rt_ctx}\n\n" if rt_ctx else "")
        + f"MY ASSETS: {assets_line}\n\n"
        f"SOURCES:\n{context or '(no recent coverage retrieved)'}\n\n"
        "Produce the calibrated forecast JSON. Anchor on the base rate; cite every driver."
    )

    data = classify_json(_FORECAST_SYSTEM, user, profile=PROFILE_ALERT, max_tokens=1600)

    if not data or data.get("insufficient_signal"):
        return {
            **base, "insufficient_signal": True,
            "grounded": bool(sources or ref),
            "probability": None,
            "base_rate": ({"p": base_p, "basis": ref["adjusted_estimate"]["basis"],
                           "citation": ref["loa_from_phase"]["citation"]} if ref else None),
            "drivers": [], "analogs": [], "leading_indicators": [], "so_what": None,
            "rationale": (data.get("rationale") if data else None),
            "sources": sources, "model": f"{PROFILE_ALERT}", "graph_context": graph_ctx or None,
        }

    # normalise + calibrate
    try:
        llm_p = float(data.get("probability")) if data.get("probability") is not None else None
    except (TypeError, ValueError):
        llm_p = None
    calibrated = _calibrate(llm_p, anchor_p)

    # honest confidence band (T1)
    band = None
    if calibrated is not None:
        n_eff = (ref.get("observed_in_coverage", {}).get("n_trials") if ref else 0) or 0
        calib_gap = None
        try:
            from app.forecast.track_record import scorecard

            calib_gap = scorecard(db).get("calibration_gap")
        except Exception:  # noqa: BLE001
            calib_gap = None
        from app.forecast.bands import confidence_band

        band = confidence_band(calibrated, base_p=base_p, model_p=model_p, llm_p=llm_p,
                               n_eff=n_eff, calib_gap=calib_gap)

    def _clean_drivers(items) -> list[dict]:
        out = []
        for d in (items or [])[:8]:
            if not isinstance(d, dict):
                continue
            ev = d.get("evidence")
            ev = [int(x) for x in ev if str(x).strip().lstrip("-").isdigit()] if isinstance(ev, list) else []
            out.append({
                "factor": str(d.get("factor") or "")[:200],
                "direction": "+" if str(d.get("direction") or "+").strip().startswith("+") else "-",
                "evidence": ev,
                "note": str(d.get("note") or "")[:300],
            })
        return out

    return {
        **base,
        "insufficient_signal": False,
        "grounded": True,
        "probability": round(calibrated, 4) if calibrated is not None else None,
        "llm_probability": round(llm_p, 4) if llm_p is not None else None,
        "model_probability": round(model_p, 4) if model_p is not None else None,
        "calibration": {
            "method": "regularised toward an ensemble anchor (base rate + trained model)",
            "keep": _CALIBRATION_KEEP,
            "base_rate": base_p,
            "model": model_p,
            "anchor": round(anchor_p, 4) if anchor_p is not None else None,
        },
        "base_rate": ({"p": base_p, "basis": ref["adjusted_estimate"]["basis"],
                       "citation": ref["loa_from_phase"]["citation"],
                       "reference_class": ref["reference_class"]} if ref else None),
        "confidence": str(data.get("confidence") or "medium").lower(),
        "confidence_interval": band,
        "class_readthrough": readthrough,
        "horizon": str(data.get("horizon") or base["question"])[:160],
        "drivers": _drivers_with_readthrough(_clean_drivers(data.get("drivers")), readthrough),
        "analogs": [str(a)[:160] for a in (data.get("analogs") or [])[:8]],
        "leading_indicators": [str(s)[:200] for s in (data.get("leading_indicators") or [])[:8]],
        "what_would_change_my_mind": str(data.get("what_would_change_my_mind") or "")[:400] or None,
        "so_what": str(data.get("so_what") or "")[:400] or None,
        "rationale": str(data.get("rationale") or "")[:1200] or None,
        "graph_context": graph_ctx or None,
        "biology": biology,
        "sources": sources,
        "model": PROFILE_ALERT,
    }
