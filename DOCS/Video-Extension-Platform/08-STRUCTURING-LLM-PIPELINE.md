# 08 — Structuring Pipeline (post-call LLM stages)

> **PRIMARY PATH NOTE (2026-07-06):** when the ASR engine is **Gemini** (the default — 07 §0),
> transcription **and** structuring happen together in Gemini's one multimodal call: it returns
> `sections / qa_pairs / metrics / highlights / speakers / slide_alignment` directly into the
> `live_artifacts` shape. In that mode the stages below are **NOT run in sequence** — they exist as
> (a) the pipeline for the **local-Whisper fallback** engine (no structuring built in), and (b)
> per-stage **Regenerate** operations the review screen can invoke to re-do one field with a
> different model/prompt. The exec-summary stage (S7) is the one worth always running separately
> for tone control regardless of engine. Read the rest of this doc as "the stage library"; Gemini
> executes their combined intent in one shot.

Input: `source='final'` transcript segments + slides + markers. Output: a populated
`live_artifacts` row. Runs inside `process_event` on queue `live`; every stage is independently
re-runnable (`POST /live/events/{id}/process?step=…` drives the review screen's Regenerate).

## 1. Stage graph

```
final transcript ─┬─ S1 sectioning (markers-first, LLM fallback)
                  ├─ S2 cleanup (light punctuation/casing repair on quoted spans only)
                  ├─ S3 speaker attribution  ──────────────┐
                  ├─ S4 Q&A pairing (needs S1+S3) ─────────┤
                  ├─ S5 metrics & guidance extraction ─────┼─► S8 assemble artifact md
                  ├─ S6 indication highlights (per feed)───┤      + live_artifacts row
                  ├─ S7 exec summary (needs S4+S5) ────────┘
                  └─ S9 slide alignment (no LLM — timestamps)
```

## 2. Model routing — AUTHORITATIVELY in [17-MODEL-PROVIDER-SWITCHING.md](17-MODEL-PROVIDER-SWITCHING.md) §3

> Model routing is now specified in 17 §3 (two switchable text profiles + the UI to change them).
> Summary: the bulk stages use the **`event_structuring`** profile (default `deepseek:deepseek-chat`);
> **S7 exec-summary uses its OWN switchable profile `event_exec_summary`** (default the
> cost-conscious `gemini:gemini-2.5-flash`, one-click switchable to `anthropic:claude-haiku-4-5`/
> `claude-opus-4-8` for tone). Both reuse `ai_model_configs` + `AiModelsSettings.tsx` (17 §3.2).
> Profiles are lazy-created on first PUT. This table is the per-stage default guide; 17 §3 wins on
> profile names/defaults.

| Stage | Effort | Default route | Rationale |
|---|---|---|---|
| S1, S3, S4, S5, S6 | bulk, JSON out | `event_structuring` → **DeepSeek `deepseek-chat`** — fallback `ollama:gemma3:4b` | high-volume, schema-shaped; ≈ $0.02–0.05 per call. Runs on the local-Whisper path; on the Gemini primary path these are produced by Gemini's one structured call (17 §5). |
| S2 | mechanical | `ollama:gemma3:4b` or skipped (final whisper is already well-punctuated) | free |
| S7 exec summary + so-what | quality-critical | `event_exec_summary` → default **`gemini:gemini-2.5-flash`** (cheap; Q6), switchable to **Anthropic `claude-haiku-4-5`**/`claude-opus-4-8` in the UI | this text becomes the feed summary + seeds the client .docx; ALWAYS run separately (both paths) for tone control |

Cost per 1-hour call at defaults: transcript ≈ 13k tokens; total across stages ≈ 60–100k in /
15–25k out → **≈ $0.03–0.06 (DeepSeek)**; + S7 on Haiku 4.5 ≈ $0.05, on Opus 4.8 ≈ $0.35.
(`anthropic` SDK is already pinned in `pharma_ci/requirements.txt:52`; calls bill API credits —
memory `llm-subscription-vs-api-and-model-split`.)

Mechanics reuse `app/llm.py` provider plumbing (JSON-mode where supported; regex-extract fallback
for DeepSeek reasoner — existing behavior). New module `pharma_ci/app/live/structuring.py` holds
the prompts; **long-input caveat:** `_MAX_BODY_CHARS`-style truncation must NOT apply here — these
stages pass explicit windows (§4), not the whole transcript blob.

## 3. Stage specs & prompt drafts

Prompts live as versioned templates in `pharma_ci/app/live/prompts/*.md` (frontmatter id+version,
mirroring `TEMPLATES/` conventions). Drafts below are the v1 starting points.

### S1 — Sectioning
Markers first: a `qa_start` marker splits prepared/Q&A deterministically. LLM pass only refines
sub-sections and detects the operator preamble. Window: full transcript in 12k-token slices with
1k overlap.
```
system: You segment earnings-call transcripts. Return JSON:
{"sections":[{"title": str, "kind": "operator|prepared|qa", "start_idx": int, "end_idx": int}]}
Rules: segment boundaries only at segment indexes given; prepared remarks are usually
CEO strategy → CFO financials; everything after the operator invites questions is kind=qa.
user: <numbered final segments [idx] text …>  KNOWN: qa_start at idx≈{marker_idx or "unknown"}
```

### S3 — Speaker attribution
```
system: Label speakers in this call transcript. Cast hints: {company} executives (CEO/CFO/IR)
and sell-side analysts announced by the operator ("from {Firm}"). Return JSON:
{"assignments":[{"start_idx":int,"end_idx":int,"speaker":str,"role":"exec|analyst|operator",
"org":str|null}], "speakers":[{"name":str,"role":str,"org":str|null}]}
Never invent names — use "Unidentified" when the operator did not announce one.
```
Applied back onto `live_transcript_segments.speaker`.

### S4 — Q&A pairing (the flagship output)
Input: qa-section segments with speakers. Sliced per question block (operator cue → next cue).
```
system: Extract structured Q&A from an earnings-call Q&A session. Return JSON:
{"qa_pairs":[{"asker":str,"asker_firm":str|null,
  "question":str,        // faithful condensation, ≤60 words, keep all specifics
  "answerer":str,"answer":str,   // condensation ≤120 words, keep every number & named asset
  "verbatim_quote":str|null,     // the single most quotable sentence of the answer
  "idx":int,"topics":[str],"assets":[str],"t0_ms":int}]}   // t0_ms = ms offset (17 §6 canonical); idx = 0..N order
Do not merge distinct questions from one analyst; preserve order; no commentary.
```

### S5 — Metrics & guidance
```
system: Extract financial/pipeline facts stated in this transcript window. JSON:
{"metrics":[{"label":str,"value":str,"period":str|null,"comparison":str|null,
 "kind":"revenue|guidance|margin|pipeline_milestone|regulatory|other",
 "quote":str,"t_ms":int}]}   // t_ms = ms offset from session start (17 §6 canonical)
Only facts explicitly stated. Keep units/currency exactly as spoken.
```

### S6 — Indication highlights (one pass per event feed_key)
Grounds the artifact in what the CI feed cares about. The prompt is assembled with the feed's
asset/keyword vocabulary from the existing config plane (same source the keyword gate uses):
```
system: You are screening an earnings call for intelligence relevant to {feed_label}
({feed_key}). Relevant assets/terms: {asset_list}. Return JSON:
{"highlights":[{"feed_key":str,"text":str,"why":str,"asset":str|null,"t_ms":int,"weight":1-5}]}   // t_ms canonical (17 §6)
Only include items with a concrete tie to the indication. Empty list is a valid answer.
```

### S7 — Executive summary & so-what
```
system: Write the analyst-ready summary of this earnings call for a pharma CI audience
tracking {feed_labels}. Inputs: metrics JSON, qa_pairs JSON, highlights JSON.
Output JSON: {"headline": str (≤18 words, specific),
 "exec_summary": str (120–180 words, lead with the single most consequential fact),
 "so_what": str (2–3 sentences: competitive implications for {feed_labels})}
Tone: dry, factual, numbers-forward. No hype words.
```
(headline/summary/so_what feed straight into the shipped article + enrichment overrides — 09 §5.)

### S9 — Slide alignment (pure code)
Each visible slide gets `t0 = its ts_ms`, `t1 = next slide's ts_ms`; sections then reference
`slide_ids` whose interval overlaps. Gives the review UI "slides for this section" and the
artifact md inline image placement.

### S8 — Assembly (pure code)
```
# {headline}
**{company} — {event_type label} — {local datetime}** · Captured live by CI Scientists Live

## Executive summary
{exec_summary}   ## So what   {so_what}

## Key metrics        (table from S5)
## Prepared remarks   (S1 sections, each: title, condensed body, [Slide n] refs)
## Q&A                (S4 pairs: **Q — {asker}, {firm}:** … **A — {answerer}:** …)
## Indication watch   (S6 per feed)
## Speakers           (S3)
*Full transcript and {n} slides attached.*
```
`full_md` = this document (the shipped `cleaned_text`); the full transcript itself ships in a
trailing section capped to keep the article readable, with the complete version always available
via the artifact endpoint. **Ordering rule:** summary/metrics/Q&A must appear inside the first
16,000 chars — the alert-template runner truncates there (`app/llm.py:42,517`).

## 4. Long-input handling

1-hour transcript ≈ 13k tokens — fits single-window for every route above (DeepSeek 64k+,
Haiku/Opus ≥200k). 2-hour congress sessions ≈ 30k tokens: S1/S3 run in overlapping slices with a
deterministic merge (highest-confidence assignment wins at overlaps); S4 is per-question-block by
construction; S7 consumes stage outputs, not raw transcript — so nothing ever needs a
map-reduce summary of summaries.

## 5. Determinism, caching, audit

- Every stage records `{model, prompt_version, tokens, ms}` into `live_artifacts.llm_meta`
  (pattern: `article_ai_analysis.model_version/prompt_version`).
- Stage outputs are pure functions of (transcript version, prompt version, model) — reruns
  overwrite only their own artifact fields; analyst edits are stored on the artifact row and a
  rerun of a stage warns before clobbering an edited field (review UI diff prompt).
- JSON validation with pydantic schemas; one retry with "return only valid JSON" repair, then the
  stage fails visibly in the processing screen (never silent partial data).

## 6. Relationship to existing enrichment

The shipped article still goes through `enrich_article` (09-ship §5) — but with
`analysis_overrides` from the artifact (headline, summary, event_type, companies, so_what).
S6/S7 make our first-party analysis better than what the generic collation prompt would produce
from the same text; the generic pipeline remains the safety net for fields we don't override
(entities, priority reasoning).
