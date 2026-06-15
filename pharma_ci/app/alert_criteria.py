"""Alert-criteria matching — decides if an enriched article should auto-alert.

The Alert-criteria screen lets a user pick, per feed, which **Key Intelligence
Topics** (47, in 6 sections) are alert-worthy — a grid of topic × 4 Competition
Groups — plus an **Additional filters** set (company / asset / indication /
trial id / …). This module turns those selections into an auto-alert decision.

Decision (``should_auto_alert``):

* The additional filters always apply (empty list = "All", no restriction): the
  article's entities must intersect any non-empty filter field.
* If the feed has **topics checked**, criteria-mode is active: the article's
  event must map to one of the checked topics, and priority must be ≥ medium.
* If **no topics are checked**, fall back to the default gate (HIGH + an
  alert-worthy event type) so auto-alerts work out of the box.

NOTE on Competition Groups: there is no company→group mapping in the system, so
a topic is treated as "enabled" when **any** of its 4 group cells is checked.
"""
from __future__ import annotations

import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.enrichment import Priority
from app.models.feed_config import (
    AlertTopic,
    FeedAlertCriterion,
    FeedAlertFilter,
    FeedCompetitionGroup,
)

# Default gate (no topics configured): HIGH + one of these event types.
ALERT_WORTHY_EVENTS = {
    "regulatory_approval", "regulatory_action", "safety_signal",
    "clinical_readout", "ma_licensing", "commercial_launch",
}


def load_criteria(db: Session, feed_key: str | None) -> dict:
    """Return ``{cells: set[(topic_label, group_no)], filters: dict}`` for a feed.

    ``cells`` are the checked matrix cells as ``(topic label, group number)``.
    ``filters`` is the FeedAlertFilter dict (field -> list[str]; empty = "All").

    P3: when CONFIG_TEMPLATE_ENABLED and the feed has a class template, the checked cells and the
    additional-filters doc are read through config_resolver (alert_criteria stores cells by stable
    ``topic_slug`` → mapped back to the label; alert_filter is whole-doc) — byte-identical to the raw
    read (tests/test_alert_criteria_consumer.py). A feed with no class keeps the legacy raw-row path.
    """
    if not feed_key:
        return {"cells": set(), "filters": {}}

    from app.config import settings
    if settings.config_template_enabled:
        from app.config_resolver import resolve
        cells_doc = resolve(db, feed_key, "alert_criteria")
        if cells_doc is not None:
            slug_to_label = dict(db.execute(select(AlertTopic.slug, AlertTopic.label)).all())
            cells: set[tuple[str, int]] = set()
            for c in cells_doc:
                label = slug_to_label.get(c.get("topic_slug"))
                if label:
                    cells.add((label, c.get("group_no")))
            return {"cells": cells, "filters": resolve(db, feed_key, "alert_filter") or {}}

    rows = db.execute(
        select(FeedAlertCriterion.topic_id, FeedAlertCriterion.group_no).where(
            FeedAlertCriterion.feed_key == feed_key
        )
    ).all()
    cells: set[tuple[str, int]] = set()
    if rows:
        id_to_label = dict(db.execute(select(AlertTopic.id, AlertTopic.label)).all())
        for topic_id, group_no in rows:
            label = id_to_label.get(topic_id)
            if label:
                cells.add((label, group_no))

    frow = db.execute(
        select(FeedAlertFilter).where(FeedAlertFilter.feed_key == feed_key)
    ).scalar_one_or_none()
    filters = (frow.filters if frow else {}) or {}
    return {"cells": cells, "filters": filters}


def load_groups(db: Session, feed_key: str | None) -> dict[int, list[str]]:
    """Return ``{group_no: [lowercased company names]}`` for a feed.

    P3: when CONFIG_TEMPLATE_ENABLED and the feed has a class template, the groups are read through
    config_resolver (competition_groups is a {group_no: {name, members}} map) — byte-identical to the
    raw read. A feed with no class keeps the legacy raw-row path.
    """
    if not feed_key:
        return {}

    from app.config import settings
    if settings.config_template_enabled:
        from app.config_resolver import resolve
        cg = resolve(db, feed_key, "competition_groups")
        if cg is not None:
            return {
                int(g): [str(c).lower() for c in (v.get("members") or []) if str(c).strip()]
                for g, v in cg.items()
            }

    out: dict[int, list[str]] = {}
    for g in db.execute(
        select(FeedCompetitionGroup).where(FeedCompetitionGroup.feed_key == feed_key)
    ).scalars().all():
        out[g.group_no] = [str(c).lower() for c in (g.companies or []) if str(c).strip()]
    return out


def article_group_nos(analysis, groups: dict[int, list[str]]) -> set[int]:
    """Which Competition Groups the article belongs to (by company match)."""
    arts = [str(c).lower() for c in (analysis.companies or []) if str(c).strip()]
    matched: set[int] = set()
    for group_no, comps in groups.items():
        if any(c in a or a in c for c in comps for a in arts):
            matched.add(group_no)
    return matched


def map_event_to_topic(analysis) -> str | None:
    """Map an article's enrichment onto one Key-Intelligence-Topic label.

    The LLM ``event_type`` is the primary discriminator (so a clinical readout
    that merely mentions the FDA isn't mis-mapped to a regulatory topic); the
    regulatory branch is reached only for regulatory event types, or an
    unclassified event whose text clearly reads as a regulatory development.
    """
    event = (analysis.event_type or "").lower()
    phase = (analysis.trial_phase or "").lower()
    reg = (analysis.regulatory_body or "").lower()
    geo_list = [str(g).upper() for g in (analysis.geography or [])]
    facts = analysis.key_facts if isinstance(analysis.key_facts, list) else []
    text = " ".join(
        [str(analysis.headline or ""), str(analysis.summary or ""),
         str(analysis.competitive_implications or ""), " ".join(map(str, facts))]
    ).lower()
    eu = any(g in ("EU", "EUROPE", "EUROPEAN UNION", "EEA") for g in geo_list) or any(
        w in (text + reg) for w in ("europe", "european", "ema", "chmp")
    )

    # Clinical / trial / commercial — keyed off the event type first.
    if event == "clinical_readout":
        if "3" in phase:
            return "Phase 3 trial results"
        if "2" in phase:
            return "Phase 2 trial results"
        if "1" in phase:
            return "Phase 1 trial results"
        return "Trial results for high-priority trials"
    if event == "trial_update":
        if "3" in phase:
            return "Phase 3 trial major update"
        if "2" in phase:
            return "Phase 2 trial major update"
        if "1" in phase:
            return "Phase 1 trial major update"
        return "Trial update for high-priority trials"
    if event == "safety_signal":
        return "Safety and tolerability results"
    if event == "ma_licensing":
        return "Deals and collaborations"
    if event == "commercial_launch":
        return "Sales performance update"

    # Regulatory — only for regulatory event types, or an unclassified event
    # whose text clearly reads as a regulatory development.
    reg_kw = any(w in text for w in (
        "complete response letter", "designation", "breakthrough", "fast track",
        "fast-track", "orphan", "priority review", "advisory committee", "adcom",
        "label change", "safety communication", "boxed warning",
        "approv", "authoris", "authoriz",
    ))
    if event in ("regulatory_approval", "regulatory_action") or (
        reg_kw and (reg or event in ("other", "pipeline_update", ""))
    ):
        if any(w in text for w in (
            "breakthrough", "fast track", "fast-track", "orphan",
            "priority review", "rmat", "designation",
        )):
            return "Regulatory designation (Breakthrough / Fast Track / Orphan)"
        if "complete response letter" in text or re.search(r"\bcrl\b", text) or "reject" in text:
            return "Complete Response Letter or rejection"
        if "label" in text or "safety communication" in text or "boxed warning" in text:
            return "Label change or safety communication"
        if "advisory committee" in text or "adcom" in text:
            return "Advisory committee outcome"
        if any(w in text for w in ("approv", "authoris", "authoriz", "recommend")):
            return "Regulatory approval in Europe (EU)" if eu else "Regulatory approval in the US"
        return "Advisory committee outcome"
    return None


def _article_values(analysis, article, field: str, feed_key: str | None) -> list[str] | None:
    """Lowercased article values for a filter field, or None if unsupported."""
    def low(xs):
        return [str(x).lower() for x in (xs or []) if str(x).strip()]

    if field == "company":
        return low(analysis.companies)
    if field == "asset":
        return low(analysis.products) + low(analysis.molecules)
    if field == "indication":
        vals = low(analysis.indications)
        if feed_key:
            vals.append(feed_key.lower())
        return vals
    if field == "trial_id":
        return low(analysis.trial_ids)
    if field == "news_source":
        return [(article.publisher or "").lower()] if article.publisher else []
    # category / trial_acronym / news_source_type — no reliable signal; skip.
    return None


def passes_filters(analysis, article, filters: dict, feed_key: str | None) -> bool:
    """True unless a non-empty filter field has no overlap with the article."""
    for field, wanted in (filters or {}).items():
        wanted = [str(w).strip().lower() for w in (wanted or []) if str(w).strip()]
        if not wanted:
            continue  # empty = "All"
        have = _article_values(analysis, article, field, feed_key)
        if have is None:
            continue  # unsupported field — don't gate on it
        if not any(w in h or h in w for w in wanted for h in have):
            return False
    return True


def should_auto_alert(db: Session, article, analysis, priority) -> bool:
    """Decide whether ``article`` should auto-raise a review-queue alert.

    * Additional filters always apply.
    * If the feed has checked matrix cells (criteria-mode): the article's event
      must map to a topic AND that topic must be checked for a Competition Group
      the article belongs to. When groups have member companies, group matching
      is strict (the article's company must be in a checked group); when no
      group has companies yet, the group dimension is ignored (topic-only) so
      the matrix still works before groups are populated. Priority must be ≥ medium.
    * Otherwise (no cells checked): default gate — HIGH + alert-worthy event.
    """
    crit = load_criteria(db, article.feed_key)

    if not passes_filters(analysis, article, crit["filters"], article.feed_key):
        return False

    if crit["cells"]:
        topic = map_event_to_topic(analysis)
        if topic is None:
            return False
        groups = load_groups(db, article.feed_key)
        groups_have_companies = any(groups.values())
        if groups_have_companies:
            art_groups = article_group_nos(analysis, groups)
            checked = any((topic, g) in crit["cells"] for g in art_groups)
        else:
            # Groups not populated yet — match the topic in any group column.
            checked = any(label == topic for (label, _g) in crit["cells"])
        if not checked:
            return False
        return priority in (Priority.high, Priority.medium)

    # Default gate — no matrix cells checked for this feed.
    return (
        priority == Priority.high
        and (analysis.event_type or "").lower() in ALERT_WORTHY_EVENTS
    )
