"""Gates on the autonomous lane's nomination rule (``app/agent_nominate.py``).

Pure — no database, no network, no app. Runs on a bare runner.

The rule these gates protect: at a measured ~1.2 % base rate (213 human deliverables
over 603 days, confirmed by the analyst as "2-3 per week"), a false positive is an
irreversible client-facing email and a false negative costs nothing. So AUTO must be
**conjunctive**, and the single most important assertion in this file is G2: a lone
regulatory approval — the exact shape that made 265 of 268 legacy HIGH cards — must NOT
reach a client unattended.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import contextlib

from app import agent_nominate as _an
from app.agent_nominate import (
    EVENT_NOMINATORS,
    QUALIFIER_NOMINATORS,
    STORY_SUPPRESS_DAYS,
    TIER_AUTO,
    TIER_LOG,
    TIER_REVIEW,
    Candidate,
    nominate,
)

NOW = datetime(2026, 8, 3, 9, 0, tzinfo=timezone.utc)


@contextlib.contextmanager
def unfrozen():
    """Temporarily lift the AUTO freeze.

    AUTO is frozen for the duration of the materiality → ticked-criteria-cell transition
    (``agent_nominate.AUTO_FROZEN``). Simply deleting the AUTO gates for that period would mean
    the conjunctive precision rule — the whole reason this file exists — goes untested for
    however long the transition takes, and comes back untested. So both are gated: G0 asserts the
    freeze actually holds, and the AUTO gates run with it lifted so the rule underneath stays
    correct for the day it unfreezes.
    """
    prev = _an.AUTO_FROZEN
    _an.AUTO_FROZEN = False
    try:
        yield
    finally:
        _an.AUTO_FROZEN = prev


def _base(**kw) -> Candidate:
    """A candidate that would reach AUTO, so each gate can knock out one thing."""
    defaults = dict(
        article_id="a1",
        feed_key="BC_HRP",
        title="Company X reports positive Phase 3 readout in HR+/HER2- breast cancer",
        event_type="clinical_readout",
        priority_score=80,
        materiality=85,
        source_tier=1,
        is_content=True,
        is_mention_only=False,
        is_subject=True,
        is_administrative=False,
        published_at=NOW - timedelta(hours=3),
        scraped_at=NOW - timedelta(hours=1),
        tracked_entity_hits=("Company X",),
    )
    defaults.update(kw)
    return Candidate(**defaults)


def main() -> int:
    failures: list[str] = []
    ran = 0

    def check(name: str, cond: bool, detail: str = "") -> None:
        nonlocal ran
        ran += 1
        if cond:
            print(f"  PASS  {name}")
        else:
            print(f"  FAIL  {name} — {detail}")
            failures.append(name)

    # G0 — THE FREEZE HOLDS. While AUTO_FROZEN is set, no candidate reaches AUTO no matter how
    # strong: a client email is irreversible and the conjunction is one dimension short until
    # the ticked criteria cell replaces materiality. The strongest possible candidate must land
    # in REVIEW, and must say why.
    v = nominate(_base(), now=NOW)
    check("G0 AUTO is frozen — the strongest candidate lands in REVIEW",
          _an.AUTO_FROZEN and v.tier == TIER_REVIEW, v.explain())
    check("G0b the freeze explains itself",
          any("frozen" in b for b in v.blockers), v.explain())

    # G1 — the happy path still works. Two signals agree (clinical + tracked_asset),
    # the band and the source are strong.
    with unfrozen():
        v = nominate(_base(), now=NOW)
    check("G1 two agreeing signals reach AUTO", v.tier == TIER_AUTO, v.explain())

    # G2 — THE REGRESSION GUARD. A lone regulatory approval, maximum score, primary
    # source, no tracked-entity hit. The legacy gate sent this; this rule must not.
    v = nominate(
        _base(
            event_type="regulatory_approval",
            materiality=95,
            priority_score=95,
            tracked_entity_hits=(),
        ),
        now=NOW,
    )
    check(
        "G2 lone regulatory approval does NOT reach AUTO",
        v.tier == TIER_REVIEW,
        f"got {v.tier}: {v.explain()}",
    )
    check(
        "G2b …and names at least one concrete reason",
        len(v.blockers) >= 1 and all(b.strip() for b in v.blockers),
        f"blockers={v.blockers}",
    )

    # G2c — THE GATE THAT WAS MISSING, and the reason G2 gave false comfort.
    # `event_type` is scalar, so the four event nominators are pairwise disjoint and the
    # only possible second signal was `tracked_asset` — which fires on nearly every row
    # of a feed tracking 141 companies. So a lone regulatory approval WITH a company
    # mention reached AUTO under the original rule: exactly the 265-of-268 shape, with
    # the conjunctive rule providing cover. G2 passed only because it omitted the hit.
    # A bare "X approved" headline with no corroborating substance must not auto-send.
    v = nominate(
        _base(
            title="Regulatory update: Company X",   # asserts nothing
            event_type="regulatory_approval",
            materiality=95,
            priority_score=95,
            tracked_entity_hits=("company x",),      # the qualifier DOES fire
        ),
        now=NOW,
    )
    check(
        "G2c lone approval + tracked hit but uncorroborated title stays out of AUTO",
        v.tier == TIER_REVIEW,
        f"got {v.tier}: {v.explain()}",
    )
    check(
        "G2d …and names the corroboration failure",
        any("corroborate" in b for b in v.blockers),
        f"blockers={v.blockers}",
    )

    # G2e — the same story, properly corroborated, SHOULD reach AUTO. The rule must
    # discriminate, not merely refuse everything.
    with unfrozen():
        v = nominate(
            _base(
                title="FDA approves Company X's therapy for HR+/HER2- breast cancer",
                event_type="regulatory_approval",
                priority_score=95,
                tracked_entity_hits=("company x",),
            ),
            now=NOW,
        )
    check("G2e corroborated approval on a tracked company reaches AUTO",
          v.tier == TIER_AUTO, f"got {v.tier}: {v.explain()}")

    # G2f — no tracked company means no AUTO, however strong the story.
    v = nominate(
        _base(
            title="FDA approves a therapy for HR+/HER2- breast cancer",
            event_type="regulatory_approval",
            materiality=95, priority_score=95,
            tracked_entity_hits=(),
        ),
        now=NOW,
    )
    check("G2f untracked company cannot AUTO", v.tier == TIER_REVIEW, v.explain())

    # G3 — surfacing-only rows are vetoed outright. Roughly half of BC_HRP membership
    # is is_content=false; letting those through would double the candidate volume with
    # items that are not about breast cancer.
    v = nominate(_base(is_content=False), now=NOW)
    check("G3 is_content=false is vetoed", v.tier == TIER_LOG and bool(v.vetoes), v.explain())

    # G4 — an already-alerted article never re-fires. This is what makes the loop safe
    # to run repeatedly without a perfectly exact watermark.
    v = nominate(_base(already_alerted=True), now=NOW)
    check("G4 already-alerted article is vetoed", v.tier == TIER_LOG, v.explain())

    # G5 — story-level suppression: a sibling in the same dedup cluster went out
    # yesterday, so the second outlet's re-report must not produce a second email.
    v = nominate(_base(story_alerted_at=NOW - timedelta(days=1)), now=NOW)
    check("G5 recent story sibling is vetoed", v.tier == TIER_LOG, v.explain())

    # …but the suppression expires, or a genuine follow-up months later is lost.
    with unfrozen():
        v = nominate(
            _base(story_alerted_at=NOW - timedelta(days=STORY_SUPPRESS_DAYS + 1)), now=NOW
        )
    check("G5b expired story suppression allows AUTO again", v.tier == TIER_AUTO, v.explain())

    # G6 — undated rows are a real recall hole, so they must still surface, but they
    # cannot be auto-sent: we cannot establish they are today's news.
    v = nominate(_base(published_at=None), now=NOW)
    check("G6 undated goes to REVIEW, not AUTO", v.tier == TIER_REVIEW, v.explain())

    # G7 — an aggregator re-report is not a primary source.
    v = nominate(_base(source_tier=3), now=NOW)
    check("G7 tier-3 source cannot AUTO", v.tier == TIER_REVIEW, v.explain())

    # G8 — administrative noise (equity grants, Rule 5635 notices) is vetoed.
    v = nominate(_base(event_type="administrative", is_administrative=True), now=NOW)
    check("G8 administrative is vetoed", v.tier == TIER_LOG, v.explain())

    # G9 — a MEDIUM band with a signal is worth a human's glance, not a client email. The
    # discriminator here used to be materiality; it is the analyst band now (priority_score is
    # its numeric view: high 75 / medium 50 / low 25).
    with unfrozen():
        v = nominate(_base(priority_score=50), now=NOW)
    check("G9 medium band lands in REVIEW", v.tier == TIER_REVIEW, v.explain())

    # G9b — a LOW band is logged, not shown. Note the band gates the NOMINATORS too
    # (_nom_clinical and _nom_tracked_asset both require >= REVIEW_BAND_FLOOR), so a low-band
    # article does not merely fail the AUTO conjunction — nothing fires at all and it takes the
    # early "no nominator" return. That is why the verdict carries reasons, not blockers.
    # Load-bearing consequence: an analyst marking a keyword row LOW is deciding that its
    # articles never reach the review queue.
    with unfrozen():
        v = nominate(_base(priority_score=25), now=NOW)
    check("G9b low band lands in LOG", v.tier == TIER_LOG, v.explain())
    check("G9b …and explains itself via the no-nominator reason",
          any("band" in r for r in v.reasons), f"reasons={v.reasons}")

    # G9c — MEDIUM must not auto-send. AUTO's floor sits above REVIEW's; collapsing them onto
    # one floor would silently widen the client-email lane to every medium article.
    with unfrozen():
        v = nominate(_base(priority_score=50), now=NOW)
    check("G9c medium band cannot reach AUTO even unfrozen", v.tier == TIER_REVIEW, v.explain())
    check("G9c …and names the band floor",
          any("not HIGH" in b for b in v.blockers), f"blockers={v.blockers}")

    # G10 — nothing fired at all: logged, never silently dropped.
    v = nominate(
        _base(event_type="other", priority_score=25, tracked_entity_hits=()), now=NOW
    )
    check("G10 no signal lands in LOG with a reason", v.tier == TIER_LOG and bool(v.reasons), v.explain())

    # G11 — the structural invariant behind the whole rule: the event nominators key on
    # a SCALAR event_type, so counting two of them is impossible by construction. This
    # gate exists so nobody "restores" a 2-of-N rule without confronting that.
    check(
        "G11 tracked_asset is a qualifier, not an event nominator",
        "tracked_asset" in QUALIFIER_NOMINATORS
        and "tracked_asset" not in EVENT_NOMINATORS,
        f"event={sorted(EVENT_NOMINATORS)} qualifier={sorted(QUALIFIER_NOMINATORS)}",
    )

    # G12 — every verdict explains itself. An unexplained nomination is unusable.
    for tier_case in (_base(), _base(is_content=False), _base(priority_score=50)):
        if not nominate(tier_case, now=NOW).explain():
            failures.append("G12 empty explanation")
    check("G12 every verdict explains itself", "G12 empty explanation" not in failures)

    # Counted, not hardcoded — a hardcoded denominator silently under-reports the moment
    # a gate is added, which is exactly what happened when G2c-G2f were introduced.
    print(f"\n{ran - len(failures)}/{ran} nomination gates passed")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
