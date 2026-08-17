"""F2 hardcode-leak linter (scaling plan) — keep indications de-hardcoded.

The forcing function for the "config, not code" invariant: it FAILS (exit 1) when a
LIVE code string enumerates 2+ of the seeded indication keys (MASH/AUD/ALD) — the
dangerous class (a gate, an enum, or a prompt that bakes the indication list into
code) — anywhere outside the sanctioned seed/fallback sites. A single mention in a
docstring or comment is fine; only multi-key STRING literals in live code are flagged
(via AST, excluding docstrings).

Once the de-hardcode is complete this stays green; a future engineer who reintroduces
a `{"MASH","AUD","ALD"}` gate trips it in CI rather than shipping a re-hardcode.

Run:  python scripts/lint_indication_hardcodes.py
"""
from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KEYS = ("MASH", "AUD", "ALD")
_KEY_RE = {k: re.compile(rf"\b{k}\b") for k in KEYS}

# The de-hardcode design permits the indication list to appear ONLY as an explicit
# seed or empty-registry fallback. These files own those literals; everything else
# must read the registry (app.indications) instead.
ALLOW_FILES = {
    "app/indications.py",               # FALLBACK_QUERIES / FALLBACK_TERMS / RESERVED
    "app/materiality.py",               # INDICATION_TERMS fallback
    "app/clinicaltrials_landscape.py",  # INDICATION_QUERIES seed/fallback
    "app/skills_runtime.py",            # _INDICATIONS offline fallback
    "app/llm.py",                       # _DEFAULT_TRACKED_AREAS fallback
    # KNOWN_FEEDS — the LEGACY single-valued routing gate. `_feed_keys_for_source` reads the
    # authoritative N:M `source_feeds` plane first and only falls back to this when a source has
    # no link rows yet, so it is a fallback in the same sense as the entries above. It is
    # allowlisted rather than ignored: measured on production 2026-08-17, 257 of 3,402 sources
    # still have no source_feeds row and reach this gate, and 4 of them match no key at all and
    # therefore route nowhere. Delete the gate once that number is zero.
    "crawler/spiders/listing_spider.py",
    # Both surfaced only once rule (b) below existed — they are collection literals, which the
    # old detector was structurally unable to see. Both are genuine registry-unavailable
    # fallbacks, in the same sense as the entries above, and REMOVING them would be worse than
    # keeping them: the caller would get an empty vocabulary instead of a degraded one.
    "app/screening/model.py",           # FALLBACK_INDICATIONS, "when the registry is empty"
    "workers/enrich_tasks.py",          # except-branch fallback, logs "registry unavailable"
}
# NB the shared hazard these fallbacks encode: every one of them degrades to MASH/AUD/ALD only.
# If the therapy_areas read ever fails, the other ten live indications silently vanish rather
# than erroring — the same root as "a fresh init reproduces only 3 indications".
# `crawler` was NOT scanned until 2026-08-17, which is exactly where the one surviving live gate
# lives — so this linter reported PASS while KNOWN_FEEDS was in use. A blind spot in the check
# that exists to prevent re-hardcoding is worse than no check, because it is trusted.
SCAN_DIRS = ("app", "workers", "crawler")


def _keys_in(s: str) -> set[str]:
    up = s.upper()
    return {k for k, rx in _KEY_RE.items() if rx.search(up)}


def _docstring_node_ids(tree: ast.AST) -> set[int]:
    ids: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            body = getattr(node, "body", None)
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
                    and isinstance(body[0].value.value, str):
                ids.add(id(body[0].value))
    return ids


def scan_file(path: Path) -> list[tuple[int, list[str], str]]:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except SyntaxError:
        return []
    docstrings = _docstring_node_ids(tree)
    out: list[tuple[int, list[str], str]] = []
    for node in ast.walk(tree):
        # (a) two or more keys inside ONE string — e.g. "MASH and AUD only".
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings:
            found = _keys_in(node.value)
            if len(found) >= 2:
                snippet = " ".join(node.value.split())[:70]
                out.append((node.lineno, sorted(found), snippet))
        # (b) a COLLECTION of single-key strings — ("MASH", "AUD", "ALD"). This was the whole
        # point of the linter and it could not see it: each element is its own Constant holding
        # exactly one key, so rule (a) scores 1 and never fires. Every real hardcode in this
        # repo takes this shape — `KNOWN_FEEDS = (...)`, `return {"MASH", "AUD", "ALD"}` — so
        # the check passed for months while the gates it forbids were live.
        elif isinstance(node, (ast.Tuple, ast.List, ast.Set)):
            found: set[str] = set()
            for el in node.elts:
                if isinstance(el, ast.Constant) and isinstance(el.value, str):
                    found |= _keys_in(el.value)
            if len(found) >= 2:
                out.append((node.lineno, sorted(found),
                            "collection literal enumerating the indication list"))
    return out


def main() -> int:
    violations: list[str] = []
    scanned = 0
    for d in SCAN_DIRS:
        for path in sorted((ROOT / d).rglob("*.py")):
            rel = path.relative_to(ROOT).as_posix()
            if rel in ALLOW_FILES or "__pycache__" in rel:
                continue
            scanned += 1
            for lineno, found, snippet in scan_file(path):
                violations.append(f"  {rel}:{lineno}  [{','.join(found)}]  {snippet!r}")
    print(f"lint_indication_hardcodes: scanned {scanned} files in {SCAN_DIRS}; "
          f"allowlisted seed/fallback files: {len(ALLOW_FILES)}.")
    if violations:
        print(f"FAIL — {len(violations)} live multi-indication literal(s) (re-hardcode risk):")
        print("\n".join(violations))
        print("\nFix: read the registry via app.indications, or (if a genuine seed/fallback) "
              "add the file to ALLOW_FILES with a justification.")
        return 1
    print("PASS — no live code enumerates the indication list outside seed/fallback.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
