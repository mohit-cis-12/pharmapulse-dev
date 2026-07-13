"""The Claude subscription backend — the invariants that keep the meter honest.

The headline test is ``test_child_env_strips_every_anthropic_credential``. Anthropic's
docs say of ``ANTHROPIC_API_KEY``: "In non-interactive mode (-p), the key is always used
when present." That key IS in this platform's .env and therefore in every container's
environment, and ``subprocess`` inherits the parent environment by default — so without
the scrub, the toggle would bill API credits while the UI said "subscription", with
nothing anywhere reporting it. Everything else here defends the same claim.
"""
from __future__ import annotations

import json
from unittest import mock

import pytest

from app import claude_subscription as cs


# ── The billing invariant ─────────────────────────────────────────────────────
def test_child_env_strips_every_anthropic_credential(monkeypatch):
    """No ANTHROPIC_* credential may reach the CLI — it would outrank the token."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-live-key")
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "bearer-gateway")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://proxy.internal")
    monkeypatch.setenv("ANTHROPIC_MODEL", "claude-3-haiku")
    monkeypatch.setenv("CLAUDE_CODE_USE_BEDROCK", "1")
    monkeypatch.setenv("PATH", "/usr/bin")  # an unrelated var must survive

    env = cs.child_env("oauth-tok", "/tmp/home")

    leaked = [k for k in env if k.startswith("ANTHROPIC_")]
    assert leaked == [], f"these would bill API credits: {leaked}"
    assert "CLAUDE_CODE_USE_BEDROCK" not in env
    assert env["CLAUDE_CODE_OAUTH_TOKEN"] == "oauth-tok"
    assert env["PATH"] == "/usr/bin"          # not a scorched-earth env
    # A throwaway config dir: no keychain / stored /login to fall back on either,
    # so the OAuth token is the ONLY credential the child possesses.
    assert env["HOME"] == "/tmp/home"
    assert env["CLAUDE_CONFIG_DIR"].startswith("/tmp/home")


def test_scrub_is_a_prefix_rule_not_a_fixed_blocklist(monkeypatch):
    """A NEW ANTHROPIC_* var must be excluded without anyone updating _SCRUB."""
    monkeypatch.setenv("ANTHROPIC_SOMETHING_INVENTED_TOMORROW", "sk-whatever")
    env = cs.child_env("tok", "/tmp/h")
    assert [k for k in env if k.startswith("ANTHROPIC_")] == []


def test_error_str_carries_a_stable_machine_readable_prefix():
    """The HTTP layer sees a flattened string, not the exception — it needs a key.

    Sniffing the message for English ("usage limit") missed cli_missing and auth.
    """
    exc = cs.SubscriptionError("rate_limit", "resets at 4:15pm")
    assert cs.SubscriptionError.PREFIX in str(exc)
    assert "claude_subscription[rate_limit]" in str(exc)


def test_refuses_to_run_without_a_token(monkeypatch):
    """Fail closed. Running tokenless would let the CLI find some other credential."""
    monkeypatch.setattr(cs.settings, "claude_code_oauth_token", "", raising=False)
    monkeypatch.setattr(cs, "cli_path", lambda: "/usr/local/bin/claude")

    with mock.patch("subprocess.run") as run, cs.allow():
        with pytest.raises(cs.SubscriptionError) as exc:
            cs.chat({"model": "opus", "api_key": ""}, "sys", "user", want_json=False)

    assert exc.value.kind == "not_configured"
    run.assert_not_called()  # never even spawned — no chance to grab a stray key


def test_refuses_to_run_without_the_cli(monkeypatch):
    monkeypatch.setattr(cs, "cli_path", lambda: None)
    with cs.allow(), pytest.raises(cs.SubscriptionError) as exc:
        cs.chat({"model": "opus", "api_key": "tok"}, "sys", "user", want_json=False)
    assert exc.value.kind == "cli_missing"


# ── Human-triggered only ──────────────────────────────────────────────────────
def test_background_callers_are_refused(monkeypatch):
    """Celery never opens the lane, so an auto-fired alert can't burn the plan."""
    monkeypatch.setattr(cs, "cli_path", lambda: "/usr/local/bin/claude")

    with mock.patch("subprocess.run") as run:          # no cs.allow() → background
        with pytest.raises(cs.SubscriptionError) as exc:
            cs.chat({"model": "opus", "api_key": "tok"}, "sys", "user", want_json=False)

    assert exc.value.kind == "background"
    run.assert_not_called()


def test_allow_is_scoped_to_its_context():
    assert cs.is_allowed() is False
    with cs.allow():
        assert cs.is_allowed() is True
    assert cs.is_allowed() is False, "the lane must not leak past the request"


# ── The human/background lane split ───────────────────────────────────────────
def test_background_document_calls_fall_back_to_the_alert_profile(monkeypatch):
    """Celery's auto-fire alert must keep its branded .docx when the toggle is on.

    Without this split, enrich_tasks → run_and_store → _llm_spec would hit the
    subscription, raise SubscriptionError("background"), and every automatic alert
    would silently lose its .docx and degrade to a plain one.
    """
    from app import llm

    profiles = {
        "document": {"provider": cs.PROVIDER, "model": "claude-opus-4-8", "api_key": "tok", "endpoint": ""},
        "alert": {"provider": "deepseek", "model": "deepseek-chat", "api_key": "", "endpoint": ""},
    }
    monkeypatch.setattr(llm, "resolve_profile", lambda p: profiles[p])

    # Background (no allow()) → the alert profile, so the .docx still gets built.
    assert llm.resolve_document_profile()["provider"] == "deepseek"

    # Human-triggered → the subscription, as configured.
    with cs.allow():
        assert llm.resolve_document_profile()["provider"] == cs.PROVIDER


# ── The envelope ──────────────────────────────────────────────────────────────
def _envelope(**over) -> str:
    return json.dumps({
        "type": "result", "subtype": "success", "is_error": False,
        "result": '{"headline":"X","sections":[]}',
        "usage": {"input_tokens": 10, "output_tokens": 5},
        "total_cost_usd": 0.0, "session_id": "s1",
        **over,
    })


def test_envelope_is_unwrapped_not_parsed_as_the_answer():
    """CLI stdout is an envelope; the reply is in `.result`.

    Feeding stdout straight to llm._extract_json would 'succeed' (the envelope is
    valid JSON), produce a dict with no headline, and surface as the mystery error
    'LLM did not return a valid spec'.
    """
    text, tokens, cost = cs._parse_envelope(_envelope())
    assert json.loads(text)["headline"] == "X"   # the INNER payload
    assert tokens == 15
    assert cost == 0.0


def test_envelope_error_raises():
    with pytest.raises(cs.SubscriptionError):
        cs._parse_envelope(_envelope(subtype="error", is_error=True, result="boom"))


def test_non_json_stdout_raises_protocol():
    with pytest.raises(cs.SubscriptionError) as exc:
        cs._parse_envelope("Usage: claude [options]")
    assert exc.value.kind == "protocol"


def test_usage_limit_stderr_is_classified_as_rate_limit():
    assert cs._classify("Claude AI usage limit reached. Resets at 4:15pm") == "rate_limit"
    assert cs._classify("401 Unauthorized") == "auth"


# ── The invocation ────────────────────────────────────────────────────────────
def test_invocation_is_hermetic_and_toolless(monkeypatch):
    """No tools, one turn, and a cwd that can't leak this repo's CLAUDE.md.

    Without --bare (which cannot read the OAuth token) the CLI walks UP from cwd
    discovering CLAUDE.md / .claude/settings.json. From /app that would graft this
    repo's agent instructions onto a client deliverable's system prompt.
    """
    monkeypatch.setattr(cs, "cli_path", lambda: "/usr/local/bin/claude")
    captured: dict = {}

    def fake_run(cmd, **kw):
        captured["cmd"] = cmd
        captured["kw"] = kw
        return mock.Mock(returncode=0, stdout=_envelope(), stderr="")

    with mock.patch("subprocess.run", side_effect=fake_run), cs.allow():
        cs.chat({"model": "claude-opus-4-8", "api_key": "tok"}, "SYS", "USER", want_json=True)

    cmd = captured["cmd"]
    assert cmd[1:3] == ["-p", "USER"]
    assert "--output-format" in cmd and "json" in cmd
    assert cmd[cmd.index("--model") + 1] == "claude-opus-4-8"
    # "*" removes every tool from the model's context.
    assert cmd[cmd.index("--disallowedTools") + 1] == "*"
    assert cmd[cmd.index("--max-turns") + 1] == "1"
    # --system-prompt REPLACES the coding-agent prompt (not --append-system-prompt).
    assert cmd[cmd.index("--system-prompt") + 1].startswith("SYS")
    assert "--bare" not in cmd, "bare mode skips OAuth reads — it cannot use the subscription"

    cwd = captured["kw"]["cwd"]
    assert cwd and cwd != "/app"
    assert [k for k in captured["kw"]["env"] if k.startswith("ANTHROPIC_")] == []
