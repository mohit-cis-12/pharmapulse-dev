# Alerts, Morning Brief & Delivery (Email/Slack)

> As of 2026-06-18. Part of the PharmaPulse CI Platform Architecture handbook.

## In one paragraph (plain English)

This is the part of the platform that gets intelligence **in front of a human**. Everything upstream
(scraping the news, reading clinical-trial registries, scoring how important something is) only
matters if the right person actually finds out. This subsystem does three things: (1) it decides
*what is worth telling someone about* — using both per-feed "alert criteria" the user sets up and a
tunable rule engine; (2) it **never auto-sends** — every alert lands in a review queue where a human
approves, edits, or rejects it; and (3) once approved, it **delivers** over email and Slack, while
respecting people who have unsubscribed. Separately, there's the **Morning Brief** — the default
screen a user sees when they log in, a personalized "here's what changed since you last visited."

## Why it exists

A competitive-intelligence (CI) analyst at a pharma company is drowning. Hundreds of press releases,
trial updates, and regulatory actions land every day across the indications (disease areas) they
cover. The business problem is **signal vs. noise plus trust**:

- **Don't miss the material stuff.** A competitor's Phase 3 readout, an FDA rejection, a trial halt —
  these must reach the team *fast*.
- **Don't flood the team.** If every minor change pinged everyone, people would mute the alerts and
  miss the one that mattered. This is "alert fatigue," and the system is explicitly designed against it.
- **Never send something embarrassing.** An alert email goes to clients/leadership. So a human always
  reviews before anything leaves the building — there is no fully-automatic send path.
- **Give leadership a calm daily starting point.** Not everyone wants real-time pings. The Morning
  Brief is the "read this with your coffee" product — one screen summarizing what moved.

## How it works, step by step

There are **two completely different ways** an alert gets created, and they share one delivery path.

### Path A — Article-driven alerts (real-time, from the news pipeline)

1. The enrichment worker finishes analyzing a scraped article (classifies its `event_type`, scores
   `priority`, tags indications).
2. It calls `_maybe_create_realtime_alert` in [enrich_tasks.py](pharma_ci/workers/enrich_tasks.py),
   which asks `should_auto_alert(...)` in [alert_criteria.py](pharma_ci/app/alert_criteria.py):
   *does this article match what this feed told us is alert-worthy?* (Details in "Alert criteria" below.)
3. If yes, an `Alert` row is created with `status = pending_review` and `alert_type = real_time`. It is
   **idempotent** — at most one real-time alert per article. Optionally a "skill" (a branded house-voice
   generator) writes a polished alert body and a Word `.docx`.
4. The alert now sits in the **review queue**, waiting for a human.

### Path B — Change-driven alerts (the unified rule engine)

This covers events that aren't articles: a clinical trial changed status, a user-defined monitor fired,
or a forecast/catalyst date slipped. Lives in [alert_rules.py](pharma_ci/app/alert_rules.py).

1. **Normalize.** `normalize_candidates(...)` reads new rows from three sources — `trial_change`,
   `monitor_hit`, `catalyst_slip` — and converts each into one common shape called a *candidate*:
   `{source, key, entity_refs, event_type, change, materiality, terminal, occurred_at, summary, article_id}`.
   "Materiality" is a 0–100 importance score; "terminal" means a trial was halted/withdrawn/suspended.
2. **Match.** Each enabled `AlertRule` has *conditions* (minimum materiality, terminal-only, allowed
   indications, allowed fields). `matches(rule, candidate)` decides if a candidate satisfies the rule.
   Default posture: materiality ≥ 50 fires; a `terminal_only` rule fires on any halt regardless of score.
3. **Sweep (hourly).** `sweep(db)` runs every enabled rule against new candidates. Two outcomes:
   - `urgency = "immediate"` → fire a `pending_review` real-time `Alert` right now (deduped: the same
     subject can't fire twice in 24h).
   - `urgency = "digest"` → don't fire; instead queue one `AlertDigestItem` row for later roll-up.
4. **Flush (daily, 07:00 UTC).** `flush_digest(db)` rolls every rule's queued digest items into **one**
   digest `Alert` (still `pending_review`), then stamps each item `flushed_at` so it's never re-used.
5. Like Path A, the resulting alerts land in the review queue.

### Shared path — Review, then deliver

```
  Article enrichment ─┐
                      ├─► Alert(status=pending_review) ─► REVIEW QUEUE ─► human approves
  Rule engine sweep ──┘                                                        │
                                                                              ▼
                                                                   _deliver_alert()
                                                                    │           │
                                                              ┌─────┘           └─────┐
                                                              ▼                       ▼
                                                         send_email()            send_slack()
                                                       (feed recipients,        (one webhook)
                                                        BCC, .docx, suppress)
                                                              │
                                                              ▼
                                                    status = sent / failed
```

6. A reviewer opens the queue (`GET /review/queue`) and submits an action via
   `POST /review/{alert_id}/action` in [review.py](pharma_ci/app/api/review.py):
   - **approve** → status `approved`, and approval is the *send trigger*: `_deliver_alert` runs.
   - **reject** → status `rejected`, nothing sent.
   - **edit** → subject/body updated, stays `pending_review` for a final approve.
   - **escalate** → stays `pending_review`, flagged for a senior reviewer.
   Every action is recorded as a `ReviewAction` row for the audit trail.
7. `_deliver_alert` resolves recipients, then fires **email and Slack independently** — one can succeed
   while the other is off or fails. If any channel delivered, status becomes `sent`; if all configured
   channels failed, `failed`. It **never raises** — a delivery problem must not roll back the approval.
8. **Email** ([email_sender.py](pharma_ci/app/email_sender.py)) sends a multipart (plain-text + HTML)
   message over SMTP, BCCs hidden recipients, attaches the branded `.docx` if present, and **drops any
   suppressed address** before sending. **Slack** ([slack_sender.py](pharma_ci/app/slack_sender.py))
   POSTs a Block-Kit message to one Incoming Webhook URL. Each email recipient gets an `EmailLog` row.

### The Morning Brief (the default landing screen)

Separate product, same data. `GET /me/brief` in [brief.py](pharma_ci/app/api/brief.py) composes a
per-user digest of *what changed since the user's previous login*: new high-priority articles, fresh
change-signals (clustered so four near-identical rows collapse to one), upcoming catalysts (next 14
days), and the review-queue depth. `GET /me/brief/narrative` then asks the LLM (large language model)
to write a 1–2 paragraph "what changed & why it matters" — but **only on demand** (the user clicks
"Generate brief") because it costs tokens. The UI is [MorningBriefApp.tsx](src/brief/MorningBriefApp.tsx);
it's the default app mode (`useState<AppMode>('brief')` in [App.tsx](src/App.tsx)).

## Key components & files

| Component | What it does | Where it lives (file) |
|---|---|---|
| Alert criteria | Per-feed rules that decide if an *article* auto-raises an alert (topic matrix + filters, or default HIGH-priority gate) | [alert_criteria.py](pharma_ci/app/alert_criteria.py) |
| Auto-alert trigger | Calls `should_auto_alert` after enrichment; creates the pending-review `Alert`; optionally runs a skill for branded body/`.docx` | `_maybe_create_realtime_alert` in [enrich_tasks.py](pharma_ci/workers/enrich_tasks.py) |
| Rule engine | Normalizes trial-change/monitor/catalyst events; matches against rules; sweeps + flushes digests | [alert_rules.py](pharma_ci/app/alert_rules.py) |
| Rule + digest tables | `alert_rules` (source + conditions + urgency) and `alert_digest_items` (the daily accumulator) | [models/alert_rules.py](pharma_ci/app/models/alert_rules.py) |
| Alert / log models | `Alert`, `ReviewAction`, `EmailLog`, `ArticleAlertOutput`, status/type enums | [models/alert.py](pharma_ci/app/models/alert.py) |
| Rule worker | Hourly `sweep_alert_rules` (:25); daily `flush_alert_digests` (07:00 UTC) | [alert_rule_tasks.py](pharma_ci/workers/alert_rule_tasks.py) |
| Monitor worker | Hourly (:15) re-evaluation of user monitors → feeds `monitor_hit` candidates | [monitor_tasks.py](pharma_ci/workers/monitor_tasks.py) |
| Beat schedule | Where all the cron times are wired | [celery_app.py](pharma_ci/workers/celery_app.py) |
| Review queue API | List pending alerts; approve/reject/edit/escalate; **approval triggers delivery** | [review.py](pharma_ci/app/api/review.py) |
| Email sender | SMTP transport, suppression filtering, one-click unsubscribe headers, `.docx` attach, text→HTML | [email_sender.py](pharma_ci/app/email_sender.py) |
| Slack sender | Block-Kit message to an Incoming Webhook | [slack_sender.py](pharma_ci/app/slack_sender.py) |
| Suppression list | Addresses we must never email (bounce / unsubscribe / manual) | [models/email_suppression.py](pharma_ci/app/models/email_suppression.py) |
| Unsubscribe endpoint | Public, token-authenticated one-click + browser unsubscribe → adds to suppression | [unsubscribe.py](pharma_ci/app/api/unsubscribe.py) |
| Unsubscribe token | Signed, non-expiring JWT embedding the email | `create_/read_unsubscribe_token` in [security.py](pharma_ci/app/security.py) |
| Alerts API | Read-only list/inspect of all alerts across statuses | [alerts.py](pharma_ci/app/api/alerts.py) |
| Alert-rules API | CRUD for rules + the preview ("would have fired N times") backtest; admin sweep/flush hooks | [alert_rules.py](pharma_ci/app/api/alert_rules.py) |
| Article-alert API | On-demand "Trigger Alert / Humanize" generation for one article | [article_alerts.py](pharma_ci/app/api/article_alerts.py) |
| Skill orchestration | Runs a Claude-style skill on an article → branded text + `.docx` in MinIO | [skill_alerts.py](pharma_ci/app/skill_alerts.py) |
| Alert templates | Markdown+YAML system prompts that shape generated alert text (category + humanization) | [alert_templates.py](pharma_ci/app/alert_templates.py) |
| Notifications | The top-nav bell: pending-review count + recent high-value signals | [notifications.py](pharma_ci/app/api/notifications.py) |
| Morning Brief API | Per-user "since last login" digest + on-demand AI narrative | [brief.py](pharma_ci/app/api/brief.py) |
| Recipients per indication | New per-indication recipient table behind `RECIPIENTS_FROM_ASSIGNMENTS` | [models/user_indication_assignment.py](pharma_ci/app/models/user_indication_assignment.py) |
| Frontend — Brief | The default landing screen | [MorningBriefApp.tsx](src/brief/MorningBriefApp.tsx) |
| Frontend — Criteria | Topic × competition-group matrix + filters editor | [AlertCriteriaPage.tsx](src/news/AlertCriteriaPage.tsx) |
| Frontend — Recipients | Manage a feed's email list (To / hidden BCC) | [RecipientsPage.tsx](src/news/RecipientsPage.tsx) |
| Frontend — Rules | Admin rule editor with preview-before-enable | [AlertRules.tsx](src/auth/AlertRules.tsx) |
| Frontend — Alerts log | Read-only alert log across all statuses | [AlertsView.tsx](src/pipeline/views/AlertsView.tsx) |

## Key concepts & terms

- **Alert** — one notification record in the `alerts` table. Has a `status` (`pending_review` →
  `approved`/`rejected` → `sent`/`failed`) and a `type` (`real_time`, `digest`, `newsletter`).
- **Real-time vs. digest** — *real-time* = fire immediately into the review queue, one per event;
  *digest* = don't fire now, accumulate, roll up into one alert once a day. The choice is a rule's
  `urgency` field, and it's the core anti-fatigue lever.
- **Materiality** — a 0–100 importance score on a change candidate. Default firing floor is 50. A
  trial halt bypasses the floor (it's "definitionally material").
- **Candidate** — the normalized shape every change source is mapped into so one engine can evaluate
  all of them identically.
- **Alert criteria** — the per-feed configuration (a grid of ~47 "Key Intelligence Topics" × 4
  "Competition Groups," plus filters like company/asset/indication) that decides if an *article*
  auto-alerts. Empty config falls back to "HIGH priority + an alert-worthy event type."
- **Recipient (To / hidden / BCC)** — who an alert emails. "Hidden" recipients go out as BCC so they
  stay invisible to others on the message.
- **Suppression list** — addresses the platform must never email (bounced or unsubscribed). Checked on
  every send.
- **Skill / humanization template** — a skill generates a branded, house-voice alert (+ `.docx`);
  humanization re-styles existing text (e.g. "executive brief," "conversational").
- **Morning Brief** — the default per-user landing screen summarizing changes since last login.
- **System rule** — a built-in rule with `owner_user_id = NULL`: visible to everyone, editable only by
  admins, can be disabled but **never deleted**.

## How it connects to the rest of the platform

**Feeds in:**

- **Enrichment / news pipeline** (Chapter on ingestion + enrichment) writes `ArticleAIAnalysis` and
  triggers `_maybe_create_realtime_alert` → article-driven alerts.
- **Trial Change Intelligence**, **user Monitors**, and **Catalysts/forecast** all feed the rule
  engine as candidate sources (`trial_change`, `monitor_hit`, `catalyst_slip`).
- **Signals engine** feeds both the Morning Brief ("what changed") and the notification bell.
- **Feed config** supplies the alert-criteria matrix and the `FeedRecipient` email lists.
- **Entitlements / scope gateway** scope what each tenant user can see in the queue, the alert list,
  the brief, and the bell (article-backed alerts are filtered by the article's indications; article-less
  rule alerts pass through).

**Feeds out:**

- **Email (SMTP)** and **Slack (webhook)** — the actual delivery.
- **MinIO** object storage holds the branded `.docx` attachments.
- **Review queue UI** and the **Morning Brief / notification bell** are the human-facing surfaces.

The **Morning Brief is the front door** — it's the default screen and it pulls from nearly every other
engine, so it's effectively the integration showcase.

## Current state, gotchas & risks

- **No auto-send, by design.** Every alert is `pending_review` until a human approves. Approval is the
  *only* send trigger (`_deliver_alert` runs inside `submit_review_action`). This is a deliberate
  safety stance, not a missing feature — but it means **delivery throughput is gated by reviewer
  availability**. If nobody reviews, nothing sends.
- **Delivery degrades gracefully and silently.** If SMTP isn't configured, `send_email` returns
  `(False, "SMTP not configured…")` rather than erroring; the approve action still succeeds and reports
  "SMTP not configured." Same for Slack. So an approved alert can show as approved while *nothing
  actually went out* — worth knowing when debugging "why didn't the client get it?"
- **One global Slack webhook.** `SLACK_WEBHOOK_URL` is a single channel — there is no per-feed or
  per-indication Slack routing. Email has per-feed recipients; Slack does not.
- **Suppression is global and permanent-ish.** An unsubscribe adds the address to `email_suppressions`
  with no expiry and no in-app "resubscribe" UI; re-enabling means a manual DB delete. The unsubscribe
  token is a **non-expiring** signed JWT — anyone with the link can unsubscribe that address forever.
- **Sweep blast-radius is capped at 24h** (`SWEEP_LOOKBACK_CAP`). After downtime, a week-old backlog
  won't flood the queue — but it also means **events older than 24h at sweep time are silently skipped**.
- **Dedup has an in-sweep subtlety.** The SQLAlchemy session doesn't autoflush, so a `SELECT` can't see
  rows added earlier in the same sweep; an in-memory `seen` set covers that window. Subtle but correct —
  worth flagging if someone refactors the sweep.
- **Per-sweep tier caps roll to digest, not drop.** When the tier-cap flags are on, an indication that
  hits its immediate-alert ceiling in one sweep has further matches *queued to digest* instead of fired
  — nothing is lost, but "why did my immediate rule produce a digest line?" can confuse.
- **Cross-indication dedup** (flagged) collapses the same underlying event seen under multiple
  indications into one alert — good, but it's feature-flagged, so behavior differs by environment.
- **`RECIPIENTS_FROM_ASSIGNMENTS` is off and a no-op today.** The newer per-indication recipient table
  (`user_indication_assignment`) is **additive** — it *unions* in user-keyed recipients on top of the
  legacy `FeedRecipient` list, and external (non-user) emails are never dropped. With the table empty
  it's a zero-diff no-op. It only takes effect once that table is populated *and* the flag is flipped
  (see [GO-LIVE-RUNBOOK.md](DOCS/scaling-plan/GO-LIVE-RUNBOOK.md)).
- **Email rendering is hand-rolled.** `text_to_html` / `wrap_html` are plain Python, no template
  engine — a conscious MVP call ("MJML/Jinja2 would be over-engineering here"). Fine at current volume;
  a constraint if rich templated emails become a requirement.
- **Brief "since last login" has a 72h floor** (`_LOOKBACK_FLOOR_HOURS`) so logging in twice in a
  morning can't shrink the window to nothing and hide a real backlog. First-ever login falls back to 7 days.
- **Two digest pipelines coexist.** The rule-engine `flush_digest` (07:00) is separate from the older
  `run_newsletter_digest` (now driven by a seeded "Daily CI Digest" workflow on the 15-min workflow
  tick). Both produce `pending_review` alerts; don't confuse them.

## What to know for the tech meeting

- **"We never auto-send."** Every alert is human-reviewed before it leaves the building; approval is the
  send trigger. Strongest trust/quality talking point — and a throughput tradeoff to acknowledge.
- **"Real-time vs. digest is our anti-fatigue dial."** Immediate rules ping now; digest rules roll up
  once a day at 07:00 UTC. Tunable per rule, with a preview-before-enable backtest so you don't turn on
  a firehose.
- **"One engine, four sources."** Trial changes, monitor hits, catalyst slips, and article criteria all
  flow through one normalized candidate shape and one matching/dedup logic. Easy to add a fifth source.
- **"Delivery is two independent channels."** Email (per-feed recipients, BCC, `.docx` attachment,
  suppression-aware) and Slack (one global webhook). Either can be off; one failing doesn't block the other.
- **"The Morning Brief is the default landing app."** It's the calm daily front door and pulls from
  every engine — good demo centerpiece.
- **Likely question: "What stops duplicate alerts?"** Multiple layers — 24h immediate-subject dedup,
  unflushed digest-key dedup, optional cross-indication dedup, and one-real-time-alert-per-article.
- **Likely question: "How do recipients scale beyond one team?"** Today it's per-feed `FeedRecipient`
  email lists; the migration path is the per-indication `user_indication_assignment` table behind
  `RECIPIENTS_FROM_ASSIGNMENTS` (additive, off until populated).
- **Likely question: "Deliverability — bounces/unsubscribes?"** RFC 8058 one-click unsubscribe headers
  on single-recipient sends, a suppression list checked on every send, and per-recipient `EmailLog`.
  Gaps to flag: no resubscribe flow, non-expiring unsubscribe token, no bounce-webhook auto-suppression
  wired up yet.
- **Likely question: "Why a single Slack webhook?"** MVP simplicity — no per-channel routing yet; would
  need per-feed webhook config to fan out.
- **Likely risk to raise yourself: "Silent no-op delivery."** If SMTP/Slack aren't configured, an alert
  shows approved but nothing sends. `POST /review/test-delivery` exists precisely to verify the pipes
  before relying on them.
