"""Every intra-project import resolves to a module that actually exists on this branch.

Written after a staging deploy failed with ``ModuleNotFoundError: No module named
'app.agent_context'``. The cause was a file ported from another branch that imported a module
belonging to that branch's feature — so it was fine there, and broken here. The local suite was
green, the frontend built, and the API still died the moment the container came up.

Why the existing gates missed it:

* ``test_app_routes_load`` imports the real app and WOULD have caught it, but it is not in this
  branch's suite — and it cannot run on a bare CI runner anyway, because importing the app pulls
  in optional third-party packages (python-pptx, and friends) that are deliberately absent.
* Every other test imports only the narrow module it exercises, so a broken import three files
  away is invisible.

This check is deliberately STATIC: it parses the AST and asks "is there a file behind this
import?", which needs no dependencies, no database and no network. It cannot tell you the app
boots — but it does tell you no module is missing, which is the failure that actually bit.

    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_intra_project_imports.py
"""
from __future__ import annotations

import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

#: Top-level packages that live in this repo (as opposed to site-packages).
LOCAL_ROOTS = ("app", "workers", "crawler", "scripts")

#: Directories that are not shipped code.
SKIP_DIRS = {".venv", "__pycache__", "node_modules", ".git", "tests", "alembic"}


def _tracked_files() -> set[str] | None:
    """Repo-relative paths git knows about, or None if git is unavailable.

    Resolution is against GIT, not the working tree, because that is what gets deployed. An
    untracked module satisfies an import locally and then vanishes on the box — which is a
    strictly nastier version of the bug this file exists to catch, since the local run goes
    green. (Concretely: `app/agent_nominate.py` sat untracked in the tree during the incident.)
    """
    import subprocess
    try:
        out = subprocess.run(
            ["git", "ls-files"], cwd=ROOT.parent, capture_output=True, text=True, timeout=60,
        )
        if out.returncode != 0 or not out.stdout.strip():
            return None
    except Exception:  # noqa: BLE001 — no git in the image; fall back to the filesystem
        return None
    prefix = ROOT.name + "/"
    return {
        line[len(prefix):] for line in out.stdout.splitlines()
        if line.startswith(prefix)
    }


_TRACKED = _tracked_files()


def _module_exists(dotted: str) -> bool:
    """True if ``a.b.c`` maps to a module that will exist in a fresh checkout."""
    parts = dotted.split(".")
    if _TRACKED is not None:
        rel = "/".join(parts)
        return (
            f"{rel}.py" in _TRACKED
            or f"{rel}/__init__.py" in _TRACKED
            or any(t.startswith(rel + "/") for t in _TRACKED)
        )
    base = ROOT.joinpath(*parts)
    return base.with_suffix(".py").is_file() or (base / "__init__.py").is_file() or base.is_dir()


def _imports(path: Path) -> list[tuple[str, int]]:
    """(dotted module, lineno) for every intra-project import in one file."""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    except SyntaxError as exc:
        return [(f"<unparseable: {exc}>", getattr(exc, "lineno", 0) or 0)]
    out: list[tuple[str, int]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            # level>0 is a relative import; resolving those needs the package path, and this
            # codebase uses absolute imports throughout, so they are simply not our concern.
            if node.level == 0 and node.module and node.module.split(".")[0] in LOCAL_ROOTS:
                out.append((node.module, node.lineno))
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.split(".")[0] in LOCAL_ROOTS:
                    out.append((alias.name, node.lineno))
    return out


def main() -> int:
    files = [
        p for p in ROOT.rglob("*.py")
        if not (SKIP_DIRS & set(p.relative_to(ROOT).parts))
    ]
    broken: list[str] = []
    checked = 0
    for path in sorted(files):
        for dotted, lineno in _imports(path):
            if dotted.startswith("<unparseable"):
                broken.append(f"{path.relative_to(ROOT)}:{lineno} {dotted}")
                continue
            checked += 1
            if not _module_exists(dotted):
                broken.append(
                    f"{path.relative_to(ROOT)}:{lineno} imports {dotted!r} — no such module"
                )

    src = "git-tracked files" if _TRACKED is not None else "the working tree (git unavailable)"
    print(f"  scanned {len(files)} files, {checked} intra-project imports, resolved against {src}")
    if broken:
        print(f"\n  [FAIL] {len(broken)} unresolvable import(s):")
        for b in broken:
            print(f"    {b}")
        print("\n  A module referenced here does not exist on this branch. The usual cause is a\n"
              "  file carried over from another branch that depends on that branch's feature.")
        return 1
    print("  [PASS] every intra-project import resolves")
    return 0


if __name__ == "__main__":
    sys.exit(main())
