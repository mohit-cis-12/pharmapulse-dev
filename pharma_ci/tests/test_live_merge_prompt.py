"""Assembly-layer + prompt-policy guards for CI Scientists Live.

Covers the defects a real ~48-min capture surfaced AFTER coverage was solid — the raw
ASR was strong but the transcript shipped duplicated passages, one speaker under six
labels, and clusters of segments collapsed onto a single timestamp:

1. **Timestamp collapse (`_normalize_window_ts`).** Gemini often returns a whole window's
   segments stamped at ONE value (13-15 zero-width segments at 32:00 / 36:30). The fix
   must return strictly-increasing, distinct, non-zero-width timestamps regardless — the
   segment ORDER is reliable, the numbers are not.
2. **Duplication.** With `live_gemini_overlap_s=0` the windows no longer double-cover any
   audio, so the primary duplication source is gone; `_merge_windows` keeps only a
   conservative exact-text backstop that must still drop a true consecutive duplicate
   without dropping genuinely distinct or far-apart-repeated speech.
3. **Speaker unification (`reconcile_speakers`).** One voice must resolve to one name —
   case/space dupes fold deterministically; the LLM step maps the rest.
4. **Prompt policy.** Transcript VERBATIM, Q&A SANITIZED (opposite instructions, one
   prompt).

    docker compose ... run --rm --no-deps api python tests/test_live_merge_prompt.py
"""
from __future__ import annotations

import sys

from app.config import settings
from app.live import structuring, transcription

FAILURES: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


def _win(segs):
    return {"transcript": segs, "sections": [], "qa_pairs": [], "metrics": [],
            "highlights": [], "speakers": [], "exec_summary": ""}


def _merge(parts, window_ms: int):
    """``_merge_windows`` reads ``settings.live_gemini_window_s`` internally, while the
    fixtures below hand ``_normalize_window_ts`` an explicit ``WIN``. Pin the setting to
    the same value so these assembly assertions test DEDUP SEMANTICS rather than the
    production window size — otherwise changing that setting silently rewrites what the
    fixtures mean. (Concretely: a fixture stamped at 100s is in-window for a 300s window
    but >1.3x past a 60s one, so _normalize_window_ts correctly discards the raw numbers
    and redistributes by order, destroying the sub-second proximity the dedup backstop
    keys on.) The production window value is asserted by test_live_duration.py."""
    prev = settings.live_gemini_window_s
    settings.live_gemini_window_s = window_ms // 1000
    try:
        return transcription._merge_windows(parts)
    finally:
        settings.live_gemini_window_s = prev


def main() -> int:
    WIN = 300_000

    # ── 1. THE COLLAPSE FIX: a fully-collapsed window → distinct, monotonic, sane ──
    collapsed = [{"t0_ms": 0, "t1_ms": 0, "text": f"sentence {i}"} for i in range(15)]
    norm = transcription._normalize_window_ts(collapsed, WIN)
    t0s = [s["t0_ms"] for s in norm]
    check("collapsed window → 15 DISTINCT t0_ms (was all 0)", len(set(t0s)) == 15,
          f"{len(set(t0s))} distinct")
    check("collapsed window → strictly increasing t0_ms",
          all(t0s[i] > t0s[i - 1] for i in range(1, len(t0s))))
    check("collapsed window → every t1_ms > t0_ms (no zero-width)",
          all(s["t1_ms"] > s["t0_ms"] for s in norm))
    check("collapsed window → all timestamps stay inside the window",
          all(0 <= s["t0_ms"] <= WIN and s["t1_ms"] <= WIN for s in norm))
    check("collapsed window → segment order and text preserved",
          [s["text"] for s in norm] == [f"sentence {i}" for i in range(15)])

    # ── 2. Healthy timestamps are preserved (real timing kept, still monotonic) ──
    healthy = [{"t0_ms": t, "t1_ms": t + 2000, "text": f"s{t}"}
               for t in (0, 40_000, 95_000, 150_000, 210_000, 275_000)]
    hn = transcription._normalize_window_ts(healthy, WIN)
    check("healthy window keeps its spread timestamps",
          [s["t0_ms"] for s in hn] == [0, 40_000, 95_000, 150_000, 210_000, 275_000],
          str([s["t0_ms"] for s in hn]))

    # ── 3. Seconds-mislabelled-as-ms is rescaled, not collapsed ──
    secs = [{"t0_ms": v, "t1_ms": v + 2, "text": f"x{v}"} for v in (0, 60, 120, 180, 240, 290)]
    sn = transcription._normalize_window_ts(secs, WIN)
    st0 = [s["t0_ms"] for s in sn]
    check("seconds-scale window rescaled to spread ms (not squashed into 0.3s)",
          max(st0) - min(st0) > 100_000 and len(set(st0)) == 6, str(st0))

    # ── 3b. Timestamps extrapolated PAST the window end must not pile on the ceiling ──
    # Gemini often runs a window's stamps past its end. Clamping them to window_ms tied
    # every overflow segment at one timestamp (real regression: 8 tail segments at 2700s).
    over = [{"t0_ms": t, "t1_ms": t + 3000, "text": f"o{t}"}
            for t in (0, 60_000, 140_000, 240_000, 310_000, 340_000, 360_000, 380_000)]
    on = transcription._normalize_window_ts(over, WIN)
    ot0 = [s["t0_ms"] for s in on]
    check("extrapolated-past-window stamps are compressed, not piled on the ceiling",
          len(set(ot0)) == len(ot0) and max(ot0) <= WIN, str(ot0))
    check("extrapolated window stays strictly increasing",
          all(ot0[i] > ot0[i - 1] for i in range(1, len(ot0))))

    # ── 4. Merge backstop: a true consecutive duplicate is dropped ... ──
    dup = _win([
        {"t0_ms": 0, "t1_ms": 5_000, "text": "Kisqali delivered strong growth."},
        {"t0_ms": 100_000, "t1_ms": 105_000, "text": "In the US we saw 21% TRx growth."},
        {"t0_ms": 100_500, "t1_ms": 105_500, "text": "In the US we saw 21% TRx growth."},
    ])
    md = _merge([(0, dup)], WIN)
    check("consecutive exact duplicate (within 4s) is dropped by the backstop",
          len(md["transcript"]) == 2, f"{len(md['transcript'])} segments")

    # ── 5. ... but distinct speech that merely starts alike is KEPT ──
    keep = _win([
        {"t0_ms": 0, "t1_ms": 4_000, "text": "Thank you. Next question from Peter at BNP."},
        {"t0_ms": 30_000, "t1_ms": 34_000, "text": "Thank you. Next question from Sachin at BofA."},
    ])
    check("distinct segments sharing a long prefix are both kept",
          len(_merge([(0, keep)], WIN)["transcript"]) == 2)

    # ── 6. Far-apart identical phrasing is kept (real repetition, not a duplicate) ──
    far = _win([
        {"t0_ms": 0, "t1_ms": 2_000, "text": "Thank you."},
        {"t0_ms": 250_000, "t1_ms": 252_000, "text": "Thank you."},
    ])
    check("identical phrasing far apart in time is NOT deduped",
          len(_merge([(0, far)], WIN)["transcript"]) == 2)

    # ── 6b. The backstop must also hold at the CONFIGURED PRODUCTION window ──
    # The checks above pin WIN so they test dedup semantics in isolation. This one
    # deliberately does NOT: it rebuilds the same scenario scaled to whatever
    # live_gemini_window_s currently is, so shrinking/growing the production window
    # can never silently disable the backstop. (Missing this is exactly how a 300s-era
    # fixture went unnoticed when the window moved to 60s.)
    prod_ms = max(1, int(settings.live_gemini_window_s) * 1000)
    third = prod_ms // 3
    prod_dup = _win([
        {"t0_ms": 0, "t1_ms": min(2_000, third), "text": "Kisqali delivered strong growth."},
        {"t0_ms": third, "t1_ms": third + 1_000, "text": "In the US we saw 21% TRx growth."},
        {"t0_ms": third + 500, "t1_ms": third + 1_500, "text": "In the US we saw 21% TRx growth."},
    ])
    pd = transcription._merge_windows([(0, prod_dup)])
    check(f"backstop still drops a true duplicate at the PRODUCTION window ({settings.live_gemini_window_s}s)",
          len(pd["transcript"]) == 2, f"{len(pd['transcript'])} segments")

    # ── 7. Speaker reconciliation: LLM map unifies aliases; roster deduped ──
    art = {
        **_win([{"t0_ms": 0, "t1_ms": 1, "text": "a", "speaker": "Vas"},
                {"t0_ms": 1, "t1_ms": 2, "text": "b", "speaker": "Exec"},
                {"t0_ms": 2, "t1_ms": 3, "text": "c", "speaker": "Speaker 1"},
                {"t0_ms": 3, "t1_ms": 4, "text": "d", "speaker": "operator"}]),
        "qa_pairs": [{"asker": "Peter", "answerer": "Vass", "question": "q", "answer": "y", "t0_ms": 0}],
        "speakers": [{"name": "Vas", "role": "exec", "org": "Novartis"},
                     {"name": "Vas Narasimhan", "role": "exec", "org": "Novartis"}],
    }
    _orig = structuring.classify_json
    structuring.classify_json = lambda *a, **k: {"map": {
        "Vas": "Vasant Narasimhan", "Exec": "Vasant Narasimhan", "Speaker 1": "Vasant Narasimhan",
        "Vass": "Vasant Narasimhan", "Vas Narasimhan": "Vasant Narasimhan",
        "Operator": "Operator", "Peter": "Peter Verdult"}}
    try:
        r = structuring.reconcile_speakers(art)
    finally:
        structuring.classify_json = _orig
    spks = {s["speaker"] for s in r["transcript"]}
    check("CEO aliases (Vas/Exec/Speaker 1) collapse to one canonical name",
          spks == {"Vasant Narasimhan", "Operator"}, str(spks))
    check("Q&A answerer alias is unified too", r["qa_pairs"][0]["answerer"] == "Vasant Narasimhan")
    check("roster collapses two CEO rows into one",
          len(r["speakers"]) == 1 and r["speakers"][0]["name"] == "Vasant Narasimhan",
          str([s["name"] for s in r["speakers"]]))

    # ── 8. Reconciliation degrades safely: if the LLM step returns nothing, case-fold ──
    art2 = {**_win([{"t0_ms": 0, "t1_ms": 1, "text": "a", "speaker": "Exec"},
                    {"t0_ms": 1, "t1_ms": 2, "text": "b", "speaker": "exec"},
                    {"t0_ms": 2, "t1_ms": 3, "text": "c", "speaker": "operator"},
                    {"t0_ms": 3, "t1_ms": 4, "text": "d", "speaker": "Operator"}]), "qa_pairs": []}
    structuring.classify_json = lambda *a, **k: {}
    try:
        r2 = structuring.reconcile_speakers(art2)
    finally:
        structuring.classify_json = _orig
    spks2 = {s["speaker"] for s in r2["transcript"]}
    check("pure case-dupes fold even when the LLM step returns nothing",
          spks2 == {"Exec", "Operator"}, str(spks2))

    # ── 9. Prompt policy: verbatim transcript vs sanitized Q&A ──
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

    # ── 10. The same clause reaches the regen path (s4_qa) ──
    import inspect
    check("s4_qa imports the SHARED sanitization clause (regen stays consistent)",
          "QA_SANITIZATION" in inspect.getsource(structuring.s4_qa))

    # ── 11. Vocabulary still prefixes the full prompt on every window ──
    vp = transcription.prompt_with_vocab("KISQALI / PIQRAY")
    check("vocab prompt still contains the verbatim policy", "VERBATIM" in vp.upper())
    check("vocab terms injected", "KISQALI" in vp and "PIQRAY" in vp)
    check("empty vocab falls back to the base prompt", transcription.prompt_with_vocab("") == "")

    print()
    if FAILURES:
        print(f"RESULT: FAIL ({len(FAILURES)} failing): {', '.join(FAILURES)}")
        return 1
    print("RESULT: PASS — timestamps come out distinct+monotonic even when collapsed, the "
          "dedup backstop drops only true duplicates, speaker aliases unify (with a safe "
          "case-fold fallback), and the verbatim/sanitized prompt policy is intact.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
