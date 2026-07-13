# Claude subscription backend — running the client-ready `.docx` on a Pro/Max plan

**What it is:** a toggle in **AI Settings → Document Generation** that builds the
branded, client-ready `.docx` using your personal **Claude Pro/Max subscription**
instead of billing Anthropic **API credits**.

**Status:** shipped to the working tree 2026-07-13. Needs an image rebuild + a
`claude setup-token` token before it will run. **Off by default** — the platform
behaves exactly as before until someone flips the switch.

---

## 1. Read this first — the terms position

Anthropic's **Consumer Terms do not permit** a personal Pro/Max subscription to
power a commercial product or service. PharmaPulse CI's `.docx` is a client
deliverable, so using this toggle for client work is **outside those terms**:

- the token can be **revoked, or the account suspended, without notice** — which
  would also take out your own Claude Code access;
- consumer terms carry **no commercial DPA and no SLA**, and article bodies +
  closed-corpus company background would be processed under them;
- usage draws your **personal 5-hour / weekly limits**, shared with your own
  interactive Claude Code sessions.

The compliant options are an **Anthropic API key** (Commercial Terms) or
**Bedrock/Vertex**. The honest cost framing: the `.docx` is **one** LLM call at
`max_tokens=4096` — cents per document. The lane that actually costs money is
`collation` (every article, every hour), and that lane **can never** move to a
subscription. So this toggle is best understood as a **local/dev escape hatch**,
not a billing strategy. The UI states all of this and requires an explicit
acknowledgement before the switch will move.

---

## 2. Why the SDK could never do this

`app/llm.py`'s `anthropic` provider calls `client.messages.create()`. That path
**always bills API credits** — an API key and an `ant auth login` OAuth token both
authenticate the API *organisation*; neither is the claude.ai subscription.

Subscription usage limits are reachable **only** through the Claude Code CLI,
logged in as the claude.ai account. So the toggle is not a different SDK call —
it is a **different process**: `claude -p`, one shot, no tools, JSON out.

---

## 3. The trap this design exists to close

From Anthropic's env-var reference, on `ANTHROPIC_API_KEY`:

> "When set, this key is used instead of your Claude Pro, Max, Team, or Enterprise
> subscription **even if you are logged in**. In non-interactive mode (`-p`), the
> key is **always** used when present."

`ANTHROPIC_API_KEY` is in `pharma_ci/.env` and therefore in **every container's
environment**, and `subprocess` inherits `os.environ` by default. A naive
implementation would hand the child that key, the CLI would bill **API credits**,
and the UI would still say "subscription" — with **nothing anywhere reporting the
wrong meter**.

`claude_subscription.child_env()` therefore **never inherits**. It builds the
child environment explicitly, strips every credential in `_SCRUB`
(`ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN`, `ANTHROPIC_BASE_URL`,
`ANTHROPIC_MODEL`, `CLAUDE_CODE_USE_BEDROCK/VERTEX/FOUNDRY`), and points `HOME` +
`CLAUDE_CONFIG_DIR` at a throwaway directory so no stored login can be picked up
either. After that the OAuth token is the **only** credential the child possesses —
the meter is correct **by construction**.

`tests/test_claude_subscription.py::test_child_env_strips_every_anthropic_credential`
is the test that stops this bug. Do not delete it.

### Why not `--bare`?

`--bare` looks purpose-built for scripted calls, and it is — but:

> "Bare mode **skips OAuth and keychain reads**. Anthropic authentication must come
> from `ANTHROPIC_API_KEY` or an `apiKeyHelper`."

It is the one mode that **cannot** use the subscription. We get the same
hermeticity from a temp `cwd` + temp `CLAUDE_CONFIG_DIR`.

### An honest limit

**Nothing in the CLI's JSON envelope reports which credential was used.**
`total_cost_usd` is logged but is **not** proof of the meter (Claude Code reports a
notional cost even on a plan). The guarantee comes from the env scrub, not from
reading the cost back. The UI says exactly this and no more.

---

## 4. Why a new `document` profile (and not just `alert`)

The obvious move — point the `alert` profile at the subscription — is a trap.
`llm.classify_json()` has **`profile=PROFILE_ALERT` as its default**, so `alert`
also drives `catalyst_extract` and `entity_intel` **inside every ingested article**,
plus RAG / foresight / battlecards / the agent. Pointing the document toggle at
`alert` would therefore fork a CLI process **per article**, exhaust the plan's
5-hour window in minutes, and blow through `enrich_article`'s Celery time limit.

So the `.docx` got its own profile:

| profile | drives | may use the subscription? |
| --- | --- | --- |
| `document` | `skills_runtime._llm_spec` — the branded `.docx`, and nothing else | **yes** (the only one) |
| `alert` | alerts, Summarize, brief, battlecards, agent, **+ the per-article catalyst/entity extractors** | no |
| `collation` | relevance + enrich, on **every** article | no |
| `scrape`, `event_*`, `embeddings` | bulk paths | no |

**`document` inherits `alert` until it is explicitly changed** —
`_profile_defaults("document")` returns `resolve_profile(PROFILE_ALERT)` (the DB row,
not just the env defaults), so an existing deployment's `.docx` is byte-identical
after this change. Verified on this box: `alert` and `document` both resolve to
`deepseek/deepseek-chat`.

> Worth knowing: the `.docx` is generated by **DeepSeek** on this deployment today,
> not by Anthropic. Flipping the toggle changes the model as well as the meter.

The allowlist is enforced **in the PUT** (`SUBSCRIPTION_PROFILES`), not merely
hidden in the dropdown — a dropdown is not a trust boundary.

---

## 5. Human-triggered only — and the lane split

`claude_subscription.allow()` is a **contextvar** opened by the two endpoints a
person clicks:

- `POST /articles/{id}/alert/skill` — the **Run CI Skill** button
- `POST /skills/{id}/run` — the **Summarize** tab

Celery never opens it. An unattended backend hammering a consumer plan is exactly
the pattern that gets a token revoked, and a 30–90 s CLI call cannot finish inside
`enrich_article`'s Celery time limit anyway.

But "the worker just won't use it" is **not enough**, and getting this wrong is a
trap worth spelling out. The Celery auto-fire alert path
(`enrich_tasks` → `skill_alerts.run_and_store` → `run_skill` → `_llm_spec`) resolves
the **same `document` profile**. If it simply received the subscription config it
would raise `SubscriptionError("background")`, `run_skill` would return
`SkillResult(ok=False)`, and **every automatic alert would silently lose its branded
`.docx`** and degrade to a plain one — with a single worker warning as the only
trace. Turning on a toggle in Settings would have quietly broken automatic alerts.

So `llm.resolve_document_profile()` performs a **lane split**: when `document` is on
the subscription and the caller is not a human request, it returns the **`alert`**
profile instead. Background alerts keep their `.docx`, on an API provider.

This is *not* the "silent fallback" that §6 forbids: it is a deliberate routing rule
applied **before** any call is attempted. A human click that *fails* still fails
loudly and never quietly bills credits. Covered by
`test_background_document_calls_fall_back_to_the_alert_profile`.

### The shared credential column

`ai_model_configs.api_key` is one column shared by every provider, and
`llm._effective_key` returns it verbatim whatever the provider is. So when a
profile's **provider changes and no new credential is supplied**, `update_ai_profile`
now **wipes** the stored one. Without that, toggling Document Generation *off* the
subscription would have left your Anthropic OAuth token in the row and sent it to
**DeepSeek/OpenAI as their bearer token**; the reverse would have exported a DeepSeek
key as `CLAUDE_CODE_OAUTH_TOKEN`.

## 6. No silent fallback

A subscription failure **never** falls back to the API key. Falling back would bill
credits the operator explicitly chose not to spend, and on an auth failure it would
paper over the one signal that matters (a revoked token). Failures surface as a
**503** with an actionable message:

| kind | what the operator does |
| --- | --- |
| `rate_limit` | wait for the 5-hour window to reset |
| `busy` | another document is generating (one at a time) — retry shortly |
| `auth` | re-run `claude setup-token`, re-save in AI Settings |
| `cli_missing` | rebuild the backend image |
| `not_configured` | paste a token |
| `background` | defence-in-depth only — the lane split (§5) means this shouldn't fire |

`SubscriptionError` stamps a stable `claude_subscription[<kind>]` prefix into its
`str()`, because by the time a failure reaches the HTTP layer it has been flattened
into `SkillResult.error` (a plain string). `_skill_failure_status` keys the 503 off
that prefix — sniffing for English phrases like "usage limit" missed the two most
likely failures (`cli_missing`, `auth`) entirely.

---

## 7. Setup

1. **Rebuild the backend image** — the Dockerfile now installs Node 22 +
   `@anthropic-ai/claude-code@2.1.207` (pinned; `engine-strict` makes a wrong Node
   fail the *build* rather than the alert path). A `claude` on the *host* is
   useless — it must be in the container.
   ```
   docker compose up -d --build          # or Start-Public-Server.ps1
   ```
   Note `Start-Production.ps1` does **not** pass `--build` and will not pick this up.
2. **Mint a token** on a machine logged into your Claude account:
   ```
   claude setup-token
   ```
3. **AI Settings → Document Generation** → flip *"Run on my Claude subscription
   instead of API credits"* → read the disclosure → paste the token → pick a model
   → **Save**.
4. **Test connection.** Green = the CLI exists *in the container*, the token is
   live, and the call ran with every `ANTHROPIC_*` credential stripped.

## 8. Proving the meter (do this once)

1. Note the Anthropic Console **API usage/spend** to the cent.
2. `docker compose exec api claude --version` → the CLI is really in the container.
3. Prove the scrub at runtime:
   ```
   docker compose exec api python -c "from app.claude_subscription import child_env; print([k for k in child_env('x','/tmp') if k.startswith('ANTHROPIC')])"
   ```
   → must print `[]`.
4. Generate one document via **Run CI Skill**; confirm the `.docx` renders.
5. Re-check the Console: **spend unchanged, no new API request logged**.
6. Check your own Claude usage (`/usage`): the 5-hour window **did** move.
   That is the positive proof — and a live demo of the shared-quota problem.
7. Negative test: clear the token, click Run CI Skill → it must fail **loudly**.
   If it silently produces a `.docx`, the scrub has regressed.
