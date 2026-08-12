"""READ-ONLY: compare the OLD computed priority band against the NEW analyst-row band.

The control for the riskiest part of the keyword-priority rework. The old band was a weight sum
over ``priority_rule_weights``, floored by the article's keyword stamp — and that floor demoted a
configured HIGH to MEDIUM on purpose, because broad "high" rules would otherwise flag every match
HIGH and the band would lose its triage value (workers/enrich_tasks.py, pre-rework). The new band
is whatever the matched keyword ROW says, verbatim.

Those two things mean different things. "High" used to mean *a big event happened*; it now means
*an analyst watchlisted this combination*. Nine downstream consumers read the band — the executive
brief, the catalyst LLM budget, signal detection, workflow triggers, saved-view lenses, RAG and
synthesis ranking, the analytics KPI series — so the distribution shift is the thing to look at
before shipping, not after.

Writes NOTHING. Run it on staging (or against a prod replica) and read the confusion matrix.

    docker compose -p pharmaci_staging run --rm --no-deps api \
        python scripts/compare_priority_bands.py [FEED_KEY] [--examples N]
"""
from __future__ import annotations

import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402

from app.database import SessionLocal  # noqa: E402
from app.models.article import Article  # noqa: E402
from app.models.enrichment import ArticleAIAnalysis, Priority  # noqa: E402
from app.priority import load_weights, max_priority, score_article  # noqa: E402
from workers.enrich_tasks import _band_for_article, _matched_rules_all_feeds  # noqa: E402

_KW = {"high": Priority.high, "medium": Priority.medium, "low": Priority.low}
_ORDER = ("high", "medium", "low", "ignore")


def _old_band(db, an, art, weights) -> Priority:
    """The pre-rework band: weight sum, then the keyword floor with its HIGH→MEDIUM demotion."""
    enrichment = {
        "headline": an.headline,
        "summary": an.summary,
        "key_facts": an.key_facts,
        "competitive_implications": an.competitive_implications,
        "event_type": an.event_type,
        "trial_phase": an.trial_phase,
        "companies": an.companies,
        "geography": an.geography,
        "regulatory_body": an.regulatory_body,
        "llm_signal": an.priority_llm_signal.value if an.priority_llm_signal else "low",
        "confidence_score": an.confidence_score,
    }
    scored = score_article(enrichment, feed_topic=art.feed_key, weights=weights)
    kw_floor = _KW.get((art.keyword_priority or "").lower())
    if kw_floor == Priority.high:
        kw_floor = Priority.medium
    return max_priority(scored["priority"], kw_floor)


def run(feed_key: str | None, n_examples: int, limit: int | None) -> None:
    with SessionLocal() as db:
        weights = load_weights(db)
        stmt = select(ArticleAIAnalysis, Article).join(
            Article, Article.id == ArticleAIAnalysis.article_id
        )
        if feed_key:
            stmt = stmt.where(Article.feed_key == feed_key)
        # Sampling matters here: scoring one article is a regex pass over every keyword rule of
        # every feed, so an unbounded BC_HRP scan is 5,104 x 1,341 and ran for over an hour at
        # 100% of one core without finishing. A few hundred recent rows answer "did the
        # distribution move?" just as well. Newest first, so the sample reflects the feed today.
        if limit:
            stmt = stmt.order_by(Article.scraped_at.desc()).limit(limit)
        rows = db.execute(stmt).all()

        matrix: Counter[tuple[str, str]] = Counter()
        old_dist: Counter[str] = Counter()
        new_dist: Counter[str] = Counter()
        basis: Counter[str] = Counter()
        examples: dict[tuple[str, str], list[str]] = defaultdict(list)

        for an, art in rows:
            old = _old_band(db, an, art, weights)
            # Match on the SAME text enrichment uses — the English full body, falling back to
            # the summary. Matching on title+summary alone badly understates the hit rate (the
            # rules carry long indication phrases that appear in the article, not the headline),
            # which would make keyword coverage look far worse than it is.
            body = getattr(art, "cleaned_text_en", None) or getattr(art, "cleaned_text", None) \
                or an.summary
            rule = (_matched_rules_all_feeds(db, art.title, body).get(art.feed_key)
                    if art.feed_key else None)
            new, why = _band_for_article(rule, art)

            matrix[(old.value, new.value)] += 1
            old_dist[old.value] += 1
            new_dist[new.value] += 1
            # Which rung of the ladder decided it — a large "default" share means keyword
            # coverage is the real problem, not the band change.
            basis["matched row" if "keyword rule" in why
                  else "ingest stamp" if "ingest" in why else "default"] += 1
            if old != new and len(examples[(old.value, new.value)]) < n_examples:
                examples[(old.value, new.value)].append(
                    f"      {(art.title or '')[:88]!r}\n        {why}"
                )

    total = len(rows)
    if not total:
        print(f"compare_priority_bands: no enriched articles for {feed_key or 'any feed'}.")
        return

    scope = feed_key or "ALL FEEDS"
    note = f"most recent {total}" if limit else f"all {total}"
    print(f"\ncompare_priority_bands — {scope}: {note} enriched articles  (READ-ONLY)\n")

    print("  distribution")
    print(f"    {'band':<8} {'old':>8} {'new':>8} {'delta':>8}")
    for band in _ORDER:
        o, n = old_dist.get(band, 0), new_dist.get(band, 0)
        if o or n:
            print(f"    {band:<8} {o:>8} {n:>8} {n - o:>+8}")

    print("\n  confusion matrix (old band -> new band)")
    print("    " + "old -> new".ljust(12) + "".join(f"{b:>9}" for b in _ORDER))
    for old in _ORDER:
        if not any(matrix.get((old, new)) for new in _ORDER):
            continue
        cells = "".join(f"{matrix.get((old, new), 0):>9}" for new in _ORDER)
        print(f"    {old:<12}{cells}")

    unchanged = sum(matrix[(b, b)] for b in _ORDER)
    moved = total - unchanged
    promoted = sum(c for (o, n), c in matrix.items() if _ORDER.index(n) < _ORDER.index(o))
    demoted = sum(c for (o, n), c in matrix.items() if _ORDER.index(n) > _ORDER.index(o))
    print(f"\n  unchanged {unchanged} ({unchanged / total:.0%}) · "
          f"moved {moved} ({moved / total:.0%}) · promoted {promoted} · demoted {demoted}")

    print("\n  what decided the new band")
    for k, c in basis.most_common():
        print(f"    {k:<14} {c:>7} ({c / total:.0%})")
    if basis.get("default"):
        print("    NOTE: 'default' means no keyword row claimed the article and no ingest stamp "
              "survived.\n          A large share here is a keyword-coverage gap, not a band problem.")

    if examples:
        print("\n  examples of every transition that moved")
        for (old, new), items in sorted(examples.items()):
            print(f"\n    {old} -> {new}")
            for line in items:
                print(line)
    print()


def main() -> int:
    argv = list(sys.argv[1:])
    #: Sampled by default. Scoring one article is a regex pass over every keyword rule of every
    #: feed, so an unbounded BC_HRP scan is 5,104 x 1,341 and runs over an hour at 100% of a
    #: core. Pass --limit 0 when you genuinely want the whole corpus.
    n, limit = 3, 400
    if "--examples" in argv:
        i = argv.index("--examples")
        n = int(argv[i + 1])
        del argv[i:i + 2]
    if "--limit" in argv:
        i = argv.index("--limit")
        limit = int(argv[i + 1]) or None
        del argv[i:i + 2]
    args = [a for a in argv if not a.startswith("--")]
    run(args[0].upper() if args else None, n, limit)
    return 0


if __name__ == "__main__":
    sys.exit(main())
