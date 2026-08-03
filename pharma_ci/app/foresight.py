"""Foresight agent + scenario simulator (P5) — the H3 "ask anything" frontier.

* ``ask`` — a routing agent: classify the question's intent (forecast / scenario /
  narrative), extract the subject, and answer with the right grounded tool —
  ``app.prediction.predict`` for a forecast, ``scenario`` for a "what if", or
  ``app.rag.answer_question`` for an archive narrative. Returns a grounded answer
  plus the structured forecast/scenario when applicable.
* ``scenario`` — "if {event} happens to {asset}, what's the read-through to MY
  ASSETS and the competitive set?" Grounded on the knowledge-graph neighborhood +
  retrieved corpus evidence; every claim cited or "insufficient signal".

Both reuse the existing retrieval + LLM plumbing, so citations resolve identically
to the rest of the platform and grounding stays non-negotiable.
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.entitlements import ALL
from app.graph.store import get_store
from app.llm import PROFILE_ALERT, classify_json, run_template
from app.models.intelligence import Catalyst, LandscapeTrial, Signal
from app.prediction import _retrieve_evidence, _resolve_subject, predict
from app.rag import answer_question, build_numbered_context

logger = logging.getLogger(__name__)

_INSUFFICIENT = "**Insufficient signal** — not enough grounded evidence to answer this."

_ROUTER_SYSTEM = (
    "You route a pharma competitive-intelligence question to the right tool. "
    "Reply with one JSON object and nothing else."
)

_SCENARIO_SYSTEM = """\
You are a senior pharma competitive-intelligence analyst running a SCENARIO
analysis for leadership. You are given a hypothetical EVENT, the SUBJECT asset,
GRAPH CONTEXT (same-mechanism competitors), numbered SOURCES (recent coverage),
and MY ASSETS (the reader's programs).

Write scannable Markdown with EXACTLY these sections:
## If this happens
## Read-through to my assets
## Recommended actions

Rules:
- This is a HYPOTHETICAL — reason about consequences, but ground every factual
  claim about the current landscape in a numbered source [n] or the graph context.
- Reason relative to MY ASSETS. If none are given, frame for a pharmaceutical
  competitive-intelligence team.
- Attribute assets to the CORRECT company; never assign a rival's asset to another.
- Be specific: name competitors, mechanisms, trials, readouts.
- If there is no relevant grounded context at all, reply EXACTLY:
  **Insufficient signal** to ground this scenario.
- No preamble, no sign-off.
"""


def _route(question: str, known_assets: list[str]) -> dict:
    """Classify intent + extract the subject (LLM, with a heuristic fallback)."""
    hint = ", ".join(known_assets[:40])
    user = (
        f'Question: "{question}"\n\n'
        "Return JSON with keys:\n"
        '  "intent": "forecast" | "scenario" | "narrative"\n'
        '  "subject": the asset/company/drug the question is about, else ""\n'
        '  "subject_type": "asset" | "company" | "trial"\n'
        '  "event": for a scenario, the hypothetical event (e.g. "approved", '
        '"phase 3 fails"), else ""\n\n'
        f"Known tracked assets (prefer these for subject): {hint}"
    )
    data = classify_json(_ROUTER_SYSTEM, user, profile=PROFILE_ALERT, max_tokens=200) or {}
    intent = str(data.get("intent") or "").lower()
    if intent not in ("forecast", "scenario", "narrative"):
        ql = question.lower()
        intent = "scenario" if ("if " in ql or "what if" in ql) else (
            "forecast" if any(w in ql for w in ("probab", "likely", "odds", "will ", "chance")) else "narrative")
    return {
        "intent": intent,
        "subject": str(data.get("subject") or "").strip(),
        "subject_type": str(data.get("subject_type") or "asset").lower(),
        "event": str(data.get("event") or "").strip(),
    }


def _known_assets(db: Session, limit: int = 200) -> list[str]:
    rows = db.execute(
        select(LandscapeTrial.asset).where(LandscapeTrial.asset.isnot(None)).distinct().limit(limit)
    ).all()
    return [r[0] for r in rows if r[0]]


def scenario(db: Session, *, asset: str, event: str, my_assets: list[str] | None = None) -> dict:
    """Grounded 'what if' analysis for a hypothetical event on an asset."""
    assets = [a.strip() for a in (my_assets or []) if a and a.strip()]
    subject = _resolve_subject(db, "asset", asset)
    base = {
        "asset": subject.get("asset") or asset, "event": event, "my_assets": assets,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }
    # graph competitors
    store = get_store()
    comp: list[str] = []
    if subject.get("asset"):
        hood = store.neighborhood(db, node_type="asset", key=subject["asset"].lower(),
                                  label=subject["asset"], hops=1)
        if hood.get("center"):
            comp = [n["label"] for n in hood["nodes"]
                    if n["node_type"] == "asset" and n["id"] != hood["center"]["id"]][:10]
    reranked = _retrieve_evidence(db, subject, days=180)
    context, sources = build_numbered_context(reranked) if reranked else ("", [])
    if not context and not comp:
        return {**base, "markdown": _INSUFFICIENT, "sources": [], "model": None, "grounded": False}

    assets_line = ", ".join(assets) if assets else "none specified"
    user = (
        f"EVENT (hypothetical): {event or 'a major positive readout'} for "
        f"{subject.get('asset') or asset} "
        f"({subject.get('phase_label') or 'stage n/a'}, {subject.get('moa_class') or 'mechanism n/a'}, "
        f"indication {subject.get('indication') or 'n/a'}).\n\n"
        f"GRAPH CONTEXT — same-mechanism competitors: {', '.join(comp) or 'none identified'}.\n\n"
        f"MY ASSETS: {assets_line}\n\n"
        f"SOURCES:\n{context or '(no recent coverage retrieved)'}\n\n"
        "Write the scenario analysis."
    )
    result = run_template(_SCENARIO_SYSTEM, user)
    return {
        **base,
        "markdown": (result.get("content") or "").strip() or _INSUFFICIENT,
        "competitors": comp,
        "sources": sources,
        "model": result.get("model"),
        "grounded": True,
    }


# ── Position watch + ahead-of-time alerting (T3) ─────────────────────────────────
_CATALYST_WEIGHT = {
    "trial_readout": 1.0, "pdufa": 1.0, "data_presentation": 0.7,
    "conference": 0.5, "earnings": 0.3, "other": 0.4,
}


def _n(s: str | None) -> str:
    return (s or "").lower().strip()


def _rank_key(a: dict) -> float:
    """Competitive strength: late phase + news momentum."""
    return ((a.get("max_phase_rank") or 0) / 4.0) * 0.6 + min(a.get("corpus_mentions", 0), 20) / 20 * 0.4


def scan_threats(db: Session, my_assets: list[str], horizon_days: int = 180,
                 *, visible) -> dict[str, list[dict]]:
    """For each my-asset, upcoming competitor catalysts scored by impact-on-position."""
    from app.api.landscape import _build_assets  # local import avoids a cycle

    today = date.today()
    horizon = today + timedelta(days=horizon_days)
    out: dict[str, list[dict]] = {}
    for ma in my_assets:
        subj = _resolve_subject(db, "asset", ma)
        ind = subj.get("indication")
        mal = _n(ma)
        from app.scope_gateway import scope_query

        cat_stmt = select(Catalyst).where(Catalyst.indication == ind) if ind else select(Catalyst)
        cats = db.execute(scope_query(cat_stmt, "Catalyst", visible)).scalars().all()
        threats = []
        for c in cats:
            if not c.event_date or not (today <= c.event_date <= horizon):
                continue
            if c.asset and mal and mal in _n(c.asset):
                continue  # skip my own asset's catalysts
            days = (c.event_date - today).days
            prox = max(0.0, 1.0 - days / horizon_days)
            tw = _CATALYST_WEIGHT.get(c.catalyst_type, 0.4)
            impact = round(0.5 * tw + 0.3 * prox + 0.2, 2)
            threats.append({
                "competitor": c.company, "asset": c.asset, "catalyst": c.title,
                "type": c.catalyst_type, "event_date": c.event_date.isoformat(),
                "days_out": days, "impact": impact, "indication": ind,
                "nct_id": c.nct_id, "url": c.url,
            })
        threats.sort(key=lambda x: (x["impact"], -x["days_out"]), reverse=True)
        out[ma] = threats[:20]
    return out


def position(db: Session, my_asset: str, *, visible) -> dict:
    """My asset's standing vs its same-indication competitive set + nearest threats."""
    from app.api.landscape import _build_assets

    subj = _resolve_subject(db, "asset", my_asset)
    ind = subj.get("indication")
    ranked = sorted([a for a in _build_assets(db, ind, visible=visible) if a.get("competitive")],
                    key=_rank_key, reverse=True)
    mal = _n(my_asset)
    idx = next((i for i, a in enumerate(ranked)
                if mal and (mal in _n(a["asset"]) or _n(a["asset"]) in mal)), None)
    threats = scan_threats(db, [my_asset], horizon_days=180, visible=visible).get(my_asset, [])
    return {
        "asset": subj.get("asset") or my_asset, "indication": ind,
        "moa_class": subj.get("moa_class"), "found": subj["found"],
        "rank": (idx + 1) if idx is not None else None, "total": len(ranked),
        "ahead_of": [a["asset"] for a in ranked[:idx]][-4:] if idx else [],
        "behind": [a["asset"] for a in ranked[idx + 1:]][:4] if idx is not None else [],
        "threats": threats[:6],
    }


def emit_position_signals(db: Session, my_assets: list[str], *, min_impact: float = 0.7,
                          lead_days: int = 120, max_per_asset: int = 5) -> dict:
    """Write Signal rows for the top high-impact in-window threats — surfaces in the bell.

    Anti-spam: only the ``max_per_asset`` highest-impact, in-window threats per asset
    clear the bar, and a per-threat dedup_key prevents re-alerting the same catalyst.
    """
    emitted = 0
    for ma, threats in scan_threats(db, my_assets, horizon_days=lead_days,
                                visible=ALL).items():  # admin/worker: fleet-wide by design
        # threats are pre-sorted by impact desc; take the strongest few
        for th in threats[:max_per_asset]:
            if th["impact"] < min_impact:
                continue
            dedup = f"position:{_n(ma)}:{th.get('nct_id') or th['catalyst'][:40]}"
            if db.execute(select(Signal.id).where(Signal.dedup_key == dedup)).first():
                continue
            db.add(Signal(
                signal_type="high_impact_event",
                entity_value=th.get("competitor"), asset=ma, indication=th.get("indication"),
                score=round(th["impact"] * 10, 1),
                title=f"Threat to {ma}: {th.get('competitor') or 'a competitor'} — "
                      f"{th['catalyst'][:80]} (in {th['days_out']}d)",
                why=f"Upcoming {th['type'].replace('_', ' ')} could shift {ma}'s competitive position.",
                url=th.get("url"), window_days=lead_days,
                meta={"kind": "position_threat", "my_asset": ma, "days_out": th["days_out"],
                      "impact": th["impact"]},
                dedup_key=dedup,
            ))
            emitted += 1
    db.commit()
    return {"emitted": emitted, "assets": my_assets}


def ask(db: Session, *, question: str, my_assets: list[str] | None = None) -> dict:
    """Route an ask-anything question to forecast / scenario / narrative."""
    question = (question or "").strip()
    if not question:
        return {"intent": "narrative", "answer": _INSUFFICIENT, "sources": [], "model": None}
    route = _route(question, _known_assets(db))
    intent, subj, stype, event = route["intent"], route["subject"], route["subject_type"], route["event"]

    if intent == "forecast" and subj:
        fc = predict(db, subject_type=stype, subject_value=subj, question=question, my_assets=my_assets)
        if fc.get("insufficient_signal"):
            answer = _INSUFFICIENT
        else:
            p = fc.get("probability")
            answer = (f"**{fc['subject'].get('asset') or subj}** — {(p * 100):.0f}% "
                      f"({fc.get('horizon')}). {fc.get('rationale') or ''}")
        return {"intent": "forecast", "answer": answer, "forecast": fc,
                "sources": fc.get("sources", []), "model": fc.get("model"), "route": route}

    if intent == "scenario" and subj:
        sc = scenario(db, asset=subj, event=event, my_assets=my_assets)
        return {"intent": "scenario", "answer": sc["markdown"], "scenario": sc,
                "sources": sc.get("sources", []), "model": sc.get("model"), "route": route}

    # narrative — reuse the archive RAG agent
    res = answer_question(db, question)
    return {"intent": "narrative", "answer": res.get("answer") or _INSUFFICIENT,
            "sources": res.get("sources", []), "model": res.get("model"), "route": route}
