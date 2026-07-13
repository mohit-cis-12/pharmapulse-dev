## Output

**File created:** `c:\Dikshant\Platform\pharmapulse-ci v5\pharma_ci\scripts\congress_config\congresses.yaml`

### What it contains
A complete `congresses:` list whose every key matches the real `Congress` model field-for-field (appendix §C.1, lines 98–125): `meeting_code, name, host, location, start_date, end_date, program_live_date, embargo_policy, regular_embargo_at, lba_embargo_at, planner_url, abstract_db_url, indication_feeds`. `status`/`created_at`/`updated_at` are intentionally omitted — they carry DB defaults (`'scheduled'`, `func.now()`), exactly as the model declares.

**Active (5):** SABCS2026, ESMO2026, ASCO2026 → `[BC_HRP]`; EASL2026, AASLD2026 → `[MASH]`.
**Commented optional (2):** EHA2026, ASH2026 (heme-onc, gated on the v1 §I open-question #2 scope decision).

### DST-correct UTC conversions (verified against the IANA tz database, not memory)

| Congress | Field | Local embargo | Offset | UTC stored |
|---|---|---|---|---|
| ASCO2026 | regular | 2026-05-21 17:00 ET | EDT, UTC-4 | `2026-05-21T21:00:00Z` |
| ASCO2026 | LBA/Plenary | 2026-05-29 07:00 CT (day-of) | CDT, UTC-5 | `2026-05-29T12:00:00Z` |
| SABCS2026 | regular/LBA | 2026-12-08 07:00 CT (session-start) | CST, UTC-6 | `2026-12-08T13:00:00Z` |
| ESMO2026 | regular | 2026-10-23 09:00 (pub schedule) | CEST, UTC+2 | `2026-10-23T07:00:00Z` |
| ESMO2026 | LBA (session-start) | 2026-10-26 08:30 | CET, UTC+1 | `2026-10-26T07:30:00Z` |
| EASL2026 | regular | 2026-05-13 08:00 | CEST, UTC+2 | `2026-05-13T06:00:00Z` |
| EASL2026 | LB/Day-1 | 2026-05-27 08:00 | CEST, UTC+2 | `2026-05-27T06:00:00Z` |
| AASLD2026 | regular | 2026-10-05 08:00 MT | MDT, UTC-6 | `2026-10-05T14:00:00Z` |
| AASLD2026 | LBA | 2026-11-05 08:00 MT | MST, UTC-7 | `2026-11-05T15:00:00Z` |

### Two DST corrections worth flagging (the prompt's local labels needed adjusting)
- **EASL** — the v2 appendix labels these "08:00 CET", but late May in Barcelona is **CEST (UTC+2)**, so both EASL timestamps land at `06:00Z`, not `07:00Z`. The header documents this.
- **AASLD LBA** — `2026-11-05` is **after** US DST ends (Nov 1, 2026), so the "08:00 MT" LBA is **MST (UTC-7)** → `15:00:00Z`, while the Oct 5 regular embargo is still **MDT (UTC-6)** → `14:00:00Z`. The two AASLD embargoes deliberately use different offsets.
- **ESMO** straddles the EU DST-end (Oct 25, 2026): the regular/pub-schedule default is CEST and the later-day session-start LBA default is CET — handled explicitly.

### Dates/times still unconfirmed (flagged inline with `# UNCONFIRMED`)
- **SABCS LBA clock time** — AACR publishes no fixed SABCS LBA hour; gated on Day-1 07:00 CST session-start floor pending planner times.
- **ESMO exact LBA slot** — per-abstract publication schedule; last-day 08:30 CET used as the franchise default.
- **ASH2026 (commented)** — the entire embargo calendar publishes ~early Jul 2026; all ASH timestamps are **placeholders** and must be replaced before enabling.
- **EHA2026 (commented)** — no published fixed clock time or programme-live date; Day-1 09:00 CEST default.
- **SABCS/AASLD 2027 dates** and EHA `program_live_date` remain provisional per appendix §A.3.

### Idioms mirrored from real code
- **Header style** follows `bc_config/README.md` (the "nothing here is hard-coded… idempotent script… DB rebuild reproduces it" framing) and explicitly names this file the embargo-gate source of truth and hand-maintained each cycle, tied to the fail-closed gate in appendix §F.
- **Embargo semantics** match `congress_history.resolve_embargo_at()` (§F.2): `lba_embargo_at` for late_breaker/plenary/presidential, `regular_embargo_at` otherwise, per-abstract session-start overriding both; null⇒suppressed.
- **`indication_feeds`** uses the `[BC_HRP]`/`[MASH]` list form the model declares as `ARRAY(String)` and the v1 plan's routing (§A.3).
- **ToS guardrails** from §B are encoded as inline comments on every `planner_url`/`abstract_db_url` (e.g. "never scrape the Flutter Meeting Library; asco.org 403s bots"; ESMO "commercial data mining" ban; ASH AI-tool upload ban), and `abstract_db_url` points at the license-clean journal supplement (ISSN/DOI prefix) per §A.2, not the gated society DB.

**Importer (next file, not created here):** this YAML is consumed by `pharma_ci/scripts/import_congress_config.py` via `ON CONFLICT DO UPDATE` on `uq_congress(meeting_code)` (appendix §C.2/§G.3) — re-running it every deploy is safe and idempotent.
