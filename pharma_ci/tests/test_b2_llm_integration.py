"""P5-B2 integration — real classify_json → OpenAI-SDK → HTTP → parse → persist, against a STUB model.

The injectable-seam unit test (test_onboarding_generate) mocks classify; this exercises the REAL
path: draft_config → app.llm.classify_json → _chat_json → the OpenAI SDK client (base_url pointed at an
in-process stub serving the OpenAI chat-completions API) → JSON parse → persist_drafts → config_drafts.
Proves the LLM plumbing B2 relies on actually works end-to-end with a model responding — the closest
to "real LLM generation" achievable without cloud keys / a live Ollama. Self-cleaning; stub is
local-only + torn down.

    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_b2_llm_integration.py
"""
from __future__ import annotations

import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

from sqlalchemy import text

from app import config_drafts, llm, onboarding_generate
from app.database import SessionLocal
from app.models.therapy_area import TherapyArea

FAILURES: list[str] = []
_IND = "ZZB2"
_DRAFT = {
    "synonyms": ["stub-syndrome", "STUBD"],
    "keyword_rules": [{"tab": "asset", "terms": {"indication": ["STUBD"]}, "priority": "high"}],
    "competitors": ["StubCo", "FakePharma"],
}


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


class _Stub(BaseHTTPRequestHandler):
    def do_POST(self):  # noqa: N802 — the OpenAI SDK POSTs to {base_url}/chat/completions
        length = int(self.headers.get("content-length", 0) or 0)
        self.rfile.read(length)
        body = json.dumps({
            "id": "stub", "object": "chat.completion", "model": "stub",
            "choices": [{"index": 0, "message": {"role": "assistant", "content": json.dumps(_DRAFT)},
                         "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 20, "total_tokens": 30},
        }).encode()
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_a):  # silence
        return


def main() -> int:
    srv = HTTPServer(("127.0.0.1", 0), _Stub)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    orig_resolve = llm.resolve_profile
    # ollama provider → _profile_enabled True with no key; endpoint → our stub (OpenAI-compatible).
    llm.resolve_profile = lambda profile: {
        "provider": "ollama", "model": "stub", "api_key": "", "endpoint": f"http://127.0.0.1:{port}/v1",
    }
    db = SessionLocal()
    try:
        db.add(TherapyArea(key=_IND, label="ZZ b2", position=860, enabled=False))
        db.commit()

        # ── the REAL classify path (no injected stub) ──
        raw = llm.classify_json("sys", "user")
        check("classify_json does a real HTTP roundtrip + parses the model JSON",
              raw.get("competitors") == ["StubCo", "FakePharma"], str(raw)[:80])

        drafted = onboarding_generate.draft_config(db, _IND)  # real classify under the hood
        check("draft_config parses synonyms from the live model response",
              drafted["synonyms"] == ["stub-syndrome", "STUBD"], str(drafted["synonyms"]))
        check("draft_config keeps the model's keyword_rules + competitors",
              len(drafted["keyword_rules"]) == 1 and drafted["competitors"] == ["StubCo", "FakePharma"], "")

        ids = onboarding_generate.persist_drafts(db, _IND, drafted)
        db.commit()
        check("persist_drafts lands all three kinds from the live generation",
              set(ids) == {"synonyms", "keyword_rules", "competition_groups"}, str(sorted(ids)))
        kinds = {d.kind for d in config_drafts.list_drafts(db, _IND, status="draft")}
        check("drafts persisted (status=draft, nothing live)",
              {"synonyms", "keyword_rules", "competition_groups"} <= kinds, str(sorted(kinds)))
    finally:
        llm.resolve_profile = orig_resolve
        srv.shutdown()
        db.execute(text("DELETE FROM config_drafts WHERE indication_key = :k"), {"k": _IND})
        db.execute(text("DELETE FROM therapy_areas WHERE key = :k"), {"k": _IND})
        db.commit()
        db.close()

    print()
    if FAILURES:
        print(f"RESULT: FAIL ({len(FAILURES)} failing): {', '.join(FAILURES)}")
        return 1
    print("RESULT: PASS — B2 real LLM path: classify_json→OpenAI-SDK→HTTP→parse and draft_config→"
          "persist_drafts work end-to-end against a stub model (P5-B2 integration)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
