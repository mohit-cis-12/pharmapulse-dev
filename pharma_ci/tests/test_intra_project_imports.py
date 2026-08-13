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

#: (module, name, importing file, lineno) for every `from app.x import y`.
SYMBOLS: list[tuple[str, str, 'Path', int]] = []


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


def _module_path(dotted: str) -> Path | None:
    """The .py file backing ``a.b.c``, if it is a module (not a package)."""
    p = ROOT.joinpath(*dotted.split(".")).with_suffix(".py")
    return p if p.is_file() else None


_NAMES_CACHE: dict[str, set[str] | None] = {}


def _module_names(dotted: str) -> set[str] | None:
    """Top-level names a module defines or re-exports, or None if it cannot be read.

    Over-permissive on purpose: it walks the whole tree rather than module scope only, so a name
    defined inside a ``try:`` or an ``if`` still counts. The goal is to catch a name that is
    plainly absent — a rename that left a caller behind — not to police scoping.
    """
    if dotted in _NAMES_CACHE:
        return _NAMES_CACHE[dotted]
    path = _module_path(dotted)
    if path is None:
        _NAMES_CACHE[dotted] = None
        return None
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    except SyntaxError:
        _NAMES_CACHE[dotted] = None
        return None
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name):
                    names.add(t.id)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names.add(node.target.id)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                names.add(alias.asname or alias.name.split(".")[0])
    _NAMES_CACHE[dotted] = names
    return names


#: Names that are always available even though nothing in the file binds them.
_ALWAYS_BOUND = frozenset(dir(__builtins__) if isinstance(__builtins__, dict) is False else __builtins__) | {
    "__name__", "__file__", "__doc__", "__package__", "__spec__", "__loader__", "__builtins__",
}


#: Nodes that open a new Python scope. Their BODY is not part of the enclosing scope.
_SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)


def _args_of(node: ast.AST) -> set[str]:
    """Parameter names of a def or a lambda."""
    a = getattr(node, "args", None)
    if not isinstance(a, ast.arguments):
        return set()
    return {
        arg.arg
        for arg in [*a.posonlyargs, *a.args, *a.kwonlyargs, a.vararg, a.kwarg]
        if arg is not None
    }


def _bound_names(node: ast.AST) -> set[str]:
    """Every name bound anywhere in a subtree — assignments, params (including `lambda` params),
    imports, `for`/`with`/`except` targets, walrus, comprehension targets, and nested def/class
    names.

    Deliberately OVER-permissive for the FUNCTION-level pass: it does not model scoping, it just
    asks "is this name bound *somewhere* in here?". A gate that reports a name Python would
    actually resolve is a gate someone switches off, so ambiguity resolves in favour of "bound".
    Missing `lambda` params here was worth 39 false positives on the first run — every one of them
    a `key=lambda t: …` sort key.
    """
    out: set[str] = set()
    for n in ast.walk(node):
        if isinstance(n, ast.Name) and isinstance(n.ctx, (ast.Store, ast.Del)):
            out.add(n.id)
        elif isinstance(n, _SCOPES):
            out.add(getattr(n, "name", ""))      # Lambda has no .name
            out |= _args_of(n)
        elif isinstance(n, (ast.Import, ast.ImportFrom)):
            for alias in n.names:
                out.add(alias.asname or alias.name.split(".")[0])
        elif isinstance(n, (ast.Global, ast.Nonlocal)):
            out.update(n.names)
        elif isinstance(n, ast.ExceptHandler) and n.name:
            out.add(n.name)
    out.discard("")
    return out


def _iter_same_scope(node: ast.AST):
    """Walk a subtree WITHOUT descending into nested scopes. A nested scope is yielded (so its
    name is visible) but its body and parameters are not."""
    for child in ast.iter_child_nodes(node):
        yield child
        if not isinstance(child, _SCOPES):
            yield from _iter_same_scope(child)


def _module_scope_names(tree: ast.Module) -> set[str]:
    """Names bound at MODULE scope only.

    This must be strict, unlike :func:`_bound_names`. The first version of this gate reused the
    permissive walk for the module too, which swept in every function's parameters as though they
    were globals — and that is precisely why it failed to catch the bug it was written for:
    ``feed_key`` is a parameter of ``_alert_exists``, so a permissive module scan declares it bound
    and the unbound read three functions away goes unreported.
    """
    out: set[str] = set()
    for n in _iter_same_scope(tree):
        if isinstance(n, ast.Name) and isinstance(n.ctx, (ast.Store, ast.Del)):
            out.add(n.id)
        elif isinstance(n, _SCOPES):
            out.add(getattr(n, "name", ""))      # the def's NAME is global; its params are not
        elif isinstance(n, (ast.Import, ast.ImportFrom)):
            for alias in n.names:
                out.add(alias.asname or alias.name.split(".")[0])
        elif isinstance(n, ast.Global):
            out.update(n.names)
        elif isinstance(n, ast.ExceptHandler) and n.name:
            out.add(n.name)
    out.discard("")
    return out


def _unbound_names(path: Path) -> list[tuple[str, str, int]]:
    """(function, name, lineno) for names a function READS but nothing binds.

    This is the check that would have caught the ``NameError`` at ``app/api/feed.py:373`` —
    ``_alert_exists(feed_key)`` inside a function whose parameter is named ``indication``.
    ``feed_key`` is a parameter of the *called* function, so it reads fine and resolves to nothing.
    The import gates above could not see it: the module imported cleanly and the name was not an
    import. It surfaced only as a 500 on every feed request, on a branch whose deploy we had
    already called green because we verified it with database scripts instead of a browser.
    """
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    except SyntaxError:
        return []
    # A star-import can inject arbitrary names; the file is unanalysable, so skip it entirely.
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom) and any(a.name == "*" for a in n.names):
            return []
    module_names = _module_scope_names(tree)
    out: list[tuple[str, str, int]] = []
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        # Enclosing-scope names: a closure legitimately reads its parent function's locals, so
        # every ancestor def contributes. Cheap over-approximation — all defs that CONTAIN this one.
        enclosing: set[str] = set()
        for outer in ast.walk(tree):
            if isinstance(outer, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) \
                    and outer is not fn and any(d is fn for d in ast.walk(outer)):
                enclosing |= _bound_names(outer)
        bound = _bound_names(fn) | enclosing | module_names | _ALWAYS_BOUND
        for n in ast.walk(fn):
            if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load) and n.id not in bound:
                out.append((fn.name, n.id, n.lineno))
    return out


#: Comprehensions carry their own scope AND bind their targets before the element expression is
#: evaluated — so `{fk: f(rs) for fk, rs in items}` lexically READS fk/rs on the line above the
#: one that WRITES them, while being perfectly correct. Treating them as ordinary statements
#: produced 131 false positives on this codebase, every one of them this exact shape.
_COMPREHENSIONS = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)


def _own_scope_nodes(fn: ast.AST):
    """Nodes in this function's OWN scope, for line-ordering analysis.

    Stops at nested defs/lambdas (a name they read resolves when THEY run) and at
    comprehensions (their own scope, and their binding order is not their line order). The cost
    is that a genuine use-before-assign *inside* a comprehension goes unreported; that is the
    right trade for a gate, where one false positive costs more than one missed catch.
    """
    def walk(node):
        for child in ast.iter_child_nodes(node):
            yield child
            if not isinstance(child, _SCOPES + _COMPREHENSIONS):
                yield from walk(child)
    return list(walk(fn))


def _use_before_assign(path: Path) -> list[tuple[str, str, int, int]]:
    """(function, name, load_line, first_store_line) for a local READ before its first write.

    The pass above only catches names bound *nowhere*, which is a strictly weaker check than it
    looks: a name assigned forty lines further down the same function satisfies it and still
    raises ``NameError`` at runtime. That gap bit immediately — a drop-audit call was written to
    reference ``rule_matches``, which is real, is local, and is assigned well after the line that
    read it.

    Conservative by construction, because a noisy gate gets switched off:
      * parameters, globals/nonlocals, closure and module names are never flagged;
      * a read inside a nested def/lambda is skipped (deferred execution);
      * a read inside a loop that also writes the name is skipped — that is the legitimate
        "use the previous iteration's value" shape.
    """
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    except SyntaxError:
        return []
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom) and any(a.name == "*" for a in n.names):
            return []
    module_names = _module_scope_names(tree)
    out: list[tuple[str, str, int, int]] = []

    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        own = _own_scope_nodes(fn)
        skip = _args_of(fn) | module_names | _ALWAYS_BOUND
        for n in own:
            if isinstance(n, (ast.Global, ast.Nonlocal)):
                skip.update(n.names)
        # Every enclosing def contributes its names (closures read them legitimately).
        for outer in ast.walk(tree):
            if isinstance(outer, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) \
                    and outer is not fn and any(d is fn for d in ast.walk(outer)):
                skip |= _bound_names(outer)

        stores: dict[str, int] = {}
        loads: dict[str, int] = {}
        for n in own:
            if isinstance(n, ast.Name) and isinstance(n.ctx, (ast.Store, ast.Del)):
                stores[n.id] = min(stores.get(n.id, 10**9), n.lineno)
            elif isinstance(n, (ast.Import, ast.ImportFrom)):
                for alias in n.names:
                    nm = alias.asname or alias.name.split(".")[0]
                    stores[nm] = min(stores.get(nm, 10**9), n.lineno)
            elif isinstance(n, ast.ExceptHandler) and n.name:
                stores[n.name] = min(stores.get(n.name, 10**9), n.lineno)
            elif isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load):
                loads[n.id] = min(loads.get(n.id, 10**9), n.lineno)

        # Loops that write a name: any read lexically inside one is legitimate.
        looped: dict[str, list[tuple[int, int]]] = {}
        for n in own:
            if isinstance(n, (ast.For, ast.AsyncFor, ast.While)):
                span = (n.lineno, getattr(n, "end_lineno", n.lineno))
                for inner in ast.walk(n):
                    if isinstance(inner, ast.Name) and isinstance(inner.ctx, ast.Store):
                        looped.setdefault(inner.id, []).append(span)

        for name, load_line in loads.items():
            if name in skip or name not in stores:
                continue
            if load_line >= stores[name]:
                continue
            if any(lo <= load_line <= hi for lo, hi in looped.get(name, ())):
                continue
            out.append((fn.name, name, load_line, stores[name]))
    return out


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
                for alias in node.names:
                    if alias.name != "*":
                        SYMBOLS.append((node.module, alias.name, path, node.lineno))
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

    # Second pass: a module can exist while the NAME imported from it does not — which is what a
    # rename leaves behind, and it fails at import time exactly like a missing module.
    for module, name, path, lineno in SYMBOLS:
        names = _module_names(module)
        if names is not None and name not in names:
            broken.append(
                f"{path.relative_to(ROOT)}:{lineno} imports {name!r} from {module!r} — "
                "module exists, name does not"
            )

    # Third pass: a name a function READS that nothing anywhere binds. Same failure mode as the
    # two above — it explodes at runtime on a branch the local suite called green — but it needs
    # no import to be involved at all.
    unbound: list[str] = []
    for path in sorted(files):
        for fn_name, name, lineno in _unbound_names(path):
            unbound.append(
                f"{path.relative_to(ROOT)}:{lineno} {fn_name}() reads {name!r} — nothing binds it"
            )
        # Fourth pass: bound, but not YET. "Nothing binds it" is weaker than it looks — a name
        # assigned further down the same function passes that check and still raises NameError.
        for fn_name, name, load_line, store_line in _use_before_assign(path):
            unbound.append(
                f"{path.relative_to(ROOT)}:{load_line} {fn_name}() reads {name!r} before it is "
                f"assigned (first assignment is line {store_line})"
            )

    src = "git-tracked files" if _TRACKED is not None else "the working tree (git unavailable)"
    print(f"  scanned {len(files)} files, {checked} imports + {len(SYMBOLS)} names, resolved against {src}")
    if broken:
        print(f"\n  [FAIL] {len(broken)} unresolvable import(s):")
        for b in broken:
            print(f"    {b}")
        print("\n  A module referenced here does not exist on this branch. The usual cause is a\n"
              "  file carried over from another branch that depends on that branch's feature.")
    if unbound:
        print(f"\n  [FAIL] {len(unbound)} unbound name(s):")
        for u in unbound:
            print(f"    {u}")
        print("\n  This name resolves to nothing at runtime and raises NameError on the line that\n"
              "  reads it. The usual cause is a rename, or a copied call site whose surrounding\n"
              "  function names its parameter differently.")
    if broken or unbound:
        return 1
    print("  [PASS] every intra-project import resolves, and no function reads an unbound name")
    return 0


if __name__ == "__main__":
    sys.exit(main())
