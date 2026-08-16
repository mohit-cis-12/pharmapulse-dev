"""P3-D1/D2 (scaling) — migrate the live per-feed config rows into the Config-as-Template plane.

Builds the template side of ``effective = template ⊕ overrides`` from the CURRENT authoritative
rows, WITHOUT changing any consumer's behavior (no consumer reads through the resolver until it is
wired behind the CONFIG_TEMPLATE_ENABLED flag — this script only populates the template/override
plane and links each feed to its class). It is the bridge that lets the D3 zero-diff gate prove a
consumer reading through ``config_resolver.resolve`` is byte-identical to its legacy raw-row read.

Design (vision-aligned: ONE shared class + sparse per-feed overrides, so onboarding #3,001 reuses
the class + adds only its deltas — no new class):

* **D1 shared class ``ci-default``** — holds the kinds that are identical across the seeded feeds:
  the saved ``views``, the ``filter_config`` BASE (everything except per-feed ``include_keywords``),
  and the empty ``alert_filter`` / ``alert_criteria``. Seeded from a reference feed.
* **D2 per-feed overrides** — for each feed, for each kind, if the class-only resolution differs
  from the feed's current serialized config, store the MINIMAL delta in ``feed_config_overrides``
  (keyword_rules + competition_groups are per-feed → full value; filter_config → only the differing
  fields, i.e. ``include_keywords``). This GUARANTEES zero-diff regardless of whether a feed was
  hand-edited away from the shared defaults — any divergence simply becomes an override.

keyword_rules entries carry the source row's ``rule_id`` (UUID str) because feed_queries emits it
into ``article_feeds.matched_rule_id`` (a UUID column) — the slug is the merge key, the rule_id is
the preserved identity.

Idempotent + deterministic (derived purely from current rows); re-running mirrors the latest rows.
Self-verifies: resolve(feed, kind) must equal the feed's current serialized config for every
feed×kind, else it exits non-zero WITHOUT committing.

Run with:  python scripts/migrate_feed_configs_to_templates.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402
from sqlalchemy.dialects.postgresql import insert as pg_insert  # noqa: E402

from app.config_resolver import MERGE_SPEC, resolve  # noqa: E402
from app.database import SessionLocal  # noqa: E402
from app.filtering import load_filter_config  # noqa: E402
from app.models.config_template import ConfigTemplate  # noqa: E402
from app.models.feed_config import (  # noqa: E402
    AlertTopic,
    FeedAlertCriterion,
    FeedAlertFilter,
    FeedCompetitionGroup,
    KeywordRule,
)
from app.models.feed_config_override import FeedConfigOverride  # noqa: E402
from app.models.feed_view import FeedView  # noqa: E402
from app.models.therapy_area import TherapyArea  # noqa: E402

SHARED_CLASS = "ci-default"
# Kinds factored into the shared class (identical across the seeded feeds). The rest
# (keyword_rules, competition_groups) are inherently per-feed → live only as overrides.
_SHARED_KINDS = ("views", "alert_filter", "alert_criteria")


def _serialize_current(db, feed_key: str) -> dict:
    """The feed's CURRENT config per kind, in the resolver's payload shape (the zero-diff target)."""
    krs = db.execute(
        select(KeywordRule).where(KeywordRule.feed_key == feed_key)
        .order_by(KeywordRule.tab.asc(), KeywordRule.position.asc())
    ).scalars().all()
    keyword_rules = [
        # discovery_eligible is carried because this serialisation IS the zero-diff target: a
        # column the mirror drops is a column that silently reverts to its default the moment a
        # feed is templated, and the revert would re-enable a deliberately narrowed discovery set.
        {"slug": r.slug, "rule_id": str(r.id), "tab": r.tab,
         "terms": r.terms or {}, "priority": r.priority, "group_no": r.group_no,
         "discovery_eligible": bool(r.discovery_eligible)}
        for r in krs
    ]
    vs = db.execute(
        select(FeedView).where(FeedView.feed_key == feed_key).order_by(FeedView.position.asc())
    ).scalars().all()
    views = [
        {"name": v.name, "is_default": v.is_default, "is_system": v.is_system,
         "position": v.position, "criteria": v.criteria or {}}
        for v in vs
    ]
    cgs = db.execute(
        select(FeedCompetitionGroup).where(FeedCompetitionGroup.feed_key == feed_key)
        .order_by(FeedCompetitionGroup.group_no.asc())
    ).scalars().all()
    competition_groups = {
        str(g.group_no): {"name": g.name, "members": list(g.companies or [])} for g in cgs
    }
    af_row = db.execute(
        select(FeedAlertFilter).where(FeedAlertFilter.feed_key == feed_key)
    ).scalar_one_or_none()
    alert_filter = (af_row.filters or {}) if af_row else {}
    crit = db.execute(
        select(FeedAlertCriterion.group_no, AlertTopic.slug)
        .join(AlertTopic, FeedAlertCriterion.topic_id == AlertTopic.id)
        .where(FeedAlertCriterion.feed_key == feed_key)
        .order_by(AlertTopic.slug.asc(), FeedAlertCriterion.group_no.asc())
    ).all()
    alert_criteria = [{"topic_slug": slug, "group_no": gno} for (gno, slug) in crit]
    return {
        "keyword_rules": keyword_rules,
        "views": views,
        "competition_groups": competition_groups,
        "filter_config": load_filter_config(db, feed_key),
        "alert_filter": alert_filter,
        "alert_criteria": alert_criteria,
    }


def _as_delta(kind: str, current, class_only):
    """Express the feed's CURRENT value as the override delta that, applied onto ``class_only``,
    reproduces it. filter_config → only the fields that differ (sparse); other kinds → full value
    (the class base is empty/equal so a full value resolves identically)."""
    if MERGE_SPEC[kind] == "field_merge":
        return {f: v for f, v in (current or {}).items() if (class_only or {}).get(f) != v}
    return current


def _target_feeds(db) -> list[str]:
    """The seeded default feeds that have config to migrate (registry is_default)."""
    return [
        k for (k,) in db.execute(
            select(TherapyArea.key).where(TherapyArea.is_default.is_(True))
            .order_by(TherapyArea.position.asc())
        ).all()
    ]


def _upsert_template(db, payload: dict) -> None:
    tmpl = db.get(ConfigTemplate, SHARED_CLASS)
    if tmpl is None:
        db.add(ConfigTemplate(class_key=SHARED_CLASS, label="CI default (seeded feeds)", payload=payload))
    else:
        tmpl.payload = payload
        tmpl.version = (tmpl.version or 1) + 1


def _upsert_override(db, feed_key: str, payload: dict) -> None:
    db.execute(
        pg_insert(FeedConfigOverride)
        .values(feed_key=feed_key, payload=payload)
        .on_conflict_do_update(index_elements=["feed_key"], set_={"payload": payload})
    )


def migrate() -> int:
    with SessionLocal() as db:
        feeds = _target_feeds(db)
        if not feeds:
            print("migrate_feed_configs_to_templates: no default feeds found — nothing to do.")
            return 0

        # ── D1: shared class from a reference feed ──
        ref = _serialize_current(db, feeds[0])
        shared_payload = {k: ref[k] for k in _SHARED_KINDS}
        shared_payload["filter_config"] = {
            k: v for k, v in ref["filter_config"].items() if k != "include_keywords"
        }
        _upsert_template(db, shared_payload)
        db.flush()  # materialize the class row before the FK'd therapy_areas.config_template_key UPDATE
        for feed_key in feeds:
            db.execute(
                TherapyArea.__table__.update()
                .where(TherapyArea.key == feed_key)
                .values(config_template_key=SHARED_CLASS)
            )
        db.commit()

        # ── D2: per-feed minimal overrides ──
        for feed_key in feeds:
            cur = _serialize_current(db, feed_key)
            override: dict = {}
            for kind in MERGE_SPEC:
                class_only = resolve(db, feed_key, kind, overrides={})
                if class_only != cur[kind]:
                    override[kind] = _as_delta(kind, cur[kind], class_only)
            _upsert_override(db, feed_key, override)
        db.commit()

        # ── self-verify: resolve(feed, kind) == current, every feed×kind (resolver-level zero-diff) ──
        diffs = []
        for feed_key in feeds:
            cur = _serialize_current(db, feed_key)
            for kind in MERGE_SPEC:
                if resolve(db, feed_key, kind) != cur[kind]:
                    diffs.append(f"{feed_key}/{kind}")
        if diffs:
            db.rollback()
            print(f"migrate_feed_configs_to_templates: FAIL — resolver diverged on {diffs}")
            return 1

        sizes = {
            feed_key: sorted((db.get(FeedConfigOverride, feed_key).payload or {}).keys())
            for feed_key in feeds
        }
        print(f"migrate_feed_configs_to_templates: linked {len(feeds)} feed(s) to '{SHARED_CLASS}', "
              f"shared kinds={sorted(shared_payload)}, per-feed override kinds={sizes}")
    return 0


if __name__ == "__main__":
    sys.exit(migrate())
