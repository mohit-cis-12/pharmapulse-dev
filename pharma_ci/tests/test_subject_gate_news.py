"""`is_subject` judges ABOUT-ness for NEWS, not only for trials.

Background: `materiality.is_subject` opened with `if content_type != "trial_update": return True`,
so every news article ever processed was declared its feed's subject. That made
`exclude_mention_only` — which IS seeded on in the default feed views and IS correctly wired in
`app/api/feed.py` — a no-op for news. The noise control existed, was switched on, and never fired.

The gates here, in order of how much damage getting them wrong would do:

* **Flag OFF is byte-identical to the old behaviour.** This is the first gate in the pipeline that
  removes an article from a view, so it ships dark. If this test ever fails, a deploy silently
  starts hiding articles.
* **The short-body carve-out.** A blocked full-text fetch leaves an RSS snippet, which mechanically
  yields few term hits and usually no title subject. Without the carve-out the gate would correlate
  with FETCH FAILURE rather than relevance and would bury every article whose extraction failed,
  whatever it was about.
* **A tracked asset rescues an article whose headline never names the disease** — "Pfizer's
  atirmociclib misses in FOURLIGHT-1" is breast-cancer news and says so nowhere in the title.
* **Entity evidence is scoped to the feed's own rules**, so a BC asset cannot make an article
  subject-true in MASH.
* **The trial branch is untouched**, including when the flag is on.

    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_subject_gate_news.py
"""
from __future__ import annotations

import sys

from app import indications as _ind
from app import keyword_rules as _kr
from app.config import settings
from app.materiality import _MIN_JUDGEABLE_WORDS, is_subject

FAILURES: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


#: Stand-ins for the two registry reads `is_subject` makes. Both are looked up at CALL time
#: (attribute access / function-local import), so patching the module attribute is enough.
_DISEASE = {
    "BC_HRP": ("breast cancer", "metastatic breast cancer", "HR-positive"),
    "MASH": ("steatohepatitis", "fatty liver"),
}
_TRACKED = {
    "BC_HRP": ("atirmociclib", "FOURLIGHT-1", "camizestrant"),
    "MASH": ("resmetirom",),
}

LONG = _MIN_JUDGEABLE_WORDS + 50          # comfortably a real body
SHORT = _MIN_JUDGEABLE_WORDS - 1          # an RSS snippet


def main() -> int:
    _ind.keyword_terms_for = lambda db, k: _DISEASE.get(k, ())          # type: ignore[assignment]
    _kr.topical_terms_for = lambda db, k: _TRACKED.get(k, ())           # type: ignore[assignment]
    original = settings.subject_gate_news

    nav = "Our sections: Oncology, Breast Cancer, Cardiology. A story about tech earnings."

    try:
        # ── 1. Flag OFF — the shipped default. Nothing may change. ──────────────
        settings.subject_gate_news = False
        check("flag OFF: a pure nav-menu mention is still subject-true (legacy behaviour)",
              is_subject(None, "BC_HRP", "news", "Tech earnings beat", body=nav, word_count=LONG))
        check("flag OFF: an article naming nothing at all is still subject-true",
              is_subject(None, "BC_HRP", "news", "Weather report", body="rain", word_count=LONG))

        # ── 2. Trials are unaffected by the flag, in both directions. ──────────
        for flag in (False, True):
            settings.subject_gate_news = flag
            check(f"trial with the feed's term in its title -> subject (flag={flag})",
                  is_subject(None, "MASH", "trial_update", "A phase 2 steatohepatitis study"))
            check(f"trial with an off-topic title -> not subject (flag={flag})",
                  not is_subject(None, "MASH", "trial_update", "A myeloma study, no liver terms"))

        # ── 3. Flag ON — news is judged. ───────────────────────────────────────
        settings.subject_gate_news = True

        check("disease phrase in the TITLE -> subject",
              is_subject(None, "BC_HRP", "news", "New metastatic breast cancer data",
                         body="…", word_count=LONG))

        check("tracked ASSET in the body rescues a headline that never names the disease",
              is_subject(None, "BC_HRP", "news", "Pfizer reports a phase 3 miss",
                         body="The atirmociclib arm did not separate.", word_count=LONG))

        check("tracked TRIAL ACRONYM alone is enough",
              is_subject(None, "BC_HRP", "news", "FOURLIGHT-1 misses its primary endpoint",
                         body="No further detail.", word_count=LONG))

        # THE noise case this whole change exists for.
        check("nav-menu mention, no tracked entity -> NOT subject",
              not is_subject(None, "BC_HRP", "news", "Tech earnings beat",
                             body=nav, word_count=LONG))

        # ── 4. The short-body carve-out. ───────────────────────────────────────
        check("short body -> subject even though the gate would otherwise say no",
              is_subject(None, "BC_HRP", "news", "Tech earnings beat",
                         body=nav, word_count=SHORT),
              f"word_count={SHORT} < {_MIN_JUDGEABLE_WORDS}")
        check("exactly at the threshold is judged normally (boundary is < not <=)",
              not is_subject(None, "BC_HRP", "news", "Tech earnings beat",
                             body=nav, word_count=_MIN_JUDGEABLE_WORDS))
        check("unknown word_count (None) does not silently trigger the carve-out",
              not is_subject(None, "BC_HRP", "news", "Tech earnings beat",
                             body=nav, word_count=None))

        # ── 5. Entity evidence is scoped to the feed that owns the rule. ───────
        check("a BC asset does NOT make an article subject-true in MASH",
              not is_subject(None, "MASH", "news", "Pfizer reports a phase 3 miss",
                             body="The atirmociclib arm did not separate.", word_count=LONG))
        check("…while the same article IS subject-true in BC_HRP",
              is_subject(None, "BC_HRP", "news", "Pfizer reports a phase 3 miss",
                         body="The atirmociclib arm did not separate.", word_count=LONG))

        # ── 6. Word-boundary matching, not substring. ──────────────────────────
        check("a term inside a longer word does not count as a mention",
              not is_subject(None, "MASH", "news", "A trip to Nashville",
                             body="Nashville hosted the meeting.", word_count=LONG))
    finally:
        settings.subject_gate_news = original

    print(f"\n{'FAILED: ' + ', '.join(FAILURES) if FAILURES else 'all subject-gate checks passed'}")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
