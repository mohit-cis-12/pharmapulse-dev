"""CI Scientists Live — post-call structuring stages S1-S9 (DOCS 08).

Runs over the FINAL transcript segments to produce the ``live_artifacts`` payload
(the 17 §6 shape). On the local-Whisper path all stages run; on the Gemini path
Gemini's one structured call already produced sections/qa_pairs/metrics/… so only
S7 (exec-summary, for tone) + S8 (assemble) + S9 (slide alignment) run.

Bulk stages use the switchable ``event_structuring`` text profile; the exec summary
uses its own switchable ``event_exec_summary`` profile (17 §3). ``classify_json``
returns ``{}`` on any failure, so every stage degrades to an empty result rather
than raising — the artifact is always assemblable.
"""
from __future__ import annotations

import logging

from app.llm import classify_json

logger = logging.getLogger(__name__)

_STRUCT = "event_structuring"
_EXEC = "event_exec_summary"
_MAX = 8192

# ASR-hygiene clause (Meetily-study steal, 2026-07-07): live transcripts carry
# speech-recognition errors, and this is a pharma-CI corpus where a garbled brand
# name or dose is worse than useless. Appended to the extraction-stage prompts so
# the LLM repairs mis-heard domain terms instead of faithfully copying them.
_ASR_HYGIENE = (
    " The source is an automatic transcript that MAY contain speech-recognition errors: "
    "silently correct mis-heard pharmaceutical brand names, drug INN/generic names, mechanisms "
    "of action, trial names/acronyms, gene/target symbols and regulatory terms to their intended "
    "form, but NEVER invent facts, numbers, or names that were not spoken."
)

_EVENT_TYPE_LABEL = {
    "earnings_call": "Earnings Call", "investor_conference": "Investor Conference",
    "medical_congress": "Medical Congress", "kol_webinar": "KOL Webinar",
    "rd_day": "R&D Day", "other": "Event",
}


def _numbered(segments: list[dict]) -> list[dict]:
    """Ensure segments have a monotonic idx + ms timestamps."""
    out = []
    for i, s in enumerate(sorted(segments, key=lambda x: x.get("t0_ms", 0))):
        out.append({"idx": i, "t0_ms": int(s.get("t0_ms", 0)), "t1_ms": int(s.get("t1_ms", 0)),
                    "text": s.get("text", ""), "speaker": s.get("speaker")})
    return out


def _block(segments: list[dict], max_chars: int = 48000) -> str:
    lines, n = [], 0
    for s in segments:
        line = f"[{s['idx']}] {s['text']}"
        if n + len(line) > max_chars:
            break
        lines.append(line)
        n += len(line) + 1
    return "\n".join(lines)


# ── coercion to the §6 schema (fills every key with a default) ───────────────
def _str(v) -> str:
    return "" if v is None else str(v)


def _coerce_qa(raw: dict, idx: int) -> dict:
    return {"idx": int(raw.get("idx", idx)), "asker": _str(raw.get("asker")),
            "asker_firm": raw.get("asker_firm"), "question": _str(raw.get("question")),
            "answerer": _str(raw.get("answerer")), "answer": _str(raw.get("answer")),
            "verbatim_quote": raw.get("verbatim_quote"),
            "topics": list(raw.get("topics") or []), "assets": list(raw.get("assets") or []),
            "t0_ms": int(raw.get("t0_ms", 0) or 0)}


def _coerce_metric(raw: dict) -> dict:
    return {"label": _str(raw.get("label")), "value": _str(raw.get("value")),
            "period": raw.get("period"), "comparison": raw.get("comparison"),
            "kind": raw.get("kind") or "other", "quote": _str(raw.get("quote")),
            "t_ms": int(raw.get("t_ms", 0) or 0)}


def _coerce_highlight(raw: dict, feed_key: str) -> dict:
    return {"feed_key": raw.get("feed_key") or feed_key, "text": _str(raw.get("text")),
            "why": _str(raw.get("why")), "asset": raw.get("asset"),
            "t_ms": int(raw.get("t_ms", 0) or 0), "weight": int(raw.get("weight", 1) or 1)}


def _coerce_section(raw: dict, i: int) -> dict:
    return {"id": _str(raw.get("id") or f"s{i}"), "title": _str(raw.get("title")),
            "kind": raw.get("kind") or "prepared", "t0_ms": int(raw.get("t0_ms", 0) or 0),
            "t1_ms": int(raw.get("t1_ms", 0) or 0), "body_md": _str(raw.get("body_md")),
            "slide_ids": list(raw.get("slide_ids") or [])}


def _coerce_speaker(raw: dict) -> dict:
    return {"name": _str(raw.get("name")), "role": raw.get("role") or "exec", "org": raw.get("org")}


# ── stages ───────────────────────────────────────────────────────────────────
def s1_sections(segments: list[dict], marker_idx: int | None = None) -> list[dict]:
    out = classify_json(
        "You segment earnings-call transcripts. Return JSON {\"sections\":[{\"id\":str,\"title\":str,"
        "\"kind\":\"operator|prepared|qa\",\"t0_ms\":int,\"t1_ms\":int,\"body_md\":str}]}. "
        "Prepared remarks are usually CEO strategy then CFO financials; everything after the operator "
        "invites questions is kind=qa.",
        f"Segments (idx,text):\n{_block(segments)}\nKNOWN qa_start near idx={marker_idx}",
        profile=_STRUCT, max_tokens=_MAX,
    )
    return [_coerce_section(s, i) for i, s in enumerate(out.get("sections") or [])]


def s3_speakers(segments: list[dict], company: str | None) -> list[dict]:
    out = classify_json(
        "Label the speakers in this call. Return JSON {\"speakers\":[{\"name\":str,"
        "\"role\":\"exec|analyst|operator\",\"org\":str|null}]}. Never invent names — use "
        "\"Unidentified\" when the operator did not announce one.",
        f"Company: {company}\nSegments:\n{_block(segments)}",
        profile=_STRUCT, max_tokens=_MAX,
    )
    return [_coerce_speaker(s) for s in out.get("speakers") or []]


def s4_qa(segments: list[dict]) -> list[dict]:
    # QA_SANITIZATION is shared with the Gemini one-call prompt (app/live/transcription.py).
    # On a normal Gemini event this function never runs — Gemini authors the Q&A itself —
    # but it IS what the "Regenerate → qa" button calls. Using the same clause in both is
    # what stops a regen from silently rewriting Q&A the analyst already reviewed.
    from app.live.transcription import QA_SANITIZATION
    out = classify_json(
        "Extract structured Q&A from an earnings-call Q&A session. Return JSON {\"qa_pairs\":[{"
        "\"asker\":str,\"asker_firm\":str|null,\"question\":str,\"answerer\":str,\"answer\":str,"
        "\"verbatim_quote\":str|null,\"topics\":[str],\"assets\":[str],\"t0_ms\":int}]}. "
        "Keep every number & named asset; do not merge distinct questions; preserve order. "
        "verbatim_quote must be an EXACT substring of the source text — never sanitize it. "
        + QA_SANITIZATION + _ASR_HYGIENE,
        f"Q&A segments:\n{_block(segments)}",
        profile=_STRUCT, max_tokens=_MAX,
    )
    return [_coerce_qa(q, i) for i, q in enumerate(out.get("qa_pairs") or [])]


def s5_metrics(segments: list[dict]) -> list[dict]:
    out = classify_json(
        "Extract financial/pipeline facts stated in this transcript. Return JSON {\"metrics\":[{"
        "\"label\":str,\"value\":str,\"period\":str|null,\"comparison\":str|null,"
        "\"kind\":\"revenue|guidance|margin|pipeline_milestone|regulatory|other\",\"quote\":str,\"t_ms\":int}]}. "
        "Only facts explicitly stated. Keep units/currency exactly as spoken." + _ASR_HYGIENE,
        f"Transcript:\n{_block(segments)}",
        profile=_STRUCT, max_tokens=_MAX,
    )
    return [_coerce_metric(m) for m in out.get("metrics") or []]


def s6_highlights(segments: list[dict], feed_key: str, feed_label: str, asset_list: str = "") -> list[dict]:
    out = classify_json(
        f"You are screening a call for intelligence relevant to {feed_label} ({feed_key}). "
        f"Relevant assets/terms: {asset_list or feed_key}. Return JSON {{\"highlights\":[{{\"feed_key\":str,"
        "\"text\":str,\"why\":str,\"asset\":str|null,\"t_ms\":int,\"weight\":1}]}. "
        "Only items with a concrete tie to the indication. Empty list is valid.",
        f"Transcript:\n{_block(segments)}",
        profile=_STRUCT, max_tokens=_MAX,
    )
    return [_coerce_highlight(h, feed_key) for h in out.get("highlights") or []]


def s7_exec_summary(metrics: list[dict], qa_pairs: list[dict], highlights: list[dict], feed_labels: str) -> dict:
    out = classify_json(
        f"Write the analyst-ready summary of this earnings call for a pharma CI audience tracking "
        f"{feed_labels}. Output JSON {{\"headline\":str,\"exec_summary\":str,\"so_what\":str}}. "
        "headline ≤18 words; exec_summary 120-180 words, lead with the most consequential fact; "
        "so_what = 2-3 sentences of competitive implications. Dry, factual, numbers-forward.",
        f"metrics={metrics}\nqa_pairs={qa_pairs}\nhighlights={highlights}",
        profile=_EXEC, max_tokens=2048,
    )
    return {"headline": _str(out.get("headline")), "exec_summary": _str(out.get("exec_summary")),
            "so_what": _str(out.get("so_what"))}


def s9_slide_alignment(sections: list[dict], slides: list[dict]) -> list[dict]:
    """Pure: each visible slide gets [t0=ts_ms, t1=next slide ts]; sections reference
    the slide_ids whose interval overlaps. Returns sections with slide_ids filled."""
    if not slides:
        return sections
    ordered = sorted(slides, key=lambda s: s.get("ts_ms", 0))
    spans = []
    for i, sl in enumerate(ordered):
        t0 = sl.get("ts_ms", 0)
        t1 = ordered[i + 1].get("ts_ms", 0) if i + 1 < len(ordered) else 10**12
        spans.append((t0, t1, str(sl.get("id"))))
    for sec in sections:
        s0, s1 = sec.get("t0_ms", 0), sec.get("t1_ms", 0) or 10**12
        sec["slide_ids"] = [sid for (t0, t1, sid) in spans if t0 < s1 and t1 > s0]
    return sections


def s8_assemble(event: dict, exec_obj: dict, metrics: list[dict], sections: list[dict],
                qa_pairs: list[dict], highlights: list[dict], speakers: list[dict]) -> str:
    label = _EVENT_TYPE_LABEL.get(event.get("event_type"), "Event")
    head = exec_obj.get("headline") or event.get("title") or "Live event capture"
    md = [f"# {head}",
          f"**{event.get('company') or ''} — {label} — {event.get('when') or ''}** · Captured live by CI Scientists Live",
          "", "## Executive summary", exec_obj.get("exec_summary") or "",
          "", "## So what", exec_obj.get("so_what") or ""]
    if metrics:
        md += ["", "## Key metrics", "| Metric | Value | Period |", "|---|---|---|"]
        md += [f"| {m['label']} | {m['value']} | {m.get('period') or ''} |" for m in metrics[:20]]
    if sections:
        md += ["", "## Prepared remarks"]
        for s in sections:
            if s["kind"] != "qa":
                md += [f"### {s['title']}", s.get("body_md") or ""]
    if qa_pairs:
        md += ["", "## Q&A"]
        for q in qa_pairs:
            firm = f", {q['asker_firm']}" if q.get("asker_firm") else ""
            md += [f"**Q — {q['asker']}{firm}:** {q['question']}", f"**A — {q['answerer']}:** {q['answer']}", ""]
    if highlights:
        md += ["", "## Indication watch"]
        md += [f"- **{h['feed_key']}**: {h['text']} — {h['why']}" for h in highlights]
    if speakers:
        md += ["", "## Speakers", ", ".join(f"{s['name']} ({s['role']})" for s in speakers)]
    return "\n".join(md).strip()


def run_structuring(
    segments: list[dict], *, event: dict, feed_keys: list[str],
    feed_labels: str = "", slides: list[dict] | None = None, marker_idx: int | None = None,
) -> dict:
    """Full S1-S9 over final segments → the live_artifacts payload (§6 shape)."""
    numbered = _numbered(segments)
    sections = s1_sections(numbered, marker_idx)
    speakers = s3_speakers(numbered, event.get("company"))
    qa_pairs = s4_qa(numbered)
    metrics = s5_metrics(numbered)
    highlights: list[dict] = []
    labels = feed_labels or ", ".join(feed_keys)
    for fk in feed_keys:
        highlights += s6_highlights(numbered, fk, labels)
    exec_obj = s7_exec_summary(metrics, qa_pairs, highlights, labels)
    sections = s9_slide_alignment(sections, slides or [])
    full_md = s8_assemble(event, exec_obj, metrics, sections, qa_pairs, highlights, speakers)
    return {
        "sections": sections, "qa_pairs": qa_pairs, "metrics": metrics, "highlights": highlights,
        "speakers": speakers, "exec_summary": exec_obj["exec_summary"], "full_md": full_md,
        "headline": exec_obj["headline"], "so_what": exec_obj["so_what"],
    }


def reconcile_speakers(structured: dict) -> dict:
    """Unify speaker labels across windows so one voice → one canonical name.

    Each Gemini window is transcribed independently and labels speakers on its own, so
    the same person surfaces as several labels — observed on a real call: the CEO as
    ``Exec`` / ``exec`` / ``Vas`` / ``Vass`` / ``Vas Narasimhan`` / ``Speaker 1`` (329
    segments, 6 labels), and pure case-dupes like ``operator``/``Operator``. Two steps:

      1. Fold pure case/whitespace variants (free, deterministic), preferring the
         fullest form as the display.
      2. One cheap LLM call maps the remaining distinct labels → canonical names, seeded
         with the call's own ``speakers[]`` roster.

    Best-effort: the case-fold always applies even if the LLM step returns nothing, and
    this never raises (a bad reconciliation must not lose the transcript). This is
    alias-unification, NOT voice diarisation — it stops one person appearing under many
    names but cannot re-attribute a turn Gemini assigned to the wrong person.
    """
    if not isinstance(structured, dict):
        return structured
    transcript = structured.get("transcript") or []
    qa = structured.get("qa_pairs") or []
    roster = structured.get("speakers") or []

    def _fkey(v) -> str:
        return " ".join((v or "").split()).lower()

    # Step 1 — case/whitespace fold over EVERY occurrence. Keyed by the normalised
    # lowercase form so lookup later is case-insensitive; the value is the best display
    # form (longer wins; on a tie the capitalised one, so "Exec" beats "exec" and
    # "Operator" beats "operator"). NOTE: collecting only the FIRST-seen variant here was
    # a real bug — the map then had no entry for "exec"/"Operator" and _final returned
    # them unchanged, so the case-fold silently did nothing.
    fold: dict[str, str] = {}

    def _fold(v) -> None:
        n = " ".join((v or "").split())
        if not n:
            return
        k = n.lower()
        cur = fold.get(k)
        if (cur is None or len(n) > len(cur)
                or (len(n) == len(cur) and n[:1].isupper() and not cur[:1].isupper())):
            fold[k] = n

    for s in transcript:
        _fold(s.get("speaker"))
    for q in qa:
        _fold(q.get("asker"))
        _fold(q.get("answerer"))
    for r in roster:
        _fold(r.get("name"))
    if not fold:
        return structured

    # Step 2 — LLM alias unification over the folded set.
    folded = sorted(set(fold.values()))
    roster_txt = "; ".join(
        f"{r.get('name')} ({r.get('role') or 'exec'}{', ' + r['org'] if r.get('org') else ''})"
        for r in roster if (r.get("name") or "").strip()
    )
    llm_map: dict[str, str] = {}
    if len(folded) > 1:
        out = classify_json(
            "You unify speaker labels from an earnings-call transcript that was "
            "transcribed in independent chunks, so ONE person may appear under several "
            "labels — a first name, a full name, a title like \"Exec\", or \"Speaker 1\". "
            "Return JSON {\"map\":{<label>:<canonical name>}} mapping EVERY input label to "
            "one canonical name. Labels for the SAME person MUST map to the identical "
            "name. Choose the MOST COMPLETE form as that canonical name — a full "
            "\"First Last\" beats a bare first name, a nickname, an initial or a title "
            "(so prefer \"Vas Narasimhan\" over \"Vas\", \"Vass\" or \"Exec\"). Prefer a "
            "real full name from the roster when a label clearly matches one; keep the "
            "operator as \"Operator\"; map a generic analyst label with no name to "
            "\"Analyst\". Never invent a name not implied by the labels or roster, and "
            "never merge two clearly different people.",
            f"Roster: {roster_txt or '(none)'}\nLabels: {folded}",
            profile=_STRUCT, max_tokens=2048,
        )
        raw_map = out.get("map") if isinstance(out, dict) else None
        if isinstance(raw_map, dict):
            llm_map = {str(k): str(v).strip() for k, v in raw_map.items() if str(v).strip()}

    # Case-insensitive view of the LLM map — the model echoes labels back with its own
    # casing ("Operator" for an input "operator"), which a literal lookup would miss.
    llm_ci = {k.strip().lower(): v for k, v in llm_map.items() if k.strip()}

    def _final(raw: str) -> str:
        k = _fkey(raw)
        display = fold.get(k) or " ".join((raw or "").split())
        return llm_ci.get(_fkey(display)) or llm_ci.get(k) or display

    for s in transcript:
        if (s.get("speaker") or "").strip():
            s["speaker"] = _final(s["speaker"])
    for q in qa:
        if (q.get("asker") or "").strip():
            q["asker"] = _final(q["asker"])
        if (q.get("answerer") or "").strip():
            q["answerer"] = _final(q["answerer"])
    if roster:
        seen_r: set[str] = set()
        new_r: list[dict] = []
        for r in roster:
            nm = _final(r.get("name") or "")
            if nm and nm.lower() not in seen_r:
                seen_r.add(nm.lower())
                new_r.append({**r, "name": nm})
        structured["speakers"] = new_r
    return structured


def coerce_gemini_structured(structured: dict, feed_keys: list[str]) -> dict:
    """Map Gemini's one-call structured output into the §6 live_artifacts shape,
    coercing every field (so both engines produce identical shapes)."""
    return {
        "sections": [_coerce_section(s, i) for i, s in enumerate(structured.get("sections") or [])],
        "qa_pairs": [_coerce_qa(q, i) for i, q in enumerate(structured.get("qa_pairs") or [])],
        "metrics": [_coerce_metric(m) for m in structured.get("metrics") or []],
        "highlights": [_coerce_highlight(h, feed_keys[0] if feed_keys else "") for h in structured.get("highlights") or []],
        "speakers": [_coerce_speaker(s) for s in structured.get("speakers") or []],
        "exec_summary": _str(structured.get("exec_summary")),
    }
