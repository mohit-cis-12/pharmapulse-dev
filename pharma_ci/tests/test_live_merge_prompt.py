"""Seam-merge + prompt-policy guards for CI Scientists Live.

Covers the two things that made a real 73-minute capture come back "not word for word":

1. **Seam dedup.** Windows overlap by `live_gemini_overlap_s`, so the same speech is
   transcribed twice. The old rule needed BOTH t0 within 1500ms AND a byte-identical
   first-40-chars, compared only against the previous segment — but Gemini's in-window
   timestamps drift, so the duplicate landed >1.5s away and survived (~30s of duplicated
   speech per seam), while a different word-chop defeated the byte compare. The existing
   gate never caught this: its fixture has conveniently non-colliding timestamps.
2. **Prompt policy.** The transcript must be VERBATIM while Q&A is SANITIZED. These are
   opposite instructions in one prompt, so a regression here is silent and only shows up
   in a shipped transcript.

    docker compose ... run --rm --no-deps api python tests/test_live_merge_prompt.py
"""
from __future__ import annotations

import sys

from app.live import structuring, transcription

FAILURES: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


def _win(segs):
    return {"transcript": segs, "sections": [], "qa_pairs": [], "metrics": [],
            "highlights": [], "speakers": [], "exec_summary": ""}


def main() -> int:
    # ── 1. THE REAL FAILURE: same sentence, drifted timestamps + different chop ──
    # Window A ends with a sentence at 280s; window B (starting 270s) sees the same
    # sentence 2.4s "later" by its own clock and punctuates it differently.
    a = _win([{"t0_ms": 280_000, "t1_ms": 286_000,
               "text": "Kisqali delivered strong growth in the quarter."}])
    b = _win([{"t0_ms": 12_400, "t1_ms": 18_000,          # +270s offset → 282.4s absolute
               "text": "KISQALI delivered strong growth in the quarter,"}])
    merged = transcription._merge_windows([(0, a), (270_000, b)])
    texts = [s["text"] for s in merged["transcript"]]
    check("seam duplicate removed despite 2.4s timestamp drift + different casing/punctuation",
          len(texts) == 1, f"{len(texts)} segments: {texts}")

    # ── 2. Must NOT drop genuinely distinct speech that merely starts alike ──
    c = _win([
        {"t0_ms": 0, "t1_ms": 4000, "text": "Thank you. Next question comes from Peter at BNP."},
        {"t0_ms": 60_000, "t1_ms": 64_000, "text": "Thank you. Next question comes from Sachin at BofA."},
    ])
    merged2 = transcription._merge_windows([(0, c)])
    check("distinct segments sharing a long prefix are both kept",
          len(merged2["transcript"]) == 2, str(len(merged2["transcript"])))

    # ── 3. Far-apart identical phrasing is kept (real repetition, not a seam) ──
    d = _win([
        {"t0_ms": 0, "t1_ms": 2000, "text": "Thank you."},
        {"t0_ms": 600_000, "t1_ms": 602_000, "text": "Thank you."},
    ])
    check("identical phrasing far apart in time is NOT deduped",
          len(transcription._merge_windows([(0, d)])["transcript"]) == 2)

    # ── 4. Q&A seam dedup survives sanitized rewording ──
    qa_a = {**_win([]), "qa_pairs": [{"asker": "Peter Verdult", "asker_firm": "BNP",
                                      "question": "Could you talk about Cosentyx volume dynamics?",
                                      "answerer": "Vas", "answer": "Stable gross-to-nets.", "t0_ms": 280_000}]}
    qa_b = {**_win([]), "qa_pairs": [{"asker": "Peter Verdult", "asker_firm": "BNP",
                                      # same exchange, sanitized differently by the other window
                                      "question": "Can you discuss Cosentyx volume dynamics?",
                                      "answerer": "Vas", "answer": "Stable gross to nets.", "t0_ms": 10_000}]}
    m3 = transcription._merge_windows([(0, qa_a), (270_000, qa_b)])
    check("same Q&A pair from two windows is deduped even when reworded",
          len(m3["qa_pairs"]) == 1, f"{len(m3['qa_pairs'])} pairs")

    # ── 5. Prompt policy: verbatim transcript vs sanitized Q&A ──
    p = transcription._GEMINI_PROMPT
    check("prompt demands a VERBATIM transcript", "VERBATIM" in p.upper())
    check("prompt tells the model to KEEP fillers in the transcript",
          "filler" in p.lower() and ("do not clean" in p.lower() or "not clean it up" in p.lower()))
    check("prompt no longer contains the blanket rewrite licence",
          "correct obvious mis-hearings" not in p.lower())
    check("prompt carries the Q&A sanitization clause", transcription.QA_SANITIZATION in p)
    check("sanitization is scoped to qa_pairs, not the transcript",
          "qa_pairs ONLY" in transcription.QA_SANITIZATION)
    check("verbatim_quote is protected from sanitization", "verbatim_quote" in p)
    check("never-invent guardrail retained", "never invent" in p.lower())

    # ── 6. The same clause reaches the regen path (s4_qa), so regen doesn't restyle ──
    import inspect
    src = inspect.getsource(structuring.s4_qa)
    check("s4_qa imports the SHARED sanitization clause (regen stays consistent)",
          "QA_SANITIZATION" in src)

    # ── 7. Vocabulary still prefixes the full prompt on every window ──
    vp = transcription.prompt_with_vocab("KISQALI / PIQRAY")
    check("vocab prompt still contains the verbatim policy", "VERBATIM" in vp.upper())
    check("vocab terms injected", "KISQALI" in vp and "PIQRAY" in vp)
    check("empty vocab falls back to the base prompt", transcription.prompt_with_vocab("") == "")

    print()
    if FAILURES:
        print(f"RESULT: FAIL ({len(FAILURES)} failing): {', '.join(FAILURES)}")
        return 1
    print("RESULT: PASS — seam dedup survives timestamp drift and rewording without dropping "
          "distinct speech, and the verbatim-transcript / sanitized-Q&A policy is intact on "
          "both the Gemini and regen paths.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
