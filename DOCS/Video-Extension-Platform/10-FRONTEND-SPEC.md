# 10 — Frontend Spec

New code lives in `src/live/`; integrates with the existing no-router `appMode` pattern.
Styling: Tailwind utilities, existing tokens (`text-brand`, `bg-brand-50/40`, slate grays,
`text-[13px]`/`text-[11px]` scale), lucide icons, motion for transitions, dark mode via
`html.dark` — match `src/news/` conventions (01-audit §6).

## 1. Entry points

1. **Top-level tab (primary):** `src/components/TopNav.tsx` — insert after Workflow, before the
   Console divider (**line 91**):
   ```tsx
   {canViewSection('liveevents') && (
     <NavTab label="Live Events" active={appMode === 'liveevents'}
             onClick={() => onSwitchMode('liveevents')} />
   )}
   ```
   plus `'liveevents'` in the `appMode` union (`src/App.tsx:37`) and
   `{appMode === 'liveevents' && <LiveApp />}` in the mode render block (~`App.tsx:443`).
2. **Contextual button (secondary, the "button in the feed" ask):** in the feed header beside
   `FeedSettingsMenu` (`src/news/FeedPage.tsx:130-147`): a `🎥 Live Events` icon-button that
   switches mode and pre-filters the calendar to that feed's indication. Wire via a prop callback
   (NewsApp → App), same pattern as existing cross-mode jumps (e.g. NotificationBell,
   `TopNav.tsx:202-284`).

## 2. `src/live/` component tree

```
LiveApp.tsx                    — internal view state machine (like NewsApp.tsx):
                                 'calendar' | 'event' | 'studio' | 'processing' | 'review'
├─ api.ts                      — typed client (05 §7)
├─ CalendarPage.tsx            — month grid + upcoming list + filters (indication, status)
│   └─ EventFormModal.tsx      — create/edit (fields per 05 §1; tz picker defaults Asia/Kolkata)
├─ EventPage.tsx               — detail card: countdown, Go Live, artifact/ship state, history
│   └─ PreflightPanel.tsx      — source picker + audio meter + ASR warm check (02 §4-B)
├─ StudioPage.tsx              — the live screen (below)
│   ├─ capture/  recorder.ts (MediaRecorder + ring buffer), slideDetector.ts (06 §3),
│   │            uploader.ts (serial queue + backoff), useSessionPoll.ts (2.5 s hook)
│   ├─ TranscriptPane.tsx      — virtualized list, interim grey/final black, autoscroll+pause
│   ├─ SlideReel.tsx           — current slide + filmstrip ("recall reel"), star, manual 📸
│   └─ StatusBar.tsx           — REC timer, meters/LEDs, Mark Q&A, note input, End
├─ ProcessingPage.tsx          — step list w/ per-step retry (05 §3)
├─ ReviewPage.tsx              — tabs Summary|Sections|Q&A|Slides|Transcript|Metrics
│   ├─ QAEditor.tsx            — card list; edit/merge/split/delete pairs
│   ├─ SlideGallery.tsx        — grid; star/hide/caption
│   └─ RegenerateButton.tsx    — per-stage rerun w/ "will overwrite edits" diff confirm
└─ ShipDialog.tsx              — feeds multi-select, headline, materiality, confirm → toast+link
```
State: `useState`/`useEffect` only (house style); the session poll is the single source of truth
during live (no client store).

## 3. Studio layout

```
┌──────────────────────────────────────────────────────────────────────────────────┐
│ ● REC 00:42:13   AstraZeneca Q2 2026 Earnings   BC_HRP     [Audio ▮▮▮][ASR ●][⬆●] │
│ [ Mark Q&A ]  [ 📸 Capture ]  note: [____________________⏎]        [ ■ End ]      │
├───────────────────────────────────────────┬──────────────────────────────────────┤
│ LIVE TRANSCRIPT                     ⏸ 🔍  │ SLIDES · recall reel            42 ✦  │
│ 00:40:51  …oncology revenue grew 14%      │ ┌──────────────────────────────┐     │
│ 00:41:12  driven by Enhertu and…          │ │                              │     │
│ 00:41:29  ▸ QA marker ─────────────       │ │      [current slide]         │     │
│ 00:41:44  Operator: our first question…   │ │                              │     │
│ 00:42:01  (interim, grey) we expect the   │ └──────────────────────────────┘     │
│           second half to acceler…         │ ◀ [39][40][41][42✦][43]… ▶  (scroll) │
├───────────────────────────────────────────┴──────────────────────────────────────┤
│ health: rec ● · upload ● · asr ● lag 8s · slides ● · disk ●        [degraded: —]  │
└──────────────────────────────────────────────────────────────────────────────────┘
```
55/45 split; both panes inner-scroll (reuse `useScrollToTop` pattern,
`src/news/ScrollToTop.tsx`). Marker rows render inline in the transcript. `beforeunload` guard
while recording. Amber/red LED semantics: 06 §5.

## 4. Calendar page

Month grid (7-col CSS grid; event chips colored by indication, status dot) + right rail "Next 7
days" list with Go Live buttons; header: `[+ New event]`, indication filter chips
(from `GET /live/config`), status filter. Empty state sells the feature ("Schedule your first
earnings call"). Density/dark variants inherit global toggles.

## 5. Review page

Left = editable panes per tab; right = sticky context (slides for selected section via S9
alignment; audio scrubber Phase 3). Edits `PATCH` on blur with saved-tick; Finalize → enables
Ship. Q&A cards show asker/firm chips (editable), condensed Q/A textareas, verbatim quote,
topic/asset chips.

## 6. Feed & article integration (ships with Phase 2)

- **Feed card** (`src/news/FeedPage.tsx` item renderer): `🎥 Event capture` badge (same chip
  system as CategoryTag, `src/news/components.tsx`); when `item.event_capture` present render
  `<EventCaptureInline>` — hero-slide thumb + "42 slides · 14 Q&A" + top-1 Q&A, expandable —
  visually consistent with `TrialChangeDiff.tsx` (indigo panel family).
- **Article page** (`src/news/ArticlePage.tsx`, beside the trial-change block at :406-427):
  `<EventCapturePanel>` — slide carousel (media-proxy URLs), Q&A accordion, metrics table,
  "Open in Live Events" link (deep-link to ReviewPage read-only). Body below stays the plain
  `cleaned_text` rendering — no markdown dependency required for v1.
- **Types:** extend `FeedNewsItem`/`ArticleDetail` in `src/news/api.ts` with
  `event_capture?: EventCaptureSidecar` mirroring the backend schema (04 §4).

## 7. RBAC & config surfaces

- Section key `liveevents` (admin panel section-visibility list picks it up automatically once the
  key exists — backward-compatible default-all behavior noted in 01-audit §7).
- AI Settings page: `event_structuring` profile appears alongside collation/alert (backend seed;
  the existing `AiModelsSettings.tsx` renders a FIXED set of `<ProfileCard>` blocks against a fixed
  `AiSettings` TS interface — it does **not** read profiles generically. Adding the new profiles
  means adding fields to the interface + `AISettingsRead` + one `<ProfileCard>` each (17 §3.2/§7);
  the AUDIO engines get a separate new `LiveTranscriptionSettings.tsx` tab. See 17 for the exact
  wiring.)
- Console (Operate) card: Live health (`GET /live/health`) — active sessions, worker heartbeat,
  disk gauge.

## 8. Performance notes

Transcript pane virtualizes above ~300 segments (simple windowing, no new dep); slide thumbs are
lazy `<img loading="lazy">` from the media proxy (ETag-cached); the 2.5 s poll pauses when the
tab is hidden EXCEPT during recording (studio warns if backgrounded — 06 §7); chunk upload and
poll share one abort-controller lifecycle owned by StudioPage unmount guard.
