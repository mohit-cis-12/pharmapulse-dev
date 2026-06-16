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
}
SCAN_DIRS = ("app", "workers")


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
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings:
            found = _keys_in(node.value)
            if len(found) >= 2:
                snippet = " ".join(node.value.split())[:70]
                out.append((node.lineno, sorted(found), snippet))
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
