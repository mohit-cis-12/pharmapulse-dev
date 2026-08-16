"""The dedup scope flag may only WIDEN the candidate set — never replace it.

`find_semantic_duplicate` scopes candidates to "the same feed". Under
`settings.ingest_nm_expand` that scope was REPLACED by an `article_feeds` membership test, with
the stated intent of adding candidates: "they would co-appear in that feed, so a near-duplicate
there is still a duplicate to collapse."

As a replacement it removed almost all of them. An article with no `article_feeds` rows makes the
subquery empty, so no candidate is comparable and dedup silently finds nothing at all.

Measured on staging 2026-08-17:

    all articles, last 30 days                              17,763
      with NO article_feeds membership                      14,120  (79%)
    alive pairs >= 0.88 similarity, never collapsed            697
      of those, >= 0.999 (near-identical)                      470
      near-identical pairs where BOTH sides lack membership    470  (all of them)
      pairs sharing the scalar feed_key                        672
      pairs sharing any membership                               2

So the widening flag was disabling deduplication for four articles in five, and 470 essentially
identical stories are sitting alive in the feed because of it. The scalar term is now kept as a
floor, which makes the flag-ON path provably a superset of flag-OFF.

Static. Needs no database, which is the only reason it can guard a query that is expensive to
exercise for real.

    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_dedup_scope.py
"""
from __future__ import annotations

import ast
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
FAILURES: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


def main() -> int:
    src = (_ROOT / "app/dedup.py").read_text(encoding="utf-8")
    fn = next(n for n in ast.walk(ast.parse(src))
              if isinstance(n, ast.FunctionDef) and n.name == "find_semantic_duplicate")
    body = ast.get_source_segment(src, fn)

    print("-- the flag-ON branch is a SUPERSET of the flag-OFF branch --")
    # Find the `if settings.ingest_nm_expand:` statement and read its two branches.
    node = next(n for n in ast.walk(fn)
                if isinstance(n, ast.If) and "ingest_nm_expand" in ast.dump(n.test))
    on = "\n".join(ast.get_source_segment(src, s) for s in node.body)
    off = "\n".join(ast.get_source_segment(src, s) for s in node.orelse)

    check("flag-OFF still scopes by the scalar feed_key",
          "Article.feed_key == article.feed_key" in off, off.strip()[:70])
    check("flag-ON KEEPS the scalar feed_key term",
          "Article.feed_key == article.feed_key" in on,
          "without it, an article with no membership rows has NO comparable candidates at all")
    check("flag-ON also adds the membership term", "ArticleFeed.article_id" in on)
    check("the two are combined with OR, not swapped", "or_(" in on,
          "AND would intersect them and be narrower than either")

    print("\n-- the scope must not silently exclude on a missing plane --")
    check("membership is an additional term, never the sole one",
          on.count("Article.feed_key == article.feed_key") >= 1
          and "ArticleFeed" in on,
          "79% of 30-day articles have no article_feeds row")

    print("\n-- the guards that make a fold safe are still in place --")
    for guard, why in (
        ("Article.id != article.id", "an article must never deduplicate against itself"),
        ("Article.duplicate_of.is_(None)", "never chain a duplicate onto a duplicate"),
        ("Article.status != ArticleStatus.duplicate", "same, via the status plane"),
        ("Article.scraped_at >= cutoff", "the recency window bounds the scan"),
    ):
        check(f"still filters on {guard.split('(')[0].strip()}", guard in body, why)

    print("\n-- the threshold is unchanged: this fix widens SCOPE, not sensitivity --")
    check("SEMANTIC_DEDUP_THRESHOLD is still 0.88", "SEMANTIC_DEDUP_THRESHOLD = 0.88" in src,
          "different Eikon filings already false-positive at 0.9863, so loosening the bar is a "
          "separate decision with its own evidence")

    print(f"\n{'FAILED: ' + '; '.join(FAILURES) if FAILURES else 'the scope flag can only widen'}")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
