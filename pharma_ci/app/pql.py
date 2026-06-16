"""Pharma Query Language — one-line text queries over the screening engine (P089-S001 MVP).

PQL is the declarative way to ask the platform for rows. It does not query
anything itself: ``parse_pql`` compiles the text into the screening engine's
``ScreenRequest`` (app.screening.model), so every query inherits the engine's
schema validation, parameterized SQL compilation and row caps — an interface
over real machinery, not a parallel query path.

Grammar (MVP subset of the [[P089]] vision):

    query      := [entity] [clause ('and' clause)*] [order] [limit]
    entity     := 'trials' | 'investigators'            (default: trials)
    clause     := field op value
                | field 'in' '[' value (',' value)* ']'
    op         := '=' | '!=' | '>=' | '<=' | '>' | '<' | '~'   (~ = contains)
    order      := 'sort' field ('asc' | 'desc')
    limit      := 'limit' N                              (1..200, default 50)

Values: integers/floats are parsed as numbers; ISO dates (YYYY-MM-DD) stay
strings and are coerced by the screening compiler; everything else is a string.
Quote multi-word strings ("Madrigal Pharmaceuticals" or 'GLP-1 agonist').
Enum values with a fixed vocabulary (e.g. status) are matched case-insensitively
and canonicalized (status=recruiting → RECRUITING); dynamic vocab (indication,
from the therapy-area registry) is passed through as written — use the uppercase
keys (MASH, AUD, ...). Keywords, entity and field names are case-insensitive;
each field allows a subset of the ops — see GET /pql/help.

Examples:

    trials phase>=2 and indication=MASH and status=RECRUITING sort primary_completion_date asc
    investigators indication in [MASH] and trial_count>=3 sort centrality desc
    phase>=3 and moa_class~GLP
    trials sponsor~"Madrigal Pharmaceuticals" and primary_completion_date<=2026-12-31 limit 10
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from app.screening.model import (
    SCHEMAS,
    FieldSpec,
    FilterGroup,
    Predicate,
    ScreenRequest,
    SortSpec,
)

# PQL surface operator → engine op (Predicate.op vocabulary).
OPS: dict[str, str] = {
    "=": "eq",
    "!=": "neq",
    ">=": "gte",
    "<=": "lte",
    ">": "gt",
    "<": "lt",
    "~": "contains",
    "in": "in",
}
_SYMBOL: dict[str, str] = {engine: sym for sym, engine in OPS.items()}

# 'trials'/'trial' → 'trial', etc. — derived from the schema registry so a new
# screener entity is queryable the moment it is registered in SCHEMAS.
_ENTITY_BY_KEYWORD: dict[str, str] = {}
for _e in SCHEMAS:
    _ENTITY_BY_KEYWORD[_e] = _e
    _ENTITY_BY_KEYWORD[_e + "s"] = _e

# ScreenRequest's own limit bounds (ge=1, le=200) — enforced here too so the
# error carries a query position instead of a pydantic stack.
_LIMIT_MIN, _LIMIT_MAX = 1, 200

EXAMPLES: list[str] = [
    "trials phase>=2 and indication=MASH and status=RECRUITING sort primary_completion_date asc",
    "investigators indication in [MASH] and trial_count>=3 sort centrality desc",
    "phase>=3 and moa_class~GLP",
    'trials sponsor~"Madrigal Pharmaceuticals" and primary_completion_date<=2026-12-31 limit 10',
    "investigators name~smith and max_phase>=3 sort trial_count desc",
]


class PqlError(Exception):
    """A PQL query failed to parse or validate.

    ``position`` is the 0-based character offset into the query string where
    the offending token starts — surfaces can point an editor caret at it.
    """

    def __init__(self, message: str, position: int) -> None:
        super().__init__(f"{message} (position {position})")
        self.message = message
        self.position = position


# ── Tokenizer ───────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class _Token:
    kind: str  # word | string | op | lbracket | rbracket | comma | eof
    text: str
    pos: int


_TWO_CHAR_OPS = {"!=", ">=", "<="}
_ONE_CHAR_OPS = {"=", ">", "<", "~"}
_PUNCT = {"[": "lbracket", "]": "rbracket", ",": "comma"}
# Characters that end a bare word ('-' and '.' stay in: dates, decimals, names).
_WORD_BREAK = set("=!<>~[],\"'")
# Numbers only — deliberately excludes float's "nan"/"inf" spellings so bare
# words like nan stay strings.
_NUMERIC = re.compile(r"-?\d+(\.\d+)?([eE][+-]?\d+)?")
_INT = re.compile(r"-?\d+")


def _tokenize(q: str) -> list[_Token]:
    tokens: list[_Token] = []
    i, n = 0, len(q)
    while i < n:
        ch = q[i]
        if ch.isspace():
            i += 1
            continue
        if ch in "\"'":
            end = q.find(ch, i + 1)
            if end == -1:
                raise PqlError("Unterminated quoted string", i)
            tokens.append(_Token("string", q[i + 1:end], i))
            i = end + 1
            continue
        if q[i:i + 2] in _TWO_CHAR_OPS:
            tokens.append(_Token("op", q[i:i + 2], i))
            i += 2
            continue
        if ch in _ONE_CHAR_OPS:
            tokens.append(_Token("op", ch, i))
            i += 1
            continue
        if ch in _PUNCT:
            tokens.append(_Token(_PUNCT[ch], ch, i))
            i += 1
            continue
        if ch == "!":
            raise PqlError("Unexpected '!' (did you mean '!=' ?)", i)
        j = i
        while j < n and not q[j].isspace() and q[j] not in _WORD_BREAK:
            j += 1
        tokens.append(_Token("word", q[i:j], i))
        i = j
    tokens.append(_Token("eof", "end of query", n))
    return tokens


def _describe(tok: _Token) -> str:
    return tok.text if tok.kind == "eof" else repr(tok.text)


def _scalar(tok: _Token) -> int | float | str:
    """A value token → int/float for numeric literals, else the raw string."""
    if tok.kind == "string":
        return tok.text
    if tok.kind != "word":
        raise PqlError(f"Expected a value, got {_describe(tok)}", tok.pos)
    if _INT.fullmatch(tok.text):
        return int(tok.text)
    if _NUMERIC.fullmatch(tok.text):
        return float(tok.text)
    return tok.text


def _check_value(spec: FieldSpec, value: int | float | str, pos: int) -> int | float | str:
    """Validate/canonicalize one scalar against the field's declared type.

    Catches type mistakes at parse time (with a position) instead of letting
    them surface later as positionless ScreenValidationErrors. Dates stay ISO
    strings — the screening compiler owns the date coercion.
    """
    if spec.type in ("number", "ordinal"):
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            raise PqlError(f"Field {spec.name!r} expects a number, got {value!r}", pos)
        if spec.type == "ordinal" and not isinstance(value, int):
            raise PqlError(
                f"Field {spec.name!r} expects an integer rank (e.g. {spec.name}>=2), got {value!r}", pos
            )
        return value
    if spec.type == "date":
        ok = isinstance(value, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", value)
        if not ok:
            raise PqlError(
                f"Field {spec.name!r} expects an ISO date (YYYY-MM-DD), got {value!r}", pos
            )
        return value
    if spec.type == "enum" and spec.values is not None:
        for v in spec.values:
            if str(value).lower() == v.lower():
                return v
        raise PqlError(
            f"{value!r} is not a valid value for {spec.name!r} (valid: {', '.join(spec.values)})", pos
        )
    return value if isinstance(value, str) else str(value)


# ── Parser ──────────────────────────────────────────────────────────────────

class _Parser:
    def __init__(self, q: str) -> None:
        self.tokens = _tokenize(q)
        self.i = 0

    def _peek(self) -> _Token:
        return self.tokens[self.i]

    def _next(self) -> _Token:
        tok = self.tokens[self.i]
        if tok.kind != "eof":
            self.i += 1
        return tok

    def _at_keyword(self, *keywords: str) -> bool:
        tok = self._peek()
        return tok.kind == "word" and tok.text.lower() in keywords

    def parse(self) -> ScreenRequest:
        # entity (optional, defaults to trial)
        entity, explicit = "trial", False
        tok = self._peek()
        if tok.kind == "word" and tok.text.lower() in _ENTITY_BY_KEYWORD:
            entity, explicit = _ENTITY_BY_KEYWORD[self._next().text.lower()], True
        schema = SCHEMAS[entity]

        # clauses, AND-joined (the engine's FilterGroup supports nesting/OR;
        # the MVP text grammar is a flat AND chain)
        predicates: list[Predicate] = []
        if self._peek().kind != "eof" and not self._at_keyword("sort", "limit"):
            predicates.append(self._clause(entity, schema, explicit))
            while self._at_keyword("and"):
                self._next()
                predicates.append(self._clause(entity, schema, explicit))

        sort = self._order(entity, schema) if self._at_keyword("sort") else []
        limit = self._limit() if self._at_keyword("limit") else None

        tok = self._peek()
        if tok.kind != "eof":
            raise PqlError(
                f"Unexpected {_describe(tok)} — expected 'and', 'sort', 'limit' or end of query",
                tok.pos,
            )
        return ScreenRequest(
            entity_type=entity,
            filter=FilterGroup(op="and", children=list(predicates)) if predicates else None,
            sort=sort,
            limit=50 if limit is None else limit,
        )

    def _clause(self, entity: str, schema: dict[str, FieldSpec], explicit: bool) -> Predicate:
        tok = self._next()
        if tok.kind != "word":
            raise PqlError(f"Expected a field name, got {_describe(tok)}", tok.pos)
        spec = schema.get(tok.text.lower())
        if spec is None:
            hint = "" if explicit else (
                " (queries default to 'trials'; start with "
                + " or ".join(f"'{e}s'" for e in SCHEMAS)
                + " to pick the entity)"
            )
            raise PqlError(
                f"Unknown field {tok.text!r} for entity {entity!r}."
                f" Valid fields: {', '.join(schema)}.{hint}",
                tok.pos,
            )

        op_tok = self._next()
        if op_tok.kind == "op":
            op = OPS[op_tok.text]
        elif op_tok.kind == "word" and op_tok.text.lower() == "in":
            op = "in"
        else:
            raise PqlError(
                f"Expected an operator (=, !=, >=, <=, >, <, ~, in) after {spec.name!r},"
                f" got {_describe(op_tok)}",
                op_tok.pos,
            )
        if op not in spec.ops:
            allowed = ", ".join(_SYMBOL.get(o, o) for o in spec.ops)
            raise PqlError(
                f"Operator {op_tok.text!r} not allowed on {spec.name!r} (allowed: {allowed})",
                op_tok.pos,
            )

        if op == "in":
            return Predicate(field=spec.name, op=op, value=self._value_list(spec))
        vtok = self._next()
        return Predicate(field=spec.name, op=op, value=_check_value(spec, _scalar(vtok), vtok.pos))

    def _value_list(self, spec: FieldSpec) -> list:
        tok = self._next()
        if tok.kind != "lbracket":
            raise PqlError(f"Expected '[' after 'in', got {_describe(tok)}", tok.pos)
        values: list = []
        while True:
            vtok = self._next()
            if vtok.kind not in ("word", "string"):
                raise PqlError(f"Expected a value inside [...], got {_describe(vtok)}", vtok.pos)
            values.append(_check_value(spec, _scalar(vtok), vtok.pos))
            sep = self._next()
            if sep.kind == "rbracket":
                return values
            if sep.kind != "comma":
                raise PqlError(f"Expected ',' or ']' in list, got {_describe(sep)}", sep.pos)

    def _order(self, entity: str, schema: dict[str, FieldSpec]) -> list[SortSpec]:
        self._next()  # 'sort'
        ftok = self._next()
        spec = schema.get(ftok.text.lower()) if ftok.kind == "word" else None
        if spec is None or not spec.sortable:
            sortable = ", ".join(n for n, s in schema.items() if s.sortable)
            raise PqlError(
                f"{_describe(ftok)} is not sortable for entity {entity!r} (sortable: {sortable})",
                ftok.pos,
            )
        dtok = self._next()
        if not (dtok.kind == "word" and dtok.text.lower() in ("asc", "desc")):
            raise PqlError(
                f"Expected 'asc' or 'desc' after 'sort {spec.name}', got {_describe(dtok)}",
                dtok.pos,
            )
        return [SortSpec(field=spec.name, dir=dtok.text.lower())]

    def _limit(self) -> int:
        self._next()  # 'limit'
        ntok = self._next()
        if ntok.kind != "word" or not _INT.fullmatch(ntok.text):
            raise PqlError(f"Expected a number after 'limit', got {_describe(ntok)}", ntok.pos)
        n = int(ntok.text)
        if not _LIMIT_MIN <= n <= _LIMIT_MAX:
            raise PqlError(f"limit must be between {_LIMIT_MIN} and {_LIMIT_MAX}, got {n}", ntok.pos)
        return n


def parse_pql(q: str) -> ScreenRequest:
    """Parse one PQL text query into a runnable ``ScreenRequest``.

    Raises ``PqlError`` (message + character position) on any syntax problem,
    unknown field/entity, disallowed op, or mistyped value. The returned
    request executes through ``app.screening.run.run_screen`` unchanged.
    """
    if not q or not q.strip():
        raise PqlError("Empty query", 0)
    return _Parser(q).parse()


def help_payload() -> dict:
    """The PQL surface contract: per-entity fields+ops, grammar text, examples.

    ``values`` is the static vocab only — dynamic vocab (indication) is null
    here; GET /screen/schema/{entity_type} resolves it from the registry.
    """
    entities = {}
    for entity, schema in SCHEMAS.items():
        entities[entity] = {
            "keyword": entity + "s",
            "fields": [
                {
                    "name": spec.name,
                    "type": spec.type,
                    # only the ops PQL can express (between/exists have no MVP syntax)
                    "ops": [_SYMBOL[o] for o in spec.ops if o in _SYMBOL],
                    "sortable": spec.sortable,
                    "values": spec.values,
                }
                for spec in schema.values()
            ],
        }
    return {"entities": entities, "grammar": __doc__, "examples": list(EXAMPLES)}


if __name__ == "__main__":  # tests-by-construction: python -m app.pql
    import sys

    failures: list[str] = []
    passed: list[str] = []

    def check(desc: str, cond: bool) -> None:
        print(("ok    " if cond else "FAIL  ") + desc)
        (passed if cond else failures).append(desc)

    def rejects(q: str, fragment: str) -> None:
        """Assert the query raises PqlError mentioning ``fragment`` with a position."""
        try:
            parse_pql(q)
        except PqlError as exc:
            check(
                f"rejects {q!r} [{fragment}]",
                fragment.lower() in exc.message.lower() and exc.position >= 0,
            )
        else:
            check(f"rejects {q!r} [{fragment}]", False)

    # 1 — canonical trial query: entity, ops, typed values, sort
    r = parse_pql(EXAMPLES[0])
    check("trial query: entity", r.entity_type == "trial")
    check("trial query: 3 AND-joined predicates",
          r.filter is not None and r.filter.op == "and" and len(r.filter.children) == 3)
    p = r.filter.children[0]
    check("trial query: phase>=2 → gte int", (p.field, p.op, p.value) == ("phase", "gte", 2))
    check("trial query: sort", [(s.field, s.dir) for s in r.sort] == [("primary_completion_date", "asc")])
    check("trial query: default limit", r.limit == 50)

    # 2 — investigator entity + in-list
    r = parse_pql(EXAMPLES[1])
    check("investigator query: entity", r.entity_type == "investigator")
    p = r.filter.children[0]
    check("investigator query: in-list", (p.field, p.op, p.value) == ("indication", "in", ["MASH"]))
    check("investigator query: sort desc", [(s.field, s.dir) for s in r.sort] == [("centrality", "desc")])

    # 3 — default entity + contains
    r = parse_pql(EXAMPLES[2])
    check("default entity is trial", r.entity_type == "trial")
    p = r.filter.children[1]
    check("~ maps to contains", (p.field, p.op, p.value) == ("moa_class", "contains", "GLP"))

    # 4 — quoted string, ISO date kept as string, explicit limit
    r = parse_pql(EXAMPLES[3])
    p0, p1 = r.filter.children
    check("quoted multi-word string", (p0.op, p0.value) == ("contains", "Madrigal Pharmaceuticals"))
    check("ISO date stays a string", (p1.op, p1.value) == ("lte", "2026-12-31"))
    check("explicit limit", r.limit == 10)

    # 5 — enum canonicalization (fixed vocab, case-insensitive)
    r = parse_pql("status=recruiting")
    check("enum canonicalized", r.filter.children[0].value == "RECRUITING")

    # 6 — compiles through the engine's own validator (no DB needed)
    from app.screening.compile import compile_filter
    for q in EXAMPLES:
        req = parse_pql(q)
        compile_filter(req.entity_type, req.filter)  # raises if PQL emitted bad requests
    check("all examples compile through compile_filter", True)

    # failures — each must raise PqlError with a helpful message + position
    rejects("trials phse>=2", "valid fields")          # unknown field lists the schema
    rejects("trial_count>=3", "default to 'trials'")   # wrong-entity hint
    rejects("trials phase~2", "not allowed")           # op not in the field's ops
    rejects("trials phase>=high", "expects a number")  # ordinal needs a number
    rejects("trials start_date>=tomorrow", "ISO date") # date needs YYYY-MM-DD
    rejects("trials status=paused", "valid value")     # fixed-vocab enum
    rejects("investigators indication in []", "value inside")
    rejects("trials sort title asc", "not sortable")
    rejects("trials limit 9999", "between 1 and 200")
    rejects('trials sponsor~"Madrigal', "unterminated quoted")
    rejects("trials phase>=2 extra", "unexpected")
    rejects("", "empty query")

    try:
        parse_pql("trials phse>=2")
    except PqlError as exc:
        check("position points at the offending token", exc.position == 7)

    h = help_payload()
    check("help: every entity present", set(h["entities"]) == set(SCHEMAS))
    check("help: grammar text included", "clause ('and' clause)*" in h["grammar"])
    phase_field = next(f for f in h["entities"]["trial"]["fields"] if f["name"] == "phase")
    check("help: trial phase ops", set(phase_field["ops"]) == {"=", ">=", "<=", "in"})

    if failures:
        print(f"\n{len(failures)} of {len(passed) + len(failures)} checks FAILED")
    else:
        print(f"\nall {len(passed)} checks passed")
    sys.exit(1 if failures else 0)
