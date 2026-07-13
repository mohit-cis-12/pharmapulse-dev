# 11 — Scheduling & Calendar

## 1. Principles

1. `live_events` is the **operational** source of truth for capture (statuses, sessions, media).
2. The platform already has a market-facing calendar — the **catalyst layer**
   (`catalysts` table, `.ics` export, `catalyst_type` includes earnings/conference —
   DOCS/Platform-Architecture/05 + 08). We **sync into it**, never build a rival calendar system.
3. Times are stored UTC, displayed in the event's saved `timezone` AND the viewer's local time
   when they differ.

## 2. Timezone handling (the 5-PM-IST problem)

- Form input: local datetime + IANA tz picker (default `Asia/Kolkata`; remembers last used).
  US earnings calls are usually announced in ET — the picker's shortlist: Asia/Kolkata,
  America/New_York, Europe/London, Europe/Paris, US/Pacific.
- Store: `starts_at TIMESTAMPTZ` (UTC) + `timezone` string (display intent).
- API returns both `starts_at` (UTC) and `starts_at_local` (rendered in saved tz) — clients never
  do tz math beyond "also show in my local".
- DST: conversion happens once at save using the IANA db (Python `zoneinfo`); editing re-converts.
  A "verify against IR page" nudge shows for events > 30 days out (companies shift call times).

## 3. Event lifecycle & clock-driven transitions

```
scheduled ──(analyst Go Live)──▶ live ──(End)──▶ processing ──▶ ready ──(SHIP)──▶ shipped
    │                                                                              │
    └──(cancel)──▶ cancelled                                   archived ◀──(admin)─┘
```
- No automatic `scheduled→live` — capture requires a human sharing a screen (by design, MVP).
- A beat task `live_calendar_sweep` (hourly, queue `live`) handles hygiene: events past
  `starts_at + duration + 6h` still `scheduled` → flagged `missed` (badge on calendar, not a new
  status — `config.missed=true`); stalled sessions closed per 03 §5.

## 4. Catalyst-calendar sync

On create/update/cancel (api layer, best-effort SAVEPOINT — calendar sync must never fail event
CRUD):

| live_events | catalysts row |
|---|---|
| `event_type=earnings_call` | `catalyst_type='earnings'` (exists in the catalyst enum family — verify exact value against `app/models` at build; DOCS/Platform-Architecture/05 lists earnings/conference/pdufa/trial_readout) |
| `investor_conference` / `medical_congress` / `kol_webinar` | `catalyst_type='conference'` |
| `starts_at` | catalyst date; analyst-entered ⇒ confidence 1.0; source tag `live_events` |
| cancel | mark superseded (platform has `catalyst_superseded` support — `scripts/add_catalyst_superseded_column.py` in init chain) |

Result: scheduled captures appear on the Intelligence catalyst calendar and in users' subscribed
`.ics` feeds with zero new delivery code. `live_events.catalyst_id` stores the logical link.

## 5. Reminders & notifications

- **MVP:** the NotificationBell (`src/components/TopNav.tsx:202-284`, 60 s poll) gains two Live
  notice types: "event starts in 15 min" and "artifact ready for review" (server computes on the
  existing notification endpoint pattern).
- **Phase 3:** email/Slack via the existing delivery layer (SMTP + Slack webhook,
  DOCS/Platform-Architecture/08) — an `event_ready` template through the same approval-free
  informational path used by source-health alerts (`app/config.py:281-287` precedent).
- Browser push: not planned (platform has no service-worker infra).

## 6. Congress mode & future auto-population

- **Congress sessions** are just events with `event_type='medical_congress'`, an `embargo_at`,
  and usually several per day. Phase-3 "congress mode" = multi-select create (paste a list of
  sessions), day-view calendar lane, and back-to-back session handoff in the Studio (end+go-live
  in one tap). Aligns with DOCS/Congress-Coverage-Plan Phase 2/3 (its `congresses` table can seed
  our events; its embargo gate reads our `embargo_at`).
- **Earnings-calendar auto-import (Phase 3):** source options — company IR RSS (already crawlable
  by the platform), or an earnings-calendar API. Design: a beat task proposes *draft* events
  (status `scheduled`, `config.autoproposed=true`) for tickers on a watchlist; analyst confirms.
  Never auto-go-live.
- **ICS import (Phase 3, cheap):** paste an .ics URL/file in the New Event modal → parse VEVENT →
  prefill form.

## 7. Conflicts & concurrency

Two events overlapping in time is legal (schedule-wise) but the Studio enforces **one active
recording session per analyst browser** (MediaRecorder + screen-share is single-target anyway).
Overlap at save time → non-blocking warning chip ("overlaps AZN call 17:00–18:00"). True
multi-event parallel capture (second machine / bot) is Phase-3+ (ADR-001 alternative).

## 8. Permissions

Calendar visibility = event `feed_keys ∩ get_visible_indications(user) ≠ ∅` (server-filtered, same
rule as feeds — 01-audit §7). Create/edit `live.manage`; Go Live/Studio any user who can see the
event (capture is low-risk); SHIP `live.ship`.
