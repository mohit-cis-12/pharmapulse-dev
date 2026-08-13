"""READ-ONLY: what would the feed look like if the about-ness gate were switched on?

The measurement gate for ``settings.subject_gate_news``. That flag is the first thing in the
pipeline that removes an article from a view, so it ships OFF and nothing enables it until this
script has said, on real articles, exactly what it would hide.

It answers four questions the system currently cannot answer at all:

**1. What lane is each article in?**
  A — a complete analyst keyword AND-row matched. The band is the analyst's, verbatim.
  B — no complete row, but the article IS about the feed (disease in the title, or it names a
      tracked asset/trial acronym). Real news that no rule happens to claim.
  C — the feed's vocabulary appears in the body only, with no tracked entity and no title
      subject. The nav-menu case. This is what the gate would hide.

**2. How much of the feed is lane C?** The headline number. If it is small the gate is not worth
   the risk; if it is most of the feed, that is the noise the analyst has been complaining about.

**3. Which lane-C articles would be hidden ONLY because their body was never fetched?** The
   short-body carve-out exists precisely so a blocked fetch is not mistaken for irrelevance, and
   this reports how load-bearing it actually is.

**4. What is the BC_HRP scope gate dropping, and for what stated reason?** The gates have always
   computed a precise reason and ``apply_scope_gates`` threw it away. Because the gates are pure
   and deterministic, re-running them here reproduces the historical verdict exactly.

Writes NOTHING — no status change, no membership change, no flag flip. Safe on production, though
staging is the intended target.

    docker compose -p pharmaci_staging run --rm --no-deps api \
        python scripts/measure_lane_distribution.py BC_HRP [--limit 600] [--examples 4]
"""
from __future__ import annotations

import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402

from app import membership  # noqa: E402
from app.database import SessionLocal  # noqa: E402
from app.feed_scope import apply_scope_gates  # noqa: E402
from app.keyword_rules import rules_for_text, topical_terms_for  # noqa: E402
from app.materiality import _MIN_JUDGEABLE_WORDS, is_subject  # noqa: E402
from app.models.article import Article, ArticleStatus  # noqa: E402
from app.models.enrichment import ArticleAIAnalysis  # noqa: E402


def _pct(n: int, total: int) -> str:
    return f"{n / total:6.1%}" if total else "     —"


def run(feed_key: str, limit: int, n_examples: int) -> None:
    # Ask the REAL is_subject what it would say, rather than reimplementing its logic here — a
    # copy would drift from the function it is supposed to be predicting, which is the one thing
    # a measurement gate must never do. With the flag off the function short-circuits to True for
    # news, so it is flipped for the duration of this process and restored.
    #
    # This mutates a Python attribute in a one-shot container. It touches no database row, no
    # .env, and no running worker; the API container's own settings are untouched.
    from app.config import settings
    _original = settings.subject_gate_news
    settings.subject_gate_news = True
    try:
        _measure(feed_key, limit, n_examples)
    finally:
        settings.subject_gate_news = _original


def _measure(feed_key: str, limit: int, n_examples: int) -> None:
    with SessionLocal() as db:
        # THE POPULATION MUST BE THE ONE THE FEED DISPLAYS.
        #
        # The obvious query — `Article.feed_key == feed_key` — is wrong, and wrong by more than
        # half. That column is the SURFACING scalar: the feed whose keyword query discovered the
        # article. What the feed READS is the article_feeds plane filtered to is_content, via
        # `membership.feed_membership_clause` (app/api/feed.py). Measured on staging: the scalar
        # matches 3,283 BC_HRP articles while the feed shows 1,462 — so 1,821 articles that the
        # content router had ALREADY excluded would be counted as feed noise, and a Health-Canada
        # mini-fan recall would be presented as evidence that the feed is full of junk.
        #
        # Reuse the app's own clause rather than restating it: a measurement that computes
        # membership its own way is measuring something other than the product.
        rows = db.execute(
            select(Article, ArticleAIAnalysis)
            .join(ArticleAIAnalysis, ArticleAIAnalysis.article_id == Article.id)
            .where(
                membership.feed_membership_clause(Article, feed_key),
                Article.status != ArticleStatus.filtered_out,
                Article.status != ArticleStatus.duplicate,
            )
            .order_by(Article.scraped_at.desc())
            .limit(limit)
        ).all()

        if not rows:
            print(f"measure_lane_distribution: no live articles for {feed_key}.")
            return

        tracked = topical_terms_for(db, feed_key)
        lanes: Counter[str] = Counter()
        why_c: Counter[str] = Counter()
        fallback = 0
        short_body_rescued = 0
        scope_reasons: Counter[str] = Counter()
        examples: dict[str, list[str]] = {"A": [], "B": [], "C": []}

        # Progress, flushed. Classifying one article is a regex pass over every keyword rule of
        # every feed (~1,341 rules on staging, ~140ms/article measured by the sibling band
        # comparison), so a few hundred articles is minutes, not seconds. Printing only at the end
        # makes a healthy run indistinguishable from a hung one — which is exactly how the first
        # run of this script looked.
        print(f"  classifying {len(rows)} articles against every keyword rule "
              f"(~140ms each, so roughly {len(rows) * 0.14 / 60:.0f}-{len(rows) * 0.3 / 60:.0f} min)…",
              flush=True)
        for n_done, (art, an) in enumerate(rows, 1):
            if n_done % 50 == 0:
                print(f"    …{n_done}/{len(rows)}", flush=True)
            title = art.title or ""
            body = art.cleaned_text_en or art.cleaned_text or an.summary or ""
            wc = art.word_count or 0

            if (an.model_version or "") == "heuristic-fallback":
                fallback += 1

            # Lane A — a complete analyst row claimed it, for THIS feed.
            matched = rules_for_text(db, title, body).get(feed_key)
            if matched is not None:
                lane = "A"
            else:
                # is_subject as it WOULD answer with the flag on. The live call is
                # short-circuited by the flag, so ask the two arms directly.
                subject = is_subject(
                    db, feed_key, "news", title, None, body=body, word_count=None,
                )
                lane = "B" if subject else "C"
                if lane == "C":
                    # Would the short-body carve-out rescue it anyway?
                    if wc < _MIN_JUDGEABLE_WORDS:
                        short_body_rescued += 1
                        why_c["short body — carve-out rescues it"] += 1
                    elif not tracked:
                        why_c["feed has NO tracked asset/acronym vocabulary"] += 1
                    else:
                        why_c["body-only mention, no tracked entity"] += 1

            lanes[lane] += 1
            if len(examples[lane]) < n_examples:
                tag = f"wc={wc}" + ("  FALLBACK" if (an.model_version or "") == "heuristic-fallback" else "")
                examples[lane].append(f"      {title[:86]!r}\n        {tag}")

            # What does the scope gate say, and why? (pure -> exact replay)
            dropped: dict = {}
            apply_scope_gates(
                [feed_key], title,
                products=an.products, molecules=an.molecules,
                body=an.summary or body, dropped=dropped,
            )
            if feed_key in dropped:
                scope_reasons[dropped[feed_key]] += 1

    total = len(rows)
    print(f"\nmeasure_lane_distribution — {feed_key}: {total} most-recent live articles  (READ-ONLY)\n")
    print(f"  tracked asset/acronym terms for this feed: {len(tracked)}")
    print(f"  enrichment fallbacks in the sample:        {fallback}"
          + ("   <-- entity evidence is UNRELIABLE for these" if fallback else ""))

    print("\n  lane distribution")
    print(f"    {'lane':<28} {'n':>6} {'share':>8}")
    for lane, label in (("A", "A  analyst row matched"),
                        ("B", "B  about it, no row"),
                        ("C", "C  passing mention")):
        print(f"    {label:<28} {lanes.get(lane, 0):>6} {_pct(lanes.get(lane, 0), total):>8}")

    hidden = lanes.get("C", 0) - short_body_rescued
    print(f"\n  IF subject_gate_news WERE ENABLED:")
    print(f"    articles hidden from the feed : {hidden}  ({_pct(hidden, total)} of the feed)")
    print(f"    rescued by the short-body carve-out : {short_body_rescued}")
    print(f"    still visible : {total - hidden}")
    if short_body_rescued:
        print("    NOTE: those rescues are articles whose full text was never fetched. They are\n"
              "          kept because a blocked fetch must never read as 'off topic' — but they\n"
              "          are also unjudgeable, which is a FETCH problem worth fixing separately.")

    if why_c:
        print("\n  why lane C")
        for reason, c in why_c.most_common():
            print(f"    {reason:<46} {c:>6}")

    print("\n  scope-gate verdicts (recomputed; the live path discards these)")
    if scope_reasons:
        for reason, c in scope_reasons.most_common(12):
            print(f"    {reason:<46} {c:>6}")
    else:
        print("    none — no sampled article is out of this feed's scope")

    print("\n  examples")
    for lane in ("A", "B", "C"):
        if examples[lane]:
            print(f"\n    lane {lane}")
            for line in examples[lane]:
                print(line)
    print()


def main() -> int:
    argv = list(sys.argv[1:])
    #: 300 answers "did the distribution move, and by how much?" as well as 600 does, at half the
    #: wall-clock. Raise it when a specific reading looks marginal, not by default.
    limit, n = 300, 4
    for flag, setter in (("--limit", "limit"), ("--examples", "examples")):
        if flag in argv:
            i = argv.index(flag)
            val = int(argv[i + 1])
            if setter == "limit":
                limit = val
            else:
                n = val
            del argv[i:i + 2]
    args = [a for a in argv if not a.startswith("--")]
    if not args:
        print("usage: measure_lane_distribution.py FEED_KEY [--limit N] [--examples N]")
        return 2
    run(args[0].upper(), limit, n)
    return 0


if __name__ == "__main__":
    sys.exit(main())
