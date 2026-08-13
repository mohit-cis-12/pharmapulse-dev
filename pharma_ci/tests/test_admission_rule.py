"""Admission: a full article needs a keyword match; a headline lets the AI decide.

The analyst's rule, verbatim in substance:

    If the AI is able to scrape out the whole article, then the keyword match should be there, and
    that should be the only way the news gets into the feed. If it is not able to fetch the whole
    article and it has to take the decision on the title itself, then the AI should take the call.

Before this, the dominant route into a feed was the body-wide vocabulary scan inside
``tag_indications``: any tracked phrase anywhere in the text admitted the article with no analyst
rule involved. Measured over 300 live BC_HRP articles, **52%** arrived that way — which is why an
article can appear in the feed carrying no band at all: no row claimed it.

What the fixtures pin, in order of how much damage getting them wrong would do:

* **The flag defaults OFF.** After this rule is on, a missing row in the sheet costs the STORY, not
  just the label. It must not switch itself on.
* **A provider outage does not admit everything.** ``_fallback_enrich`` returns ``relevant: True``
  with empty entities on ANY exception, including a DeepSeek 402. On the title-only branch that
  would turn a billing lapse into a flood, so an unavailable model is *undecided*, not *relevant*.
* **The title is tried against the analyst's own rules before the model is asked.** It is the same
  rule with less text, and a title match is far better evidence than a verdict the code's own
  comment measures as disagreeing with itself ~4 times in 20.
* **The boundary is exactly ``_MIN_ADMISSION_WORDS``** — the same threshold ``crawl_tasks`` uses to
  call an extraction successful, so "the rules saw the whole article" means the same thing in both
  places.

    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_admission_rule.py
"""
from __future__ import annotations

import sys

from app.config import settings
from workers.enrich_tasks import _MIN_ADMISSION_WORDS

FAILURES: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


def admit(content_inds, rule_matches, word_count, *, title_rules=None,
          model="deepseek", relevant=True, enabled=True, opted_in=None) -> list[str]:
    """The admission decision, mirroring workers/enrich_tasks.py.

    Kept as a faithful transcription rather than an import because the real block sits mid-way
    through a 400-line task that needs a database, an LLM and a live article row. The fixtures
    below are about the DECISION TABLE; `test_intra_project_imports` guards the wiring.
    """
    # Per-feed opt-in. A single global switch would be destructive: measured on staging,
    # KRAS_NSCLC / KRAS_CRC / KRAS_PDAC have ZERO keyword rules (they are fed by the parent's
    # rules plus the sibling broadcast) and MASH/AUD/ALD have 2-3 against 1,148 articles. A
    # global flip would empty the first three entirely and collapse the rest.
    opted = set(content_inds) if opted_in is None else set(opted_in)
    if not enabled:
        return list(content_inds)
    title_rules = title_rules or {}
    full_text = word_count >= _MIN_ADMISSION_WORDS
    kept = []
    for fk in content_inds:
        if fk not in opted:
            kept.append(fk)                 # feed has not opted in — unchanged behaviour
        elif rule_matches.get(fk) is not None:
            kept.append(fk)
        elif not full_text:
            if title_rules.get(fk) is not None:
                kept.append(fk)
            elif model == "heuristic-fallback":
                continue
            elif relevant:
                kept.append(fk)
    return kept


def main() -> int:
    RULE = object()

    print("-- the flag defaults OFF (nothing changes until it is switched on) --")
    check("settings.admission_requires_keyword is False by default",
          settings.admission_requires_keyword is False)
    check("disabled: an unclaimed article is still admitted",
          admit(["BC_HRP"], {}, 5000, enabled=False) == ["BC_HRP"])

    print("\n-- FULL TEXT: a keyword match is required, and is the ONLY way in --")
    check("full text + matching rule -> admitted",
          admit(["BC_HRP"], {"BC_HRP": RULE}, 5000) == ["BC_HRP"])
    check("full text + NO rule -> refused",
          admit(["BC_HRP"], {}, 5000) == [])
    check("full text + no rule, even when the AI says relevant -> refused",
          admit(["BC_HRP"], {}, 5000, relevant=True) == [],
          "the AI does not get a vote when the rules could read the whole article")

    print("\n-- TITLE ONLY: the rules get first refusal, then the AI decides --")
    short = _MIN_ADMISSION_WORDS - 1
    check("title matches an analyst rule -> admitted without asking the model",
          admit(["BC_HRP"], {}, short, title_rules={"BC_HRP": RULE}) == ["BC_HRP"])
    check("no title match, AI says relevant -> admitted",
          admit(["BC_HRP"], {}, short, relevant=True) == ["BC_HRP"])
    check("no title match, AI says NOT relevant -> refused",
          admit(["BC_HRP"], {}, short, relevant=False) == [])

    print("\n-- a provider outage must not admit everything it could not read --")
    check("heuristic-fallback -> refused despite relevant=True",
          admit(["BC_HRP"], {}, short, model="heuristic-fallback", relevant=True) == [],
          "undecided is not relevant")
    check("…but a fallback article WITH a keyword match still gets in",
          admit(["BC_HRP"], {"BC_HRP": RULE}, short, model="heuristic-fallback") == ["BC_HRP"],
          "the rule matched on real text; the model was never needed")

    print(f"\n-- the boundary is exactly {_MIN_ADMISSION_WORDS} words --")
    check(f"{_MIN_ADMISSION_WORDS - 1} words counts as title-only (AI decides)",
          admit(["BC_HRP"], {}, _MIN_ADMISSION_WORDS - 1, relevant=True) == ["BC_HRP"])
    check(f"{_MIN_ADMISSION_WORDS} words counts as full text (rule required)",
          admit(["BC_HRP"], {}, _MIN_ADMISSION_WORDS, relevant=True) == [])
    check(f"{_MIN_ADMISSION_WORDS + 1} words counts as full text",
          admit(["BC_HRP"], {}, _MIN_ADMISSION_WORDS + 1, relevant=True) == [])

    print("\n-- per-feed OPT-IN: a feed with no rules must never be emptied --")
    check("a feed that has NOT opted in is untouched",
          admit(["KRAS_NSCLC"], {}, 5000, opted_in=[]) == ["KRAS_NSCLC"],
          "KRAS_NSCLC has ZERO keyword rules — a global switch would empty it")
    check("opted-in and not-opted-in feeds coexist on one article",
          admit(["BC_HRP", "MASH"], {}, 5000, opted_in=["BC_HRP"]) == ["MASH"],
          "BC_HRP enforces, MASH untouched")
    check("opting a rule-less feed IN would empty it — the reason this is opt-in",
          admit(["KRAS_NSCLC"], {}, 5000, opted_in=["KRAS_NSCLC"]) == [])

    print("\n-- admission is PER FEED --")
    check("a BC rule admits BC and not MASH",
          admit(["BC_HRP", "MASH"], {"BC_HRP": RULE}, 5000) == ["BC_HRP"])
    check("rules in two feeds admit both",
          admit(["BC_HRP", "MASH"], {"BC_HRP": RULE, "MASH": RULE}, 5000)
          == ["BC_HRP", "MASH"])
    check("neither feed claims it -> admitted to neither",
          admit(["BC_HRP", "MASH"], {}, 5000) == [])

    print(f"\n{'FAILED: ' + '; '.join(FAILURES) if FAILURES else 'admission rule behaves as specified'}")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
