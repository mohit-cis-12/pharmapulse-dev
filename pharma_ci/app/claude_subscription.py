"""Claude **subscription** backend — run a completion on a Pro/Max plan, not API credits.

Why this module exists
----------------------
``app.llm``'s ``anthropic`` provider talks to the Anthropic **API** via the SDK.
That path *always* bills API credits — an API key and an ``ant auth login`` OAuth
token both authenticate the API *organisation*; neither one is the claude.ai
subscription. The subscription's usage limits are only reachable through the
**Claude Code CLI**, logged in as the claude.ai account.

So the "use my subscription" toggle in AI Settings is not a different SDK call —
it is a different *process*: we shell out to ``claude -p`` with a token minted by
``claude setup-token``. One shot, no tools, JSON out.

THE TRAP THIS MODULE EXISTS TO CLOSE
------------------------------------
The Anthropic docs are explicit about ``ANTHROPIC_API_KEY``:

    "When set, this key is used instead of your Claude Pro, Max, Team, or
     Enterprise subscription even if you are logged in. **In non-interactive
     mode (-p), the key is always used when present.**"

``ANTHROPIC_API_KEY`` is in this platform's ``.env`` and therefore in every
container's environment, and ``subprocess`` inherits ``os.environ`` by default.
A naive implementation would hand the child that key, the CLI would silently
bill **API credits**, and the UI would still say "subscription" — with nothing
anywhere reporting the wrong meter was hit.

We therefore never inherit the environment. :func:`child_env` builds the child's
environment explicitly, strips every ``ANTHROPIC_*`` credential (:data:`_SCRUB`),
and points ``CLAUDE_CONFIG_DIR``/``HOME`` at a throwaway directory so no stored
login can be picked up either. After that, the OAuth token is the *only*
credential the child possesses — the meter is correct **by construction**, not by
hope. ``test_claude_subscription.py`` asserts exactly this.

Not ``--bare``
--------------
``--bare`` looks made for scripted calls, and it is — but: "Bare mode skips OAuth
and keychain reads. Anthropic authentication must come from ANTHROPIC_API_KEY or
an apiKeyHelper." It is the one mode that *cannot* use the subscription. We get
the same hermeticity from a temp ``cwd`` + a temp ``CLAUDE_CONFIG_DIR``.
"""
from __future__ import annotations

import contextlib
import contextvars
import json
import logging
import os
import shutil
import subprocess
import tempfile
import threading
import time

from app.config import settings

logger = logging.getLogger(__name__)

# The provider id stored in ``ai_model_configs.provider``. Named for the METER it
# bills (the point of the feature), not the transport (the CLI, an impl detail).
PROVIDER = "claude_subscription"

# Credentials that must never reach the child. ANTHROPIC_API_KEY is the headline
# case (it outranks the OAuth token in -p mode); the others would redirect the
# call to a gateway/Bedrock/Vertex, which is equally "not the subscription".
_SCRUB = (
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_AUTH_TOKEN",
    "ANTHROPIC_BASE_URL",
    "ANTHROPIC_MODEL",
    "CLAUDE_CODE_USE_BEDROCK",
    "CLAUDE_CODE_USE_VERTEX",
    "CLAUDE_CODE_USE_FOUNDRY",
)

# The models a subscription plan can serve. Free-text is refused: the `document`
# profile inherits the alert profile's model until it is changed, so without this
# an un-edited `gpt-4o-mini` would reach `claude --model` and silently resolve to
# some plan default — a weaker model on a client deliverable, with no error.
MODELS = (
    "claude-opus-4-8",
    "claude-sonnet-5",
    "claude-haiku-4-5",
    "opus",
    "sonnet",
    "haiku",
)

# A `claude -p` run is a node cold start + an agent turn: far slower than the
# one-shot SDK calls that _LLM_TIMEOUT_S=60 was sized for.
_DEFAULT_TIMEOUT_S = 240

# Only ONE subscription call at a time per process. This is a personal plan with
# a shared 5-hour window, and each call forks a node process — a burst of them
# would both trip the rate limit and balloon container RSS.
_slot = threading.BoundedSemaphore(1)


class SubscriptionError(RuntimeError):
    """A subscription-backed call failed.

    ``kind`` is machine-readable so the UI can say "usage limit, resets 4:15pm"
    instead of a generic 500: one of
    ``auth | rate_limit | busy | cli_missing | not_configured | background | timeout | protocol``.

    The ``str()`` form carries a stable ``claude_subscription[<kind>]`` prefix,
    because by the time this reaches the HTTP layer it has been flattened into
    ``SkillResult.error`` (a plain string) — and sniffing that string for English
    phrases like "usage limit" is exactly how a failure ends up with the wrong
    status code. See ``api.article_alerts._skill_failure_status``.
    """

    PREFIX = "claude_subscription["

    def __init__(self, kind: str, detail: str) -> None:
        super().__init__(f"{self.PREFIX}{kind}]: {detail}")
        self.kind = kind
        self.detail = detail


# ── Human-triggered only ──────────────────────────────────────────────────────
# The subscription lane is opened per-request by the API endpoints a person
# clicks (Run CI Skill / Summarize). Celery never opens it, so the background
# auto-alert path keeps running on the API provider. Two reasons that matters:
# an unattended backend hammering a consumer plan is precisely the pattern that
# gets a token revoked, and a 30-90s CLI call cannot finish inside
# enrich_article's Celery time limit anyway.
_allowed: contextvars.ContextVar[bool] = contextvars.ContextVar(
    "claude_subscription_allowed", default=False
)


@contextlib.contextmanager
def allow():
    """Open the subscription lane for the current request/context."""
    token = _allowed.set(True)
    try:
        yield
    finally:
        _allowed.reset(token)


def is_allowed() -> bool:
    return _allowed.get()


# ── Resolution ────────────────────────────────────────────────────────────────
_bin_cache: str | None | object = object()  # sentinel = "not looked up yet"


def cli_path() -> str | None:
    """Absolute path to the ``claude`` binary, or None when it isn't installed."""
    global _bin_cache
    if isinstance(_bin_cache, object) and not isinstance(_bin_cache, (str, type(None))):
        _bin_cache = (settings.claude_cli_bin or "").strip() or shutil.which("claude")
    return _bin_cache  # type: ignore[return-value]


def token(configured_key: str = "") -> str:
    """The subscription token: the one saved in AI Settings, else the env var.

    Same precedence as every other provider's key in ``llm._effective_key``, so
    the token can be pasted into the UI without a container rebuild.
    """
    return (configured_key or "").strip() or (settings.claude_code_oauth_token or "").strip()


def child_env(tok: str, home: str) -> dict[str, str]:
    """The child's environment: the parent's, minus **every** Anthropic credential.

    Post-condition (asserted in tests): no key matching ``ANTHROPIC_*`` survives —
    a PREFIX rule, not a fixed blocklist, so a var Anthropic adds tomorrow cannot
    quietly reintroduce the billing bug — nor any cloud-provider switch in
    :data:`_SCRUB`. Combined with the throwaway ``HOME``/``CLAUDE_CONFIG_DIR``
    (no keychain, no stored ``/login``), the OAuth token is then the only
    credential the child possesses.

    The rest of the parent env is deliberately inherited: the CLI still needs
    ``PATH``, ``HOME``-adjacent locale and the CA bundle to make a TLS call at all.
    """
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith("ANTHROPIC_") and k not in _SCRUB
    }
    env["CLAUDE_CODE_OAUTH_TOKEN"] = tok
    # A throwaway HOME/config dir: no keychain, no stored /login, no auto-memory,
    # and no shared ~/.claude state for concurrent workers to corrupt.
    env["HOME"] = home
    env["CLAUDE_CONFIG_DIR"] = os.path.join(home, ".claude")
    env.update(
        CI="1",
        DISABLE_AUTOUPDATER="1",
        DISABLE_TELEMETRY="1",
        DISABLE_ERROR_REPORTING="1",
        DISABLE_NONESSENTIAL_TRAFFIC="1",
        CLAUDE_CODE_DISABLE_AUTO_MEMORY="1",
    )
    return env


def _classify(stderr: str, stdout: str = "") -> str:
    blob = f"{stderr}\n{stdout}".lower()
    if "usage limit" in blob or "rate limit" in blob or "resets at" in blob:
        return "rate_limit"
    if (
        "unauthor" in blob
        or "401" in blob
        or "invalid api key" in blob
        or "authentication_failed" in blob
        or "oauth" in blob
        or "please run /login" in blob
    ):
        return "auth"
    return "protocol"


def _parse_envelope(stdout: str) -> tuple[str, int, float]:
    """Unwrap ``--output-format json``. Returns ``(assistant_text, tokens, cost_usd)``.

    The CLI prints an *envelope*, not the answer: the reply is in ``.result``.
    Handing this stdout straight to ``llm._extract_json`` would "succeed" (the
    envelope is valid JSON), yield a dict with no ``headline``, and surface as
    "LLM did not return a valid spec" — a mystery failure. Hence the unwrap.
    """
    try:
        env = json.loads(stdout or "")
    except Exception as exc:  # noqa: BLE001
        raise SubscriptionError("protocol", f"non-JSON CLI output: {(stdout or '')[:300]}") from exc

    if not isinstance(env, dict) or env.get("type") != "result":
        raise SubscriptionError("protocol", f"unexpected CLI envelope: {str(env)[:300]}")
    if env.get("is_error") or env.get("subtype") != "success":
        detail = str(env.get("result") or env.get("subtype") or "")[:300]
        raise SubscriptionError(_classify(detail), detail or "CLI reported an error")

    usage = env.get("usage") or {}
    tokens = int(usage.get("input_tokens") or 0) + int(usage.get("output_tokens") or 0)
    cost = float(env.get("total_cost_usd") or 0.0)
    return str(env.get("result") or ""), tokens, cost


def chat(cfg: dict, system: str, user: str, *, want_json: bool) -> tuple[str, int]:
    """One completion on the subscription. Returns ``(text, tokens)``.

    Raises :class:`SubscriptionError` on every failure — it never falls back to
    the API key. A silent fallback would bill credits the operator explicitly
    chose not to spend, and on an auth failure it would paper over the exact
    signal (a revoked token) that the operator most needs to see.
    """
    if not is_allowed():
        # Defence in depth. Background callers never get here in practice —
        # llm.resolve_document_profile() routes them to the `alert` profile before
        # a subscription config can reach this function. This catches any NEW caller
        # that reaches _chat with the subscription provider outside a human request.
        raise SubscriptionError(
            "background",
            "The Claude subscription is human-triggered only, and this call is not from a "
            "user request. Generate the document from the article page.",
        )

    tok = token(cfg.get("api_key", ""))
    if not tok:
        # Fail closed. Proceeding here would let the CLI authenticate with
        # whatever credential it can find — i.e. bill API credits.
        raise SubscriptionError(
            "not_configured",
            "No Claude subscription token. Run `claude setup-token` and paste the token "
            "into AI Settings → Document Generation (or set CLAUDE_CODE_OAUTH_TOKEN).",
        )
    binary = cli_path()
    if not binary:
        raise SubscriptionError(
            "cli_missing",
            "The `claude` CLI is not installed in this container. Rebuild the backend image "
            "(the Dockerfile installs it) — a CLI on the host is not enough.",
        )

    sys_prompt = system
    if want_json:
        sys_prompt += "\n\nReply with a single valid JSON object and nothing else."

    timeout_s = settings.claude_cli_timeout_s or _DEFAULT_TIMEOUT_S
    if not _slot.acquire(timeout=timeout_s):
        # NOT "rate_limit": local contention, not your Claude plan. Telling the
        # operator their subscription quota is exhausted when it isn't would send
        # them off to wait for a window reset that was never the problem.
        raise SubscriptionError(
            "busy", "another document is already generating — try again in a moment"
        )
    try:
        # cwd = a fresh empty dir. Without --bare the CLI walks UP from cwd looking
        # for CLAUDE.md / .claude/settings.json; from /app that would silently graft
        # this repo's agent instructions onto a client deliverable's system prompt.
        with tempfile.TemporaryDirectory(prefix="claude-sub-") as tmp:
            cmd = [
                binary,
                "-p", user,
                "--output-format", "json",
                "--model", cfg["model"],
                # Replace (not append) — this is a completion, not a coding agent.
                "--system-prompt", sys_prompt,
                "--disallowedTools", "*",   # a bare "*" removes every tool from context
                "--max-turns", "1",
            ]
            try:
                proc = subprocess.run(
                    cmd,
                    cwd=tmp,
                    env=child_env(tok, tmp),
                    capture_output=True,
                    text=True,
                    timeout=timeout_s,
                )
            except subprocess.TimeoutExpired as exc:
                raise SubscriptionError("timeout", f"the Claude CLI exceeded {timeout_s}s") from exc

            if proc.returncode != 0:
                raise SubscriptionError(
                    _classify(proc.stderr, proc.stdout),
                    (proc.stderr or proc.stdout or "").strip()[:500] or f"exit {proc.returncode}",
                )

            text, tokens, cost = _parse_envelope(proc.stdout)
    finally:
        _slot.release()

    # Informational only. Claude Code reports a notional cost even on a plan, so a
    # non-zero value here does NOT prove API credits were billed — the env scrub is
    # what guarantees the meter. Logged so spend can be reconciled if it ever does.
    logger.info(
        "claude_subscription: model=%s tokens=%s reported_cost_usd=%s", cfg["model"], tokens, cost
    )
    return text, tokens


# ── Health / Test connection ──────────────────────────────────────────────────
def probe(cfg: dict) -> dict:
    """Cheap round-trip used by the Test-connection button. Never raises.

    Proves the three things a green checkmark should actually mean: the CLI
    exists *in this container*, the token is live, and the call ran with no
    Anthropic credential in the child env.
    """
    out: dict = {
        "ok": False,
        "state": "not_configured",
        "detail": "",
        "cli_version": "",
        "model": cfg.get("model", ""),
        "latency_ms": 0,
        "api_key_scrubbed": True,
        "reported_cost_usd": 0.0,
    }

    binary = cli_path()
    if not binary:
        out["state"] = "cli_missing"
        out["detail"] = "`claude` is not installed in this container — rebuild the backend image."
        return out
    if not token(cfg.get("api_key", "")):
        out["detail"] = "No subscription token saved. Run `claude setup-token` and paste it above."
        return out

    with contextlib.suppress(Exception):
        ver = subprocess.run(
            [binary, "--version"], capture_output=True, text=True, timeout=30
        )
        out["cli_version"] = (ver.stdout or "").strip()[:60]

    started = time.monotonic()
    try:
        with allow():  # the probe IS the human-triggered action
            text, _ = chat(
                {**cfg, "model": cfg.get("model") or "haiku"},
                "You are a connectivity probe. Reply with exactly: OK",
                "ping",
                want_json=False,
            )
    except SubscriptionError as exc:
        out["state"] = exc.kind if exc.kind in ("auth", "rate_limit", "cli_missing") else "failed"
        out["detail"] = exc.detail[:400]
        out["latency_ms"] = int((time.monotonic() - started) * 1000)
        return out
    except Exception as exc:  # noqa: BLE001
        out["state"] = "failed"
        out["detail"] = str(exc)[:400]
        return out

    out["ok"] = True
    out["state"] = "verified"
    out["latency_ms"] = int((time.monotonic() - started) * 1000)
    out["detail"] = (
        f"Replied {(text or '').strip()[:40]!r}. Ran with every ANTHROPIC_* credential stripped "
        "from the child process, so only your subscription token could authenticate it."
    )
    return out
