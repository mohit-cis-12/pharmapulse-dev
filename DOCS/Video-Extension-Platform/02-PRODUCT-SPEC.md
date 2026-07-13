# 02 — Product Spec

## 1. Personas

| Persona | Needs |
|---|---|
| **CI analyst (Dikshant / panelist)** — schedules, captures, edits, ships | Zero fiddling during the live hour; trustworthy capture; fast edit-and-ship afterwards |
| **CI consumer (account lead / client-facing analyst)** | The call appears in the indication feed like any news item, with slides + Q&A readable inline and a client-ready .docx one click away |
| **Admin** | Grant/deny access to the section; watch disk/health; configure ASR + LLM models in AI Settings |

## 2. Event types (v1)

`earnings_call` (default), `investor_conference` (JPM-style fireside/company presentation),
`medical_congress` (ASCO/ESMO/SABCS session — see embargo note §8), `kol_webinar`, `rd_day`,
`other`. Type drives: default materiality weight, structuring prompt variant (Q&A-centric vs
presentation-centric), and the client-output template mapping.

## 3. User journey (happy path)

```
Feed UI ──[🎥 Live Events tab]──▶ Calendar ──[+ New event]──▶ Event form
   title/company/ticker · type · indication(s) (default 1) · date+time+tz · duration · webcast URL · notes
        ──▶ event card (status: scheduled)

Call time ──[Go Live]──▶ Pre-flight ──▶ STUDIO (live) ──[■ End]──▶ Processing ──▶ Review ──[SHIP]──▶ Feed item
```

## 4. User stories & acceptance criteria

### A. Calendar & scheduling
- **A1** As an analyst I create an event with indication(s), local time + timezone, webcast URL.
  ✓ stored tz-aware; shows in month grid AND "upcoming" list; visible only to users who can see
  that indication.
- **A2** I see today's/this-week's events at a glance; a *Go Live* button appears from T-15 min.
  ✓ status chip: scheduled | live | processing | ready | shipped | cancelled.
- **A3** Scheduled events appear on the existing catalyst calendar (`.ics` subscribers see them).
  ✓ upsert into `catalysts` on create/update/cancel (11-scheduling §4).
- **A4** I can edit/cancel; cancel requires confirm; a shipped event cannot be deleted (archive only).

### B. Pre-flight (the 60 seconds before going live)
- **B1** Pick capture source: *browser tab* (preferred; tab audio) or *entire screen* (+ "share
  system audio" checked) — with a live thumbnail preview.
- **B2** Audio level meter must move before the Start button arms (kills the silent-capture
  failure mode). ✓ explicit red banner if 5 s of silence at start.
- **B3** ASR warm-up ping (worker loads model; round-trip test chunk) shows green.
- **B4** Choice: keep full session video? (default OFF; disk warning shows estimated GB).

### C. Live studio
- **C1** Left pane: transcript segments appear ≤ 12 s behind speech; interim text in grey,
  finalized in black; auto-scroll with pause-on-hover; search box.
- **C2** Right pane (**recall reel**): current slide large; filmstrip of all captured slides with
  timestamps; clicking an old slide shows it without stopping capture; ⭐ star marks a slide
  important for the artifact/hero image.
- **C3** Every visual slide change is captured automatically within ~3 s of stabilizing;
  a **📸 Capture now** button exists as manual backstop; near-duplicates are not re-captured.
- **C4** **Mark Q&A** button stamps the prepared-remarks→Q&A boundary (movable later in review).
- **C5** Note field: typing + Enter stores a timestamped analyst note (marker) shown in the
  transcript margin.
- **C6** Status bar: ● REC timer, audio meter, ASR lag indicator, slides-captured count,
  connection health. Any failing signal turns amber/red with a one-line remedy.
- **C7** Resilience: page reload / WS-less poll gap / brief offline ≤ 60 s loses **zero** audio
  (client-side buffer + resumable upload); permission revoked → loud banner + auto-reprompt.
- **C8** **End session** requires confirm; ends recording, closes the session, auto-starts
  processing.

### D. Processing
- **D1** Progress screen with named steps: finalize audio → final transcription → sectioning →
  Q&A pairing → metrics → summary → done. Each step shows duration; failures show a Retry button
  per step. ✓ processing continues if the analyst closes the browser.
- **D2** Target: 1-hour call fully processed **≤ 20 min** on CPU (07-transcription §6 budget).

### E. Review & edit
- **E1** Tabs: Summary | Sections | Q&A | Slides | Full transcript | Metrics.
- **E2** Everything editable: exec summary text, section titles/bodies, Q&A pairs (asker, firm,
  question, answer; merge/split/delete), speaker names, slide captions; star/hide slides.
- **E3** Per-section **Regenerate** button (re-runs just that LLM stage).
- **E4** Artifact is versioned; *Save draft* anytime; *Finalize* locks version N for shipping.

### F. SHIP
- **F1** Ship dialog: headline (prefilled), feed keys multi-select (default = event indications),
  event_type, materiality override (prefilled from rules), confirm.
- **F2** On success: toast with a link that opens the item in the target feed; event status →
  `shipped`; the article page shows the full artifact panel (slides carousel, Q&A accordion,
  sections) above the plain transcript text.
- **F3** The feed card shows a `🎥 Event capture` badge, the exec-summary as the summary, correct
  `event_date` (call date — the From/To filter must find it), and the sidecar (top 3 Q&A + slide
  count) expandable inline — mirroring how trial changes render.
- **F4** "Run CI Skill" on the shipped article produces the earnings-call branded .docx without
  errors (09-ship §7).
- **F5** Re-ship after edits = updates the same article (same URL identity), never a duplicate.
  Unship = article → `filtered_out` + event back to `ready` (admin-gated).

### G. Permissions
- **G1** Section key `liveevents` gates the tab; `live.manage` gates create/edit; `live.ship`
  gates SHIP; admins implicitly all.

## 5. Screens inventory (details in 10-frontend)

1. **Events calendar** (month grid + upcoming list + New Event modal)
2. **Event detail / pre-flight**
3. **Studio** (live)
4. **Processing progress**
5. **Review & edit artifact**
6. **Ship dialog** (modal)
7. Feed & article integration surfaces (badge, sidecar panel, article artifact view)

## 6. Non-goals for MVP

No bot that joins meetings as a participant; no speaker-voice biometrics; no editing of the audio;
no public sharing links; no mobile capture; no translation. The design leaves room for each
(14-ADR alternatives + 13-roadmap Phase 3).

## 7. UX principles

1. **During the call the analyst is a viewer, not an operator** — after Start, zero required
   interactions; everything else is optional enrichment (markers).
2. **Fail loud, degrade gracefully** — capture keeps recording audio even if ASR falls behind;
   slide detector failure never stops audio; the worst case is "record now, transcribe after".
3. **Human before feed** — nothing reaches the production feed without the review screen; the
   analyst is the editor-in-chief (mirrors the alerts pending_review philosophy).
4. **Native citizen of the feed** — after SHIP the item obeys every existing behavior: filters,
   date range, dedup clustering, alerts, CI Skill, audit.

## 8. Compliance & recording etiquette

- **Earnings calls / investor events:** public webcasts; recording for internal research is
  standard practice. Fine.
- **Medical congresses:** many prohibit recording/photography of sessions. The event form shows a
  per-type notice; `medical_congress` events default to "transcript + notes only" (slide capture
  off unless the analyst confirms permission). Artifacts support `embargo_at` so congress-embargoed
  content stays hidden until lift (aligns with Congress-Coverage-Plan's gate).
- MNPI: these are public disclosures (Reg FD); still, artifacts are internal-only until an analyst
  ships, and shipping targets our own private platform.

## 9. The "recall" pane — interpretation note

The original request describes "on the right-hand side there is a recall" — implemented as the
**recall reel**: the scrollable, timestamped slide history on the right of the Studio (C2). If the
intent was instead Recall.ai-style bot capture, that maps to ADR-001's Phase-3 alternative — flag
in 15-open-questions Q1.
