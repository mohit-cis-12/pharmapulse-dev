"""Skills runtime — runs the unpacked Claude-style CI-alert skills.

A skill lives at ``/app/skills/<name>/`` (the ``./skills`` dir mounted read-only,
like ``TEMPLATES``) and bundles:

* ``SKILL.md``                       — frontmatter (``name``/``description``) +
  the category instructions (section structure, voice, closed-corpus rule).
* ``references/companies/*.md``      — the CLOSED CORPUS (background profiles);
  ``_index.md`` maps each company to aliases/assets for matching.
* ``scripts/build_alert.py``         — the skill's own engine: JSON spec → the
  branded ``.docx`` (pure stdlib).
* ``templates/ci-alert-template.docx`` — the branded house template.

``run_skill`` reproduces the cloud flow: feed the SKILL.md instructions + the
matched company profile + the article to the alert LLM, get back the build_alert
JSON spec, then run the skill's own ``build_alert.py`` to render the exact
branded ``.docx``. A plain-text / HTML rendering of the spec is also returned for
the email / Slack / review-queue body.
"""
from __future__ import annotations

from app import feature_flags

import datetime
import io
import json
import logging
import os
import re
import subprocess
import sys
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path

import yaml

from app.config import settings
from app.llm import resolve_profile

logger = logging.getLogger(__name__)

_SKILLS_DIR = Path(os.environ.get("SKILLS_DIR", "/app/skills")).resolve()
_FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n(.*)$", re.DOTALL)
# Rows in references/companies/_index.md: | [Name](File.md) | months | aliases |
_INDEX_ROW_RE = re.compile(r"\|\s*\[([^\]]+)\]\(([^)]+\.md)\)\s*\|[^|]*\|\s*([^|]+?)\s*\|")
# Rows in the Stemline corpus index: | Company | companies/File.md | assets | alerts |
# (no alias column — the leading [^|\-] skips the |---|---| separator row).
_INDEX_PLAIN_ROW_RE = re.compile(r"^\|\s*([^|\-][^|]*?)\s*\|\s*([^|\s]+\.md)\s*\|", re.M)
_MAX_PROFILE_CHARS = 9000


@dataclass(frozen=True)
class Skill:
    """One loaded skill: identity + instructions + on-disk location."""

    id: str            # frontmatter ``name`` (e.g. mash-earnings-alert)
    label: str
    description: str    # frontmatter ``description`` (carries the triggers)
    instructions: str   # SKILL.md body (the system prompt)
    dir: Path
    # Category routing (auto-fire): the signal tokens that mean "this is my
    # category" and the indications this skill is scoped to (MASH/AUD/ALD).
    triggers: tuple[str, ...] = ()
    indications: tuple[str, ...] = ()
    # ── Engine contract (frontmatter; see _ENGINES) ───────────────────────────
    # A skill family brings its own renderer, spec shape and corpus layout. The
    # MASH skills leave these at the defaults (the "sections" engine); the
    # Stemline News Flash family declares ``spec_format: blocks`` + its own
    # builder and corpus root. Everything downstream reads them from here, so a
    # sibling skill is onboarded by frontmatter alone — no code change.
    spec_format: str = "sections"
    build_script_rel: str = "scripts/build_alert.py"
    corpus_dir_rel: str = "references/companies"
    # The teal category banner of the "boxed" engine. It is MANDATORY there (the
    # builder raises without one), so it is declared per-skill rather than left to
    # the LLM to remember.
    alert_category: str = ""

    @property
    def build_script(self) -> Path:
        return self.dir / self.build_script_rel

    @property
    def template_docx(self) -> Path:
        t = self.dir / "templates"
        cands = sorted(t.glob("*.docx")) if t.is_dir() else []
        return cands[0] if cands else (t / "ci-alert-template.docx")

    @property
    def companies_dir(self) -> Path:
        return self.dir / self.corpus_dir_rel


_SKILLS: dict[str, Skill] = {}

# Words that carry no category signal — stripped from a skill's trigger
# vocabulary so routing keys on real category terms (earnings, partnership,
# approval, …) rather than boilerplate ("alert", "ci", "summary", "update").
_TRIGGER_STOP = {
    "the", "and", "for", "with", "from", "when", "whenever", "use", "user",
    "users", "provides", "provide", "alert", "alerts", "category", "branded",
    "summary", "update", "updates", "report", "reports", "press", "release",
    "pasting", "paste", "touching", "player", "players", "figures", "commentary",
    "reaction", "analyst", "conference", "stock", "news", "production", "grade",
    "generate", "generates", "house", "template", "matching", "produces",
    "headline", "insights", "details", "reference", "references", "blue",
    "green", "grey", "teal", "masthead", "labels", "hyperlinks", "boehringer",
    "ingelheim", "client", "competitive", "intelligence",
}
# P1-D5: the indication vocabulary is registry + ontology driven; _INDICATIONS is the
# offline/no-DB fallback only (the seeded keys + their common synonyms).
_INDICATIONS = ("MASH", "MASLD", "AUD", "ALD", "NASH")

# Disease acronyms render in ALL-CAPS in any derived display label (so the slug
# "mash-earnings-alert" → "MASH Earnings Alert", never "Mash …"). Registry keys are the
# source of truth (always upper); extend this set as new acronym-named indications onboard.
_LABEL_ACRONYMS = frozenset({"MASH", "MASLD", "NASH", "AUD", "ALD", "PBC", "HCC"})


def _display_label(slug: str) -> str:
    """Title-case a skill slug for display, keeping disease acronyms all-caps (MASH, not Mash)."""
    return " ".join(
        w.upper() if w.upper() in _LABEL_ACRONYMS else w.capitalize()
        for w in slug.replace("-", " ").split()
    )
_IND_TOKENS: tuple[frozenset, frozenset] | None = None
_IND_TOKENS_VER: int | None = None


def _indication_tokens() -> tuple[frozenset, frozenset]:
    """``(enabled_keys_UPPER, tokens_lower)`` — the enabled registry keys plus their
    ontology synonyms, lowercased (P1-D5). The lower set is the stop-set that SCOPES a
    skill (indication tokens are excluded from trigger scoring); the upper set is what
    ``_skill_indications`` detects. Cached per registry-version (invalidated when an
    indication is enabled/disabled); opens its own short-lived session because skills
    parse at import time; falls back to the literal ``_INDICATIONS`` when the
    registry/ontology is unavailable."""
    global _IND_TOKENS, _IND_TOKENS_VER
    from app import indications as _ind
    ver = _ind._registry_version()
    if _IND_TOKENS is not None and _IND_TOKENS_VER == ver:
        return _IND_TOKENS
    keys: set[str] = set()
    toks: set[str] = set()
    try:
        from sqlalchemy import select

        from app.database import SessionLocal
        from app.models.ontology import OntologySynonym
        from app.ontology import normalize
        with SessionLocal() as db:
            for k in _ind.get_enabled_keys(db):
                keys.add(k.upper())
                toks.add(k.lower())
                term = normalize(db, k, "indication")
                if term is not None:
                    for (syn,) in db.execute(
                        select(OntologySynonym.synonym).where(OntologySynonym.term_id == term.id)
                    ).all():
                        if syn:
                            toks.add(syn.strip().lower())
    except Exception:  # noqa: BLE001 - registry/ontology optional; fall back to the literal
        keys, toks = set(), set()
    if not keys:
        keys = {i.upper() for i in _INDICATIONS}
        toks = {i.lower() for i in _INDICATIONS}
    _IND_TOKENS = (frozenset(keys), frozenset(toks))
    _IND_TOKENS_VER = ver
    return _IND_TOKENS


def _trigger_vocab(meta: dict, description: str) -> tuple[str, ...]:
    """Derive a skill's category signal tokens from frontmatter / description.

    Prefers an explicit ``triggers:`` frontmatter list; otherwise mines the
    quoted phrases and the ``Triggers on: …`` / ``Use whenever …`` clauses of
    the description (the parts that describe *when to fire*, not the branding).
    """
    trig = meta.get("triggers")
    if isinstance(trig, (list, tuple)) and trig:
        source = " ".join(str(t) for t in trig)
    elif isinstance(trig, str) and trig.strip():
        source = trig
    else:
        # The description's branding/format sentence ("Produces a branded .docx
        # … teal masthead … green-header data tables") is not a firing signal —
        # cut it so only the *when to fire* vocabulary feeds routing.
        source = re.split(r"\bproduces\b", description, flags=re.I)[0]
    ind_low = _indication_tokens()[1]
    toks = re.findall(r"[a-z][a-z\-]{2,}", source.lower())
    seen: list[str] = []
    for t in toks:
        # Indication tokens (mash/masld/…) scope the skill, they don't score it
        # — otherwise every article in a MASH feed would match every MASH skill.
        if t in _TRIGGER_STOP or t in ind_low or t in seen:
            continue
        seen.append(t)
    return tuple(seen)


def _skill_indications(meta: dict, text: str) -> tuple[str, ...]:
    ind = meta.get("indications")
    if isinstance(ind, (list, tuple)) and ind:
        ups = tuple(str(i).upper() for i in ind)
        # ``indications: ["*"]`` (or "any") = category-generic: the skill is NOT scoped to a single
        # disease and auto-fires for EVERY indication, with the per-indication context supplied at run
        # time by live_background. This is the P5-A genericization lever — no frozen-corpus disease lock.
        if "*" in ups or "ANY" in ups:
            return ()
        return ups
    up = text.upper()
    return tuple(i for i in _indication_tokens()[0] if i in up)


def _parse_skill(skill_dir: Path) -> Skill | None:
    md = skill_dir / "SKILL.md"
    if not md.is_file():
        return None
    try:
        text = md.read_text(encoding="utf-8")
    except OSError:
        return None
    m = _FRONTMATTER_RE.match(text)
    meta, body = ({}, text)
    if m:
        try:
            meta = yaml.safe_load(m.group(1)) or {}
        except yaml.YAMLError:
            meta = {}
        body = m.group(2)
    name = (meta.get("name") or skill_dir.name).strip()
    description = str(meta.get("description") or "").strip()
    spec_format = str(meta.get("spec_format") or "sections").strip().lower()
    if spec_format not in _ENGINES:
        logger.warning(
            "skill %s declares unknown spec_format %r — falling back to 'sections'",
            name, spec_format,
        )
        spec_format = "sections"
    defaults = _ENGINES[spec_format]
    return Skill(
        id=name,
        label=_display_label(name),
        description=description,
        instructions=body.strip(),
        dir=skill_dir,
        triggers=_trigger_vocab(meta, description),
        indications=_skill_indications(meta, f"{name} {description}"),
        spec_format=spec_format,
        build_script_rel=str(meta.get("build_script") or defaults["build_script"]).strip(),
        corpus_dir_rel=str(meta.get("corpus_dir") or defaults["corpus_dir"]).strip(),
        alert_category=str(meta.get("alert_category") or "").strip(),
    )


def load_skills(force: bool = False) -> dict[str, Skill]:
    """Scan the skills directory once; return ``{skill_id: Skill}``."""
    if _SKILLS and not force:
        return _SKILLS
    _SKILLS.clear()
    _CORPUS_CACHE.clear()
    if not _SKILLS_DIR.is_dir():
        logger.warning("skills_runtime: dir %s missing", _SKILLS_DIR)
        return _SKILLS
    for child in sorted(_SKILLS_DIR.iterdir()):
        if not child.is_dir() or child.name.startswith((".", "_")):
            continue
        sk = _parse_skill(child)
        if sk is None:
            continue
        if not sk.build_script.is_file():
            # A skill that cannot render cannot serve: offering it would put a
            # dead entry in the article's dropdown that 502s when run. This is
            # the state a skill bundle sits in after it is dropped into
            # ./skills but before its SKILL.md declares which engine it uses.
            logger.warning(
                "skills_runtime: %s has no builder at %s — not offered. Declare "
                "build_script/spec_format in its SKILL.md frontmatter (see _ENGINES).",
                sk.id, sk.build_script_rel,
            )
            continue
        _SKILLS[sk.id] = sk
    logger.info("skills_runtime: loaded %d skill(s) from %s", len(_SKILLS), _SKILLS_DIR)
    return _SKILLS


def get_skill(skill_id: str) -> Skill | None:
    return load_skills().get(skill_id)


def list_skills() -> list[Skill]:
    return list(load_skills().values())


def skills_for(indications: list[str] | None) -> list[Skill]:
    """The skills that may serve an article with these indications — the ONE rule.

    An indication that has its own house alert family OWNS its lane: those skills are
    the only ones offered, and the category-generic skills are withheld. Otherwise the
    generic ones serve it, exactly as they always have.

    This is what keeps the MASH alerts off a breast-cancer article. "Generic" is
    declared as ``indications: ["*"]`` in SKILL.md, which parses to an EMPTY tuple — so
    a naive ``skill.indications & article.indications`` test never excludes them (an
    empty set intersects nothing, and the guard gets skipped as falsy). Scoped-wins is
    the rule that actually holds; every surface that lists, routes to, or runs a skill
    goes through here so none of them can drift apart.
    """
    inds = {i.upper() for i in (indications or []) if i}
    loaded = list(load_skills().values())
    scoped = [s for s in loaded if s.indications and inds & set(s.indications)]
    if scoped:
        return scoped
    return [s for s in loaded if not s.indications]


def serves(skill: Skill, indications: list[str] | None) -> bool:
    """Is this skill allowed to run on an article with these indications?"""
    return any(s.id == skill.id for s in skills_for(indications))


# A skill must clear this score before auto-routing fires it on its own (the
# manual dropdown bypasses this). Distinctive keyword hits are the primary
# evidence (the category words themselves); the enrichment event_type is only a
# light nudge — it is sometimes mis-classified (a biotech year-end "financial
# results" gets tagged pipeline_update), so it must not override clear category
# keywords. Two keyword hits, or one keyword on an owned event_type, routes.
_ROUTE_MIN_SCORE = 2
_EVENT_TYPE_WEIGHT = 1


def route_skill(
    text: str,
    *,
    event_type: str | None = None,
    indications: list[str] | None = None,
) -> Skill | None:
    """Pick the best-matching skill for an article, or ``None`` if unsure.

    Scores each *eligible* skill (``skills_for`` — the article's own indication family
    if it has one, else the generic category skills) as ``1 (if it owns the article's
    event_type) + 1 per distinctive keyword hit`` using the curated table in
    :mod:`app.skill_routing`; a skill without a table entry falls back to its fuzzier
    description-mined triggers. Returns ``None`` below the confidence floor so a weak
    guess never mis-frames an auto-alert — and, because the candidate set is scoped, a
    breast-cancer article can only ever auto-fire a Stemline alert, never a MASH one.
    """
    from app.skill_routing import ROUTING

    low = (text or "").lower()
    et = (event_type or "").lower()
    # best = (score, event_type_matched, skill) — ties prefer the event owner.
    best: tuple[int, bool, Skill] | None = None
    for sk in skills_for(indications):
        cfg = ROUTING.get(sk.id)
        if cfg is not None:
            et_match = bool(et and et in cfg["event_types"])
            score = (_EVENT_TYPE_WEIGHT if et_match else 0) + sum(
                1 for kw in cfg["keywords"] if kw in low
            )
        else:  # no curated entry — fall back to mined trigger tokens
            et_match = False
            score = sum(1 for tok in sk.triggers if tok in low)
        if score and (best is None or (score, et_match) > (best[0], best[1])):
            best = (score, et_match, sk)
    if best is None or best[0] < _ROUTE_MIN_SCORE:
        return None
    return best[2]


# ── Closed-corpus company matching ────────────────────────────────────────────
# Corporate boilerplate — dropped when reducing "Olema Pharmaceuticals" to the
# core token an article actually uses ("olema").
_CORP_SUFFIX = frozenset({
    "therapeutics", "therapeutic", "pharmaceuticals", "pharmaceutical", "pharma", "pharmaceutics",
    "inc", "inc.", "ltd", "ltd.", "llc", "co", "co.", "corp", "corp.", "corporation", "company",
    "biosciences", "bioscience", "biotech", "biotechnology", "bio", "biopharma", "biopharmaceuticals",
    "oncology", "sciences", "science", "group", "holding", "holdings", "medicine", "medicines",
    "labs", "laboratories", "ag", "sa", "nv", "plc", "gmbh", "limited", "the", "and",
})
_ALIAS_MIN = 4      # a shorter alias ("bio", "co") matches everything — useless and dangerous
_TOKEN_MIN = 5      # a bare single token is only trusted at this length ("lilly", "pfizer")


def _name_aliases(name: str) -> list[str]:
    """Company name → the strings an article would actually use.

    ``"Pfizer / Arvinas"`` → ``["pfizer", "arvinas"]``;
    ``"Olema Pharmaceuticals"`` → ``["olema pharmaceuticals", "olema"]``.
    """
    out: list[str] = []
    for part in re.split(r"[/,&+]| \+ ", name):
        part = part.strip().lower()
        if len(part) < _ALIAS_MIN:
            continue
        out.append(part)
        toks = [t for t in re.split(r"\s+", part) if t and t not in _CORP_SUFFIX]
        core = " ".join(toks)
        if core and core != part and len(core) >= _ALIAS_MIN:
            out.append(core)
        # A single distinctive token ("lilly" out of "Eli Lilly") — the form an
        # article headline uses. Kept long so it can't be a generic word.
        for t in toks:
            if len(t) >= _TOKEN_MIN and t not in out:
                out.append(t)
    return out


def _asset_aliases(corpus_root: Path) -> list[tuple[str, list[str]]]:
    """``_assets.json`` → ``[(company, [molecule aliases])]``.

    The drug is what a headline names ("Gedatolisib meets primary endpoint"),
    rarely the company — so the asset list is the strongest matcher this corpus
    has. ``"Orserdu/Elacestrant"`` yields both the brand and the INN.
    """
    path = corpus_root / "_assets.json"
    if not path.is_file():
        return []
    try:
        rows = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    out: list[tuple[str, list[str]]] = []
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        company = str(row.get("company") or "").strip().lower()
        mols = [
            m.strip().lower()
            for m in re.split(r"[/,+]", str(row.get("molecule") or ""))
            if len(m.strip()) >= _ALIAS_MIN
        ]
        if company and mols:
            out.append((company, mols))
    return out


_CORPUS_CACHE: dict[str, list[tuple[str, str, list[str]]]] = {}


def _index_aliases(skill: Skill) -> list[tuple[str, str, list[str]]]:
    """Parse the skill's corpus ``_index.md`` → ``[(company, file, [aliases])]``.

    Two index shapes are supported, because the skill families ship different
    ones:

    * MASH — ``| [Name](File.md) | months | alias, alias |`` (aliases declared).
    * Stemline — ``| Company | companies/File.md | assets | alerts |`` (no alias
      column), so the aliases are derived: the company name's usable forms, plus
      every molecule ``_assets.json`` attributes to that company.
    """
    # A generic / live-graph skill (P5-A) has no frozen corpus → no companies_dir.
    if getattr(skill, "companies_dir", None) is None:
        return []
    cached = _CORPUS_CACHE.get(skill.id)
    if cached is not None:
        return cached
    root = skill.companies_dir
    idx = root / "_index.md"
    if not idx.is_file():
        _CORPUS_CACHE[skill.id] = []
        return []
    text = idx.read_text(encoding="utf-8")

    out: list[tuple[str, str, list[str]]] = []
    for name, fname, aliases in _INDEX_ROW_RE.findall(text):
        alias_list = [a.strip().lower() for a in aliases.split(",") if a.strip()]
        out.append((name.strip(), fname.strip(), alias_list))

    if not out:  # no declared-alias rows → the plain Stemline table
        assets = _asset_aliases(root)
        for name, fname in _INDEX_PLAIN_ROW_RE.findall(text):
            name, fname = name.strip(), fname.strip()
            alias_list = _name_aliases(name)
            for company, mols in assets:
                # The asset's company names this row (either direction: the index
                # says "Pfizer / Arvinas", _assets.json says "Pfizer").
                if any(a in company or company in a for a in alias_list):
                    alias_list.extend(m for m in mols if m not in alias_list)
            out.append((name, fname, alias_list))

    _CORPUS_CACHE[skill.id] = out
    return out


def match_company_profile(skill: Skill, text: str) -> tuple[str, str] | None:
    """Return ``(company_name, profile_markdown)`` best matching ``text``.

    Matches the article text against each company's aliases from ``_index.md``;
    the company with the most alias hits wins. Returns ``None`` if nothing
    matches (the caller then flags missing background per the skill's rule).
    """
    low = (text or "").lower()
    best: tuple[int, str, str] | None = None
    for name, fname, aliases in _index_aliases(skill):
        score = sum(1 for a in aliases if a and a in low)
        if score and (best is None or score > best[0]):
            best = (score, name, fname)
    if best is None:
        return None
    profile_path = skill.companies_dir / best[2]
    try:
        content = profile_path.read_text(encoding="utf-8")[:_MAX_PROFILE_CHARS]
    except OSError:
        return None
    return best[1], content


# ── Spec generation (LLM) + rendering ─────────────────────────────────────────
_SPEC_SCHEMA = (
    "Output ONLY one JSON object (no prose, no markdown code fence). Use this shape:\n"
    '{"date":"<e.g. 3rd Jun 2026>","headline":"sentence-case headline",'
    '"reference_label":"Reference",'
    '"sections":[{"label":"Summary","blocks":[BLOCK,...]},{"label":"Insights",'
    '"blocks":[...]},...],"references":[{"text":"...","url":"https://..."}]}\n'
    "Build one entry in \"sections\" per the skill's required section structure, IN "
    "THAT EXACT ORDER, using the skill's exact section labels (e.g. Summary, "
    "Insights, Details, Key Q&A takeaways).\n"
    'A BLOCK is either a paragraph {"runs":[SEG,...],"bullet":null|0|1} (bullet '
    "null = plain paragraph, 0 = top-level bullet, 1 = sub-bullet) or a table "
    '{"table":{"header":["..."],"rows":[["...","..."]],"spacer_col":null}}.\n'
    'A SEG is {"t":"text"} — optionally {"t":"text","b":true} for bold or '
    '{"t":"text","i":true} for italic — or {"link":"anchor text","url":"https://..."} '
    "for an inline hyperlink.\n"
    "Do NOT put markdown inside text: no **bold**, no *italics*, no backticks, no "
    "leading '- '. Use the b/i flags instead. For a bold lead-in bullet use two "
    "segs — a bold label seg then a plain seg — where the label is a real 1–3 word "
    'descriptor, e.g. {"t":"Launch trajectory: ","b":true} then {"t":"the rest of '
    'the sentence."} (never the literal word "Lead-in"). '
    "Every table header/row cell must be a plain string. Follow the skill's voice exactly."
)


# ── Spec normalisation (make any LLM spec safe for build_alert.py) ─────────────
# The skill's build_alert.py hard-indexes blk["runs"] / seg["t"], so a single
# malformed block aborts the whole render. We coerce every block/seg into a valid
# shape here (and strip stray markdown) BEFORE handing the spec to the engine —
# the skill bundle itself stays untouched/canonical.
_LEGACY_SECTIONS = [
    ("summary", "Summary"), ("insights", "Insights"), ("details", "Details"),
    ("key_qa", "Key Q&A takeaways"), ("background", "Background"),
]


def _today_str() -> str:
    d = datetime.date.today()
    suf = "th" if 11 <= d.day <= 13 else {1: "st", 2: "nd", 3: "rd"}.get(d.day % 10, "th")
    return f"{d.day}{suf} {d:%b %Y}"


def _norm_seg(seg) -> dict | None:
    if isinstance(seg, str):
        seg = {"t": seg}
    if not isinstance(seg, dict):
        return None
    if seg.get("link") and seg.get("url"):
        return {"link": str(seg["link"]), "url": str(seg["url"])}
    t = seg.get("t", seg.get("text"))
    if t is None:
        return None
    t = str(t)
    had_md_bold = "**" in t or "__" in t
    t = t.replace("**", "").replace("__", "")
    out: dict = {"t": t}
    if seg.get("b") or had_md_bold:
        out["b"] = True
    if seg.get("i"):
        out["i"] = True
    return out


def _norm_block(blk) -> dict | None:
    if isinstance(blk, str):
        seg = _norm_seg(blk)
        return {"runs": [seg]} if seg else None
    if not isinstance(blk, dict):
        return None
    if isinstance(blk.get("table"), dict):
        tbl = blk["table"]
        header = [str(h) for h in (tbl.get("header") or [])]
        rows = [[str(c) for c in row]
                for row in (tbl.get("rows") or []) if isinstance(row, (list, tuple))]
        if not header and not rows:
            return None
        return {"table": {"header": header, "rows": rows, "spacer_col": tbl.get("spacer_col")}}
    runs = blk.get("runs")
    if runs is None:  # block may itself be a bare seg
        if "t" in blk or "link" in blk or "text" in blk:
            runs = [blk]
        else:
            return None
    if not isinstance(runs, list):
        return None
    norm_runs = [s for s in (_norm_seg(s) for s in runs) if s]
    if not norm_runs:
        return None
    out: dict = {"runs": norm_runs}
    if blk.get("bullet") is not None:
        out["bullet"] = blk.get("bullet") or 0
    for k in ("before", "after"):
        if blk.get(k):
            out[k] = blk[k]
    return out


def _norm_blocks(blocks) -> list[dict]:
    if not isinstance(blocks, list):
        return []
    return [b for b in (_norm_block(x) for x in blocks) if b]


def _norm_refs(refs) -> list[dict]:
    out: list[dict] = []
    for r in refs or []:
        if isinstance(r, str):
            out.append({"text": r})
            continue
        if not isinstance(r, dict):
            continue
        text = r.get("text") or r.get("label") or r.get("title") or r.get("url")
        if not text:
            continue
        ref = {"text": str(text)}
        if r.get("url"):
            ref["url"] = str(r["url"])
        if r.get("note"):
            ref["note"] = str(r["note"])
        out.append(ref)
    return out


def normalize_spec(spec: dict) -> dict | None:
    """Coerce any LLM spec into a canonical ``sections`` spec the engine accepts.

    Returns ``None`` if there is no usable headline or content.
    """
    if not isinstance(spec, dict):
        return None
    headline = spec.get("headline") or spec.get("title")
    if not headline:
        return None
    sections: list[dict] = []
    raw = spec.get("sections")
    if isinstance(raw, list):
        for sec in raw:
            if not isinstance(sec, dict):
                continue
            label = sec.get("label") or sec.get("title")
            blocks = _norm_blocks(sec.get("blocks") or [])
            if label and blocks:
                sections.append({"label": str(label), "blocks": blocks})
    if not sections:  # legacy top-level keys → canonical ordered sections
        for key, label in _LEGACY_SECTIONS:
            blocks = _norm_blocks(spec.get(key) or [])
            if blocks:
                sections.append({"label": label, "blocks": blocks})
    if not sections:
        return None
    out = {
        "date": str(spec.get("date") or _today_str()),
        "headline": str(headline),
        "reference_label": str(spec.get("reference_label") or "Reference"),
        "sections": sections,
    }
    refs = _norm_refs(spec.get("references"))
    if refs:
        out["references"] = refs
    return out


def _llm_spec(system_prompt: str, user_text: str) -> dict:
    """Call the document LLM to produce the build_alert JSON spec.

    Routes through the shared ``llm._chat`` path so it honours the configured
    profile for every provider (OpenAI / Ollama / Anthropic / Gemini /
    DeepSeek) and never sends a ``temperature`` the model rejects: GPT-5 /
    o-series reasoning models only accept the default temperature and
    previously 400'd the skill here ("'temperature' does not support 0.2 with
    this model").

    Reads the ``document`` profile — the client-ready .docx is the ONLY thing that
    profile drives, which is what lets AI Settings point it at the Claude
    subscription (billed to a Pro/Max plan, not API credits) without dragging the
    rest of the platform along: ``alert`` is the DEFAULT profile of
    ``llm.classify_json``, so it also runs inside every ingested article via
    catalyst_extract / entity_intel. Until the Document Generation card is
    explicitly changed, ``document`` resolves to whatever ``alert`` resolves to, so
    this is behaviour-identical to the previous ``resolve_profile("alert")``.
    """
    from app.llm import _chat_json, resolve_document_profile

    # resolve_document_profile() applies the human/background lane split: a Celery
    # auto-fire alert never runs on the subscription, it runs on the alert profile,
    # so automatic alerts keep their branded .docx when the toggle is on.
    prof = resolve_document_profile()
    data, _ = _chat_json(prof, system_prompt, user_text, max_tokens=4096)
    return data


def _seg_text(seg: dict) -> str:
    if "link" in seg:
        return str(seg.get("link") or "")
    return str(seg.get("t") or "")


def _blocks_to_lines(blocks) -> list[str]:
    lines: list[str] = []
    for b in blocks or []:
        if not isinstance(b, dict):
            continue
        if "table" in b:
            tbl = b["table"] or {}
            header = tbl.get("header") or []
            if header:
                lines.append(" | ".join(map(str, header)))
            for row in tbl.get("rows") or []:
                lines.append(" | ".join(map(str, row)))
            continue
        txt = "".join(_seg_text(s) for s in (b.get("runs") or []))
        if txt.strip():
            lines.append(("• " + txt) if b.get("bullet") is not None else txt)
    return lines


def spec_to_text(spec: dict) -> str:
    """Flatten a build_alert spec into a plain-text alert (email/Slack body)."""
    parts: list[str] = []
    if spec.get("headline"):
        parts.append(str(spec["headline"]))
    if isinstance(spec.get("sections"), list):  # canonical normalised form
        for sec in spec["sections"]:
            if not isinstance(sec, dict):
                continue
            parts.append(f"\n{sec.get('label', '')}")
            parts.extend(_blocks_to_lines(sec.get("blocks")))
    else:  # legacy top-level keys
        for key in ("summary", "insights", "details", "key_qa", "background"):
            blocks = spec.get(key)
            if not blocks:
                continue
            label = "Key Q&A takeaways" if key == "key_qa" else key.title()
            parts.append(f"\n{label}")
            parts.extend(_blocks_to_lines(blocks))
    refs = spec.get("references") or []
    if refs:
        parts.append("\nReferences")
        for r in refs:
            if isinstance(r, dict):
                parts.append(f"- {r.get('text', '')}: {r.get('url', '')}")
    return "\n".join(parts).strip()


# ── Blocks engine (the Stemline News Flash family) ────────────────────────────
# A second spec shape, for skills whose renderer is build_newsflash.py: a flat
# list of typed blocks carrying inline house markup, instead of the sections /
# runs tree the MASH template takes. SKILL.md documents the block types; this is
# the contract the LLM must hit.
_BLOCKS_SCHEMA = (
    "Output ONLY one JSON object (no prose, no markdown code fence):\n"
    '{"blocks":[BLOCK, ...]}\n'
    "Emit these blocks IN THIS ORDER (drop a [bracketed] one only if the news supports nothing for it):\n"
    '  {"type":"header"}\n'
    '  {"type":"bar","text":"Index","bookmark":"top"}\n'
    '  {"type":"program","text":"Stemline\'s Program: ORSERDU (Elacestrant) (SERD) - ..."}\n'
    '  {"type":"headline","red":"DRUG (INN; modality) / Company:","rest":"the plain event","click":true}\n'
    '  {"type":"label","text":"CIS Commentary:"}\n'
    '  {"type":"cbullet","text":"**Lead-in label:** the implication"}   <- 5-7 of these\n'
    '  [{"type":"priority","level":"H"}]   <- H, M or L\n'
    '  {"type":"bar","text":"Detailed News","bookmark":"detailed"}\n'
    '  {"type":"drugline","text":"Drug (modality) / Company: population"}\n'
    '  {"type":"datehead","date":"1 May 2026","rest":"the event"}\n'
    '  {"type":"dbullet","text":"...","lvl":0}   <- the detailed news; lvl 0/1/2 for sub-bullets\n'
    '  [{"type":"quote","text":"the verbatim quote"}, {"type":"plain","text":"- Name, Title, Company"}]\n'
    '  {"type":"source","text":"[[Publisher press release|https://...]] (1 May 2026)"}\n'
    '  {"type":"backtop"}\n'
    "Inside ANY text field use only the house markup: **bold**, *italic*, ==yellow highlight== (the one "
    "load-bearing fact of a detail bullet — never in CIS bullets, the headline or a quote), and "
    "[[anchor text|https://url]] for a link. No markdown headings, no leading '- ', no backticks: the "
    "block type carries the styling. Keep the header / bar / backtop blocks exactly as shown — they draw "
    "the branded banner and the bordered boxes."
)

# The block vocabulary of the News Flash builder. A type the builder does not know
# renders NOTHING, silently, with exit 0 — so the LLM is held to exactly this list
# and anything else is dropped here rather than vanishing from the deliverable.
_BLOCK_TYPES: dict[str, tuple[str, ...]] = {
    "header": (),
    "bar": ("text", "bookmark"),
    "program": ("text",),
    "headline": ("red", "rest", "click"),
    "label": ("text",),
    "priority": ("level",),
    "cbullet": ("text", "lvl"),
    "drugline": ("text",),
    "datehead": ("date", "rest"),
    "dbullet": ("text", "lvl"),
    "quote": ("text",),
    "plain": ("text",),
    "source": ("text",),
    "backtop": (),
}
# The Earnings Call Summary ships its OWN build_newsflash.py — a fork of the News
# Flash one. Same markup grammar and most block types, but: `priority` was DELETED
# (emitting it renders nothing at all), `table` / `spacer` were ADDED, `source`
# gained a `label`, and the spec carries a top-level `framed: true` that switches
# the page to the wide one-panel earnings layout with its own masthead. `figure` is
# deliberately NOT offered: it takes an on-disk image path resolved against the
# subprocess CWD, which the LLM cannot know and python-docx dies on.
_BLOCK_TYPES_EARNINGS: dict[str, tuple[str, ...]] = {
    **{k: v for k, v in _BLOCK_TYPES.items() if k != "priority"},
    "table": ("rows", "colw", "header_fill", "green_pct"),
    "spacer": (),
    "source": ("text", "label"),
}
# A block of these types with no text is an empty paragraph — drop it.
_BLOCK_NEEDS_TEXT = frozenset({
    "bar", "program", "label", "cbullet", "drugline", "quote", "plain", "source",
})
# The alert's actual content, as opposed to the fixed house scaffolding.
_BLOCK_CONTENT = frozenset({
    "program", "headline", "cbullet", "drugline", "datehead", "dbullet", "quote",
    "plain", "source", "table",
})
# The Detailed-News box opens at the "detailed" bar, so the bar must precede these.
_BLOCK_DETAIL = frozenset({"drugline", "datehead", "dbullet", "quote", "source"})
_MD_NOISE_RE = re.compile(r"^\s*(?:[-*+]\s+|#{1,6}\s+)")
_WIKILINK_RE = re.compile(r"\[\[([^\]|]+)(?:\|[^\]]*)?\]\]")
# The builders emit these two internal jumps themselves — from `click: true` on the
# headline and from the `backtop` block. Models like to type them into the text as
# well, which renders them twice.
_HOUSE_JUMP_RE = re.compile(r"\s*\(?\s*(?:↑\s*)?(?:click for details|back to top)\s*\)?\s*$", re.I)
# Total width of the framed earnings panel, in dxa (twips) — the builder lays each
# table out at a fixed width, and a missing `colw` is a KeyError that kills the render.
_EARNINGS_TABLE_DXA = 13250

_EARNINGS_SCHEMA = (
    _BLOCKS_SCHEMA
    + "\n\nTHIS SKILL IS THE EARNINGS VARIANT — three changes to the contract above:\n"
    '1. There is NO "priority" block. Emitting one renders nothing at all. Do not use it.\n'
    "2. The headline carries NO \"red\" drug line — earnings headlines are plain black: "
    '{"type":"headline","rest":"Company reports Q3 2026 results: ...","click":true}\n'
    '3. You MAY emit a results table:\n'
    '   {"type":"table","rows":[["Asset","Q3 2026","Q3 2025","% change"],["ORSERDU","$xx m","$xx m","+xx%"]],'
    '"header_fill":"224870","green_pct":true}\n'
    "   rows[0] is the header row. Give every row the same number of cells. Do NOT send column widths — "
    "they are computed for you. Use header_fill + green_pct ONLY for a multi-company / regional-split "
    "table; a single-company sales table is plain (omit both).\n"
    'You may also emit {"type":"spacer"} for the gap between the CIS bullets and the Detailed News bar, '
    'and give the source a plural label: {"type":"source","label":"Sources: ","text":"[[...|https://...]]"}.\n'
    "Structure the Detailed News as the house earnings alert does: the quarter's headline financials, "
    "then the BC-relevant assets (sales, growth, launch trajectory), then pipeline/regulatory milestones "
    "called out on the call, then the Q&A takeaways, then the source."
)


def _clean_markup(value) -> str:
    """Strip what the model types out but the block type / builder already supplies."""
    s = str(value or "").strip()
    s = _MD_NOISE_RE.sub("", s)
    s = _HOUSE_JUMP_RE.sub("", s)
    return s.replace("`", "").strip()


def _norm_table(blk: dict) -> dict | None:
    """A ``table`` block: rows[0] is the header row; colw is per-column dxa width.

    The builder does ``blk["rows"]`` / ``blk["colw"]`` — a missing key is a KeyError
    that kills the whole render — and ``len(colw)`` is what defines the column count.
    So the widths are synthesised here from the row shape rather than asked of the
    LLM, which has no idea what a twip is.
    """
    rows_in = blk.get("rows")
    if not isinstance(rows_in, list) or not rows_in:
        return None
    rows = [
        [str(c) if c is not None else "" for c in row]
        for row in rows_in
        if isinstance(row, (list, tuple)) and row
    ]
    if not rows:
        return None
    ncol = max(len(r) for r in rows)
    rows = [r + [""] * (ncol - len(r)) for r in rows]          # ragged rows → KeyError-free grid
    out: dict = {
        "type": "table",
        "rows": rows,
        "colw": [_EARNINGS_TABLE_DXA // ncol] * ncol,
    }
    fill = str(blk.get("header_fill") or "").strip().lstrip("#").upper()
    if fill:
        out["header_fill"] = fill
    if blk.get("green_pct"):
        out["green_pct"] = True
    return out


def _norm_blk(blk, types: dict[str, tuple[str, ...]] = _BLOCK_TYPES) -> dict | None:
    if not isinstance(blk, dict):
        return None
    btype = str(blk.get("type") or "").strip().lower()
    if btype not in types:
        return None
    if btype == "table":
        return _norm_table(blk)
    out: dict = {"type": btype}
    for field in types[btype]:
        val = blk.get(field)
        if val is None:
            continue
        if field == "lvl":
            try:
                out["lvl"] = max(0, min(int(val), 3))
            except (TypeError, ValueError):
                pass
        elif field == "click":
            out["click"] = bool(val)
        elif field == "level":
            out["level"] = (str(val).strip().upper()[:1] or "H")
        elif field in ("rows", "colw", "green_pct"):
            continue                                   # handled by _norm_table
        else:
            out[field] = _clean_markup(val)
    if btype in _BLOCK_NEEDS_TEXT and not out.get("text"):
        return None
    if btype == "headline" and not (out.get("red") or out.get("rest")):
        return None
    if btype == "datehead" and not (out.get("date") or out.get("rest")):
        return None
    return out


def _is_bar(blk: dict, mark: str, word: str) -> bool:
    return blk["type"] == "bar" and (
        blk.get("bookmark") == mark or blk.get("text", "").strip().lower().startswith(word)
    )


def normalize_blocks_spec(
    spec, *, types: dict[str, tuple[str, ...]] = _BLOCK_TYPES, framed: bool = False,
) -> dict | None:
    """Coerce an LLM blocks spec into one the News Flash builder can actually render.

    The builder hard-indexes ``blk["type"]`` and derives its layout from the
    ``header`` block and the ``detailed`` bar. A single missing marker loses the
    whole alert (the News Flash builder self-aborts unless the output really is the
    branded boxed container; its Earnings fork has no such gate and would ship a
    frameless one instead). So the house scaffolding — banner, Index bar,
    Detailed-News bar, back-to-top — is *repaired* here rather than trusted: the
    model supplies content, this guarantees the frame.
    """
    raw = spec.get("blocks") if isinstance(spec, dict) else spec
    if not isinstance(raw, list):
        return None
    blocks = [b for b in (_norm_blk(x, types) for x in raw) if b]
    if not any(b["type"] in _BLOCK_CONTENT for b in blocks):
        return None

    # Re-issue the frame markers ourselves (the model's copies are unreliable).
    blocks = [b for b in blocks if b["type"] not in ("header", "backtop")]

    top = next((b for b in blocks if _is_bar(b, "top", "index")), None)
    if top is None:
        blocks.insert(0, {"type": "bar", "text": "Index", "bookmark": "top"})
    else:
        top["bookmark"] = "top"

    detail = next((b for b in blocks if _is_bar(b, "detailed", "detailed")), None)
    if detail is not None:
        detail["bookmark"] = "detailed"
        detail["text"] = detail.get("text") or "Detailed News"
    else:
        at = next((i for i, b in enumerate(blocks) if b["type"] in _BLOCK_DETAIL), None)
        if at is not None:  # detail content but no bar → the box would never open
            blocks.insert(at, {"type": "bar", "text": "Detailed News", "bookmark": "detailed"})

    blocks.insert(0, {"type": "header"})
    blocks.append({"type": "backtop"})
    out: dict = {"blocks": blocks}
    if framed:
        # Without this the earnings builder silently falls back to the flat 8.5x11
        # News Flash layout instead of the wide framed earnings panel.
        out["framed"] = True
    return out


def blocks_to_text(spec: dict) -> str:
    """Flatten a blocks spec into the plain-text alert (email / Slack / review queue)."""
    lines: list[str] = []
    for blk in spec.get("blocks") or []:
        btype = blk.get("type")
        if btype in ("header", "backtop", "spacer"):
            continue
        if btype == "bar":
            lines.append(f"\n{blk.get('text', '')}")
            continue
        if btype == "headline":
            lines.append(" ".join(p for p in (blk.get("red"), blk.get("rest")) if p))
            continue
        if btype == "datehead":
            lines.append(f"{blk.get('date', '')}: {blk.get('rest', '')}".strip(": "))
            continue
        if btype == "priority":
            lines.append(f"Priority: {blk.get('level', '')}")
            continue
        if btype == "table":
            for row in blk.get("rows") or []:
                lines.append(" | ".join(map(str, row)))
            continue
        text = str(blk.get("text") or "")
        if not text.strip():
            continue
        if btype == "source":
            text = f"{blk.get('label') or 'Source: '}{text}"
        lines.append(("• " + text) if btype in ("cbullet", "dbullet") else text)
    return _strip_house_markup("\n".join(lines))


def blocks_headline(spec: dict) -> str:
    for blk in spec.get("blocks") or []:
        if blk.get("type") == "headline":
            return " ".join(p for p in (blk.get("red"), blk.get("rest")) if p).strip()
    return ""


def _strip_house_markup(text: str) -> str:
    """House markup is for the .docx renderer — strip it out of any plain-text body."""
    out = _WIKILINK_RE.sub(r"\1", text)
    return out.replace("**", "").replace("==", "").strip()


# ── Boxed engine (the Stemline Regulatory Approvals family) ───────────────────
# build_boxed_alert.py is a THIRD spec shape and shares nothing structural with the
# blocks one. There is no "blocks" list and no `type` discriminator at all: the
# builder emits the Index bar / Program row / teal category banner / Detailed-News
# bar itself, and reads exactly these top-level keys — `category` (MANDATORY: it
# raises without one), `banner`, `program`, `headline{red,rest,click}`, `cis_label`,
# `cis[]` and `detailed[]`. Both lists hold the SAME untyped block dict:
# {lvl, marker, label, text, color, bold, italic}.
#
# The failure mode this guards against: feed it the News Flash `{"blocks":[...]}`
# shape and it exits 0 having rendered a structurally valid but CONTENT-EMPTY
# alert — banner, bars, and nothing else. So the schema below is deliberately
# nothing like the blocks one, and normalize_boxed_spec hard-rejects a spec that
# has `blocks` but no `cis`/`detailed`.
_BOXED_BLUE = "0070C0"
_BOXED_RED = "C00000"

_BOXED_SCHEMA = (
    "Output ONLY one JSON object (no prose, no markdown code fence). This alert does NOT use a "
    '"blocks" list — use exactly these top-level keys:\n'
    "{\n"
    '  "program": "ORSERDU (Elacestrant) (SERD) - [[Approved|https://...]] ER+/HER2- ESR1-mutated mBC; '
    '[[Phase 2|https://...]] ER+/HER2- mBC",\n'
    '  "headline": {"red":"BRAND (INN; modality) / Company:","rest":"the plain event","click":true},\n'
    '  "cis_label": "CIS Summary:",\n'
    '  "cis":      [BLOCK, ...],   <- 4-6 insight-first bullets; the last one carries the ORSERDU '
    "read-through, and say whether it is direct or indirect\n"
    '  "detailed": [BLOCK, ...]    <- the Detailed News body\n'
    "}\n"
    "A BLOCK is a flat dict — there is NO \"type\" key. It has:\n"
    '  "text"   the content (house markup allowed)\n'
    '  "label"  an optional BOLD lead-in rendered before the text — this is the DATE slot\n'
    '  "lvl"    0, 1 or 2 — the bullet depth (0 = ▪, 1 = •, 2 = o)\n'
    '  "marker" true (default) draws the bullet glyph; set FALSE for a header, a quote, the drug '
    "line, or the source line\n"
    '  "color"  a hex string with NO "#" — "0070C0" blue, "C00000" red, omit for black\n'
    '  "bold" / "italic"  booleans\n'
    "Build \"cis\" as:   {\"color\":\"0070C0\",\"italic\":true,\"text\":\"**Lead-in label:** the implication\"}\n"
    "Build \"detailed\" in this order:\n"
    '  {"marker":false,"color":"C00000","bold":true,"text":"BRAND (INN; modality) / Company: indication"}\n'
    '  {"marker":false,"label":"1 May 2026:","text":"the regulatory action"}\n'
    '  {"text":"<Agency> ==**approved ...**==","lvl":0}      <- the detail bullets; 4-8 of them\n'
    '  {"text":"Trial details: Phase 3; [[TRIAL|NCT url]]; n=...; status; arms; comparator; '
    'population (line); Primary endpoint: ...; PCD: ...; Locations: ...","lvl":1}\n'
    '  {"marker":false,"bold":true,"text":"Background:"}     <- REQUIRED, spelled exactly like this\n'
    '  {"label":"12 Mar 2025:","text":"a prior milestone [[source|https://...]]"}   <- dated, one per '
    "milestone; they are auto-sorted newest-first, so every one MUST carry a real date in its label\n"
    '  {"marker":false,"color":"0070C0","italic":true,"text":"the verbatim quote"}\n'
    '  {"marker":false,"text":"Source: [[Publisher press release|https://...]] (1 May 2026)"}\n'
    "Inside any text/label use only the house markup: **bold**, *italic*, ==yellow highlight== (4-8 "
    "across the detail bullets — the load-bearing regulatory action and the headline efficacy figure; "
    "NEVER in a CIS bullet, the headline or a quote), and [[anchor text|https://url]] for a link. "
    "No markdown headings, no leading '- ', no backticks."
)

# The Clinical Data & Trial Readouts skill ships its OWN build_boxed_alert.py — same
# family, forked builder. The differences that MATTER to the spec:
#   * `category` is OPTIONAL here (the gold house format for a readout has NO teal
#     banner). The regulatory fork RAISES without one. So requiring it is per-engine.
#   * it renders data tables ({"rows": [...]}) — the regulatory fork does not.
#   * the CIS label is "CIS Commentary:", not "CIS Summary:".
#   * it DROPPED the Background reverse-chron auto-sort, so the model must order the
#     Background itself (the regulatory fork sorts it for you).
_READOUT_SCHEMA_EXTRA = (
    "\n\nTHIS SKILL IS THE CLINICAL-READOUT VARIANT — four changes to the contract above:\n"
    '1. Do NOT emit "category" — a readout alert has no teal category banner.\n'
    '2. The CIS label is "CIS Commentary:" (not "CIS Summary:").\n'
    "3. Nothing sorts the Background for you here — emit the milestones already in "
    "reverse-chronological order (newest first), each still carrying its date in \"label\".\n"
    '4. You MAY emit a data table as a block in "detailed":\n'
    '   {"rows":[["Endpoint","Arm A","Arm B","HR (95% CI)"],["mPFS","16.0 mo","9.2 mo","0.53 (0.42-0.66)"]]}\n'
    "   Row 0 is the header row. Give every row the same number of cells. Do NOT send column "
    "widths. Use a table for the efficacy/endpoint results grid — it is the readout's centrepiece.\n"
    "Lead the Detailed News with the trial's topline result and ==highlight== the load-bearing "
    "efficacy claim, the statistical significance, and the safety verdict."
)

# Exactly what build_boxed_alert.block() reads. Anything else is ignored silently.
_BOXED_FIELDS = ("lvl", "marker", "label", "text", "color", "bold", "italic")
_HEX_RE = re.compile(r"^[0-9A-F]{6}$")
# The readout fork's table default is a 4-column grid; the builder rescales to the text
# column, so only the COLUMN COUNT has to be right.
_READOUT_TABLE_DXA = 10737


def _norm_boxed_table(blk: dict) -> dict | None:
    """A readout data table: ``rows`` (row 0 = header). ``colw`` defines the column count."""
    rows_in = blk.get("rows")
    if not isinstance(rows_in, list) or not rows_in:
        return None
    rows = [
        [str(c) if c is not None else "" for c in row]
        for row in rows_in
        if isinstance(row, (list, tuple)) and row
    ]
    if not rows:
        return None
    ncol = max(len(r) for r in rows)
    rows = [r + [""] * (ncol - len(r)) for r in rows]
    out: dict = {"type": "table", "rows": rows, "colw": [_READOUT_TABLE_DXA // ncol] * ncol}
    fill = str(blk.get("header_fill") or "").strip().lstrip("#").upper()
    if _HEX_RE.match(fill):
        out["header_fill"] = fill
    return out


def _norm_boxed_blk(blk, tables: bool = False) -> dict | None:
    if isinstance(blk, str):
        blk = {"text": blk}
    if not isinstance(blk, dict):
        return None
    if blk.get("type") == "table" or blk.get("rows"):
        # The readout builder dispatches on `rows` BEFORE reading anything else; the
        # regulatory one has no table path at all and would render this as an empty bullet.
        return _norm_boxed_table(blk) if tables else None
    out: dict = {}
    for field in _BOXED_FIELDS:
        val = blk.get(field)
        if val is None:
            continue
        if field == "lvl":
            try:
                out["lvl"] = max(0, min(int(val), 3))
            except (TypeError, ValueError):
                pass
        elif field in ("marker", "bold", "italic"):
            out[field] = bool(val)
        elif field == "color":
            hexv = str(val).strip().lstrip("#").upper()
            if _HEX_RE.match(hexv):
                out["color"] = hexv
        else:
            out[field] = _clean_markup(val)
    # A block with neither label nor text renders an empty bullet.
    if not out.get("text") and not out.get("label"):
        return None
    return out


def normalize_boxed_spec(
    spec, *, category: str = "", require_category: bool = True,
    tables: bool = False, cis_label: str = "CIS Summary:",
) -> dict | None:
    """Coerce an LLM spec into one ``build_boxed_alert.py`` renders with content in it.

    Guards the ways this engine family fails silently: a News-Flash-shaped spec (which
    renders a content-empty alert, exit 0), and — on the regulatory fork — a missing
    ``category``, the one thing that builder actually raises on. The readout fork instead
    wants NO category (its gold format has no teal banner), so that is a per-engine flag
    rather than something the model is trusted to get right.
    """
    if not isinstance(spec, dict):
        return None
    cis = [b for b in (_norm_boxed_blk(x, tables) for x in (spec.get("cis") or [])) if b]
    detailed = [b for b in (_norm_boxed_blk(x, tables) for x in (spec.get("detailed") or [])) if b]
    if not cis and not detailed:
        return None                       # incl. the blocks-shaped spec → refuse, don't ship an empty one

    headline = spec.get("headline")
    if isinstance(headline, str):
        headline = {"rest": headline}
    if not isinstance(headline, dict):
        headline = {}
    head: dict = {}
    for key in ("red", "rest"):
        if headline.get(key):
            head[key] = _clean_markup(headline[key])
    if head:
        head["click"] = bool(headline.get("click", True))

    out: dict = {
        "banner": bool(spec.get("banner", True)),
        "program": _clean_markup(spec.get("program") or ""),
        "cis_label": _clean_markup(spec.get("cis_label") or "") or cis_label,
        "cis": cis,
        "detailed": detailed,
    }
    if require_category:
        # MANDATORY on this fork — the builder RAISES without it. Taken from the skill's
        # frontmatter (`alert_category`), so the LLM cannot lose the teal banner.
        out["category"] = _clean_markup(spec.get("category") or category) or "CI Alert"
    elif category:
        # Optional here: the readout gold format has NO teal banner, so it is only set
        # when the skill explicitly asks for one.
        out["category"] = _clean_markup(category)
    if head:
        out["headline"] = head
    return out


def boxed_to_text(spec: dict) -> str:
    lines: list[str] = []
    head = spec.get("headline") or {}
    if head:
        lines.append(" ".join(p for p in (head.get("red"), head.get("rest")) if p))
    if spec.get("program"):
        lines.append(f"Stemline's Program: {spec['program']}")
    for label, blocks in ((spec.get("cis_label") or "CIS Summary:", spec.get("cis")),
                          ("Detailed News", spec.get("detailed"))):
        if not blocks:
            continue
        lines.append(f"\n{label}")
        for blk in blocks:
            if blk.get("rows"):
                for row in blk["rows"]:
                    lines.append(" | ".join(map(str, row)))
                continue
            text = " ".join(p for p in (blk.get("label"), blk.get("text")) if p)
            if text.strip():
                lines.append(("• " + text) if blk.get("marker", True) else text)
    return _strip_house_markup("\n".join(lines))


def boxed_headline(spec: dict) -> str:
    head = spec.get("headline") or {}
    return " ".join(p for p in (head.get("red"), head.get("rest")) if p).strip()


# ── Engines ───────────────────────────────────────────────────────────────────
# A skill family = a renderer + the spec shape it eats + where its corpus lives.
# ``spec_format`` in SKILL.md frontmatter picks one; everything below (the LLM's
# output contract, spec repair, plain-text flattening, the build_*.py argv
# convention) follows from it. Onboarding a sibling skill of an existing family
# is therefore frontmatter-only; a skill with a NEW builder needs an entry here.
_ENGINES: dict[str, dict] = {
    "sections": {                                   # the MASH ci-alert-template family
        "build_script": "scripts/build_alert.py",
        "corpus_dir": "references/companies",
        "schema": _SPEC_SCHEMA,
        "normalize": lambda spec, skill: normalize_spec(spec),
        "to_text": spec_to_text,
        "headline": lambda spec: str(spec.get("headline") or ""),
        "out_arg": "path",                          # argv: spec, out.docx, template
    },
    "blocks": {                                     # Stemline News Flash
        "build_script": "scripts/build_newsflash.py",
        "corpus_dir": "references/corpus",
        "schema": _BLOCKS_SCHEMA,
        "normalize": lambda spec, skill: normalize_blocks_spec(spec),
        "to_text": blocks_to_text,
        "headline": blocks_headline,
        "out_arg": "base",                          # argv: spec, out_base (builder appends .docx)
        "verify": "house",                          # the builders do not all self-check — see below
    },
    "blocks_framed": {                              # Stemline Earnings Call Summary
        "build_script": "scripts/build_newsflash.py",
        "corpus_dir": "references/corpus",
        "schema": _EARNINGS_SCHEMA,
        "normalize": lambda spec, skill: normalize_blocks_spec(
            spec, types=_BLOCK_TYPES_EARNINGS, framed=True,
        ),
        "to_text": blocks_to_text,
        "headline": blocks_headline,
        "out_arg": "base",
        "verify": "house",
    },
    "boxed": {                                      # Stemline Regulatory Approvals
        "build_script": "scripts/build_boxed_alert.py",
        "corpus_dir": "references/corpus",
        "schema": _BOXED_SCHEMA,
        "normalize": lambda spec, skill: normalize_boxed_spec(
            spec, category=skill.alert_category, require_category=True,
        ),
        "to_text": boxed_to_text,
        "headline": boxed_headline,
        "out_arg": "base",
        "verify": "house",
    },
    "boxed_readout": {                              # Stemline Clinical Data & Trial Readouts
        # Same family, forked builder: category OPTIONAL (its gold format has no teal
        # banner), data tables supported, and no Background auto-sort.
        "build_script": "scripts/build_boxed_alert.py",
        "corpus_dir": "references/corpus",
        "schema": _BOXED_SCHEMA + _READOUT_SCHEMA_EXTRA,
        "normalize": lambda spec, skill: normalize_boxed_spec(
            spec, category=skill.alert_category, require_category=False,
            tables=True, cis_label="CIS Commentary:",
        ),
        "to_text": boxed_to_text,
        "headline": boxed_headline,
        "out_arg": "base",
        "verify": "house",
    },
}


@dataclass
class SkillResult:
    ok: bool
    skill_id: str
    headline: str = ""
    text: str = ""
    spec: dict | None = None
    docx_bytes: bytes | None = None
    # The Stemline deliverable is a .docx AND a .pdf. The PDF is a best-effort
    # second output: the builders render it via LibreOffice, so it is None when
    # the binary is missing or the conversion fails. Never fatal — a skill that
    # produced a valid .docx has still produced an alert.
    pdf_bytes: bytes | None = None
    company: str | None = None
    error: str | None = None
    # P5-A8: True when the live-graph context was thin (few verified facts) → the alert is flagged
    # "preliminary — limited verified context" and biased toward [[NEEDS SOURCE: …]].
    preliminary: bool = False


# P5-A2/A8: minimum live-graph context score below which an alert is marked preliminary.
_CONTEXT_SCORE_THRESH = 1.0


def live_background(db, names: list[str], indication: str | None = None) -> tuple[str, float]:
    """P5-A2 — assemble company background LIVE (no frozen corpus): the accumulated intel for the
    article's entities (``entity_intel.intel_context``) + the indication's landscape competitors
    (``competition_suggest``). Returns ``(formatted_block, context_score)``; the score (intel present
    + competitors present) drives the A8 preliminary flag. Replaces ``match_company_profile`` for any
    indication, so a skill needs no per-indication corpus."""
    parts: list[str] = []
    score = 0.0
    try:
        from app.entity_intel import intel_context
        intel = intel_context(db, [n for n in (names or []) if n]) if names else ""
        if intel.strip():
            parts.append(intel.strip())
            score += 1.0
    except Exception:  # noqa: BLE001 — intel is best-effort context, never fatal
        pass
    if indication:
        try:
            from app.competition_suggest import suggest_competition_groups
            comps = [m for g in suggest_competition_groups(db, indication) for m in g["members"]][:12]
            if comps:
                parts.append(f"Competitors active in {indication}: " + ", ".join(comps))
                score += 1.0
        except Exception:  # noqa: BLE001
            pass
    return "\n\n".join(parts), score


def _build_background(
    skill: "Skill", title: str, body: str, companies: list[str] | None,
    extra_background: str, db, indication: str | None,
) -> tuple[str, str, str | None, bool]:
    """Resolve the skill's background block + the prompt's background-rule header. Returns
    ``(background, rule_header, company_name, preliminary)``. P5-A1: the live-graph path (flag on + a
    db) replaces the closed corpus; otherwise the byte-identical corpus path (today's default)."""
    from app.config import settings

    def _live():
        live, score = live_background(db, companies, indication)
        background = live or "(limited verified context — flag missing facts with [[NEEDS SOURCE: …]])"
        if extra_background.strip():
            background += "\n\n" + extra_background.strip()
        rule = ("GROUNDED-CONTEXT (background comes from the verified entity graph + accumulated intel "
                "below; the triggering release may add new facts; flag genuinely missing facts with "
                "[[NEEDS SOURCE: …]])")
        return background, rule, (companies or [None])[0], (score < _CONTEXT_SCORE_THRESH)

    # Flag on → always the live entity-graph context (P5-A1).
    if feature_flags.flag('live_graph_context') and db is not None:
        return _live()

    # Closed-corpus path (default — byte-identical to the original WHEN the corpus covers the article).
    match = match_company_profile(skill, f"{title}\n{' '.join(companies or [])}\n{body}")
    if match is None and db is not None and indication:
        # P5-A genericization: the skill's frozen corpus has nothing for THIS indication (e.g. a generic
        # "*" category skill firing on PBC, a non-native disease) → fall through to the live entity-graph
        # context so the skill still serves it. A corpus-native disease (MASH) still takes the corpus
        # path above, so the flagship is unchanged.
        return _live()
    company_name = match[0] if match else None
    profile = match[1] if match else ""
    background = profile or (
        "(no matching company profile found — flag missing facts/links with [[NEEDS SOURCE: …]])"
    )
    if extra_background.strip():
        background += "\n\n" + extra_background.strip()
    return background, "CLOSED-CORPUS BACKGROUND (the ONLY background you may use)", company_name, False


def run_skill(
    skill: Skill,
    *,
    title: str,
    body: str,
    companies: list[str] | None = None,
    extra_background: str = "",
    db=None,
    indication: str | None = None,
) -> SkillResult:
    """Run a skill on one article → branded ``.docx`` + text. Never raises.

    ``extra_background`` carries accumulated intel from past client alerts
    (the Final-Alert Debrief feed-back). It is verified internal knowledge, so
    it is appended to the background and may be used freely.

    P5-A1: when ``live_graph_context`` is on and ``db`` is passed, the background is assembled LIVE
    from the entity graph + intel + landscape competitors (no frozen corpus); otherwise the closed
    corpus (default). ``indication`` scopes the live competitor context.
    """
    try:
        engine = _ENGINES.get(skill.spec_format, _ENGINES["sections"])
        background, rule_header, company_name, preliminary = _build_background(
            skill, title, body, companies, extra_background, db, indication
        )
        prelim_note = ("\n\nLIMITED-CONTEXT MODE: verified background is thin — be conservative and "
                       "flag missing facts with [[NEEDS SOURCE: …]].") if preliminary else ""
        system_prompt = (
            f"{skill.instructions}\n\n"
            f"=== {rule_header} ===\n"
            + background + prelim_note
            + "\n\n=== OUTPUT CONTRACT ===\n" + engine["schema"]
        )
        user_text = f"TRIGGERING NEWS:\nTitle: {title}\n\n{body[:12000]}"

        raw_spec = _llm_spec(system_prompt, user_text)
        spec = engine["normalize"](raw_spec, skill)
        if spec is None:
            return SkillResult(
                False, skill.id,
                error=f"LLM did not return a valid {skill.spec_format} spec for this skill",
            )

        docx_bytes, pdf_bytes = _render_docx(skill, spec)
        return SkillResult(
            ok=docx_bytes is not None,
            skill_id=skill.id,
            headline=str(engine["headline"](spec) or title),
            text=engine["to_text"](spec),
            spec=spec,
            docx_bytes=docx_bytes,
            pdf_bytes=pdf_bytes,
            company=company_name,
            error=None if docx_bytes is not None else "docx render failed",
            preliminary=preliminary,
        )
    except Exception as exc:  # noqa: BLE001
        logger.exception("run_skill failed for %s", skill.id)
        return SkillResult(False, skill.id, error=str(exc))


def _render_docx(skill: Skill, spec: dict) -> tuple[bytes | None, bytes | None]:
    """Run the skill's own builder on the spec → ``(docx_bytes, pdf_bytes)``.

    Each engine has its own argv convention: the MASH ``build_alert.py`` takes
    ``(spec, out.docx, template)`` and writes exactly that file, while the
    Stemline ``build_newsflash.py`` takes ``(spec, out_base)`` and appends the
    extension itself.

    The Stemline builders also convert the .docx to a .pdf via LibreOffice in
    their ``__main__`` block — which is exactly how we invoke them — so the PDF
    simply appears beside the .docx once ``libreoffice-writer`` is installed (see
    the Dockerfile). They tolerate its absence and still write the .docx, so the
    PDF is best-effort: ``None`` here is normal (every MASH ``path`` engine) and
    never fails the run. Only the .docx is held to the house-format gate.
    """
    engine = _ENGINES.get(skill.spec_format, _ENGINES["sections"])
    script = skill.build_script
    if not script.is_file():
        logger.warning("skill %s has no builder at %s", skill.id, skill.build_script_rel)
        return None, None
    with tempfile.TemporaryDirectory() as tmp:
        spec_path = Path(tmp) / "spec.json"
        out_path = Path(tmp) / "alert.docx"
        pdf_path = Path(tmp) / "alert.pdf"
        spec_path.write_text(json.dumps(spec), encoding="utf-8")
        if engine["out_arg"] == "base":
            argv = [str(script), str(spec_path), str(Path(tmp) / "alert")]
        else:
            argv = [str(script), str(spec_path), str(out_path), str(skill.template_docx)]
        try:
            proc = subprocess.run(
                [sys.executable, *argv],
                capture_output=True, text=True, timeout=180,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("%s failed to launch: %s", script.name, exc)
            return None, None
        if proc.returncode != 0 or not out_path.is_file():
            logger.warning("%s error (%s): %s", script.name, proc.returncode, proc.stderr[:500])
            return None, None
        data = out_path.read_bytes()
        pdf = pdf_path.read_bytes() if pdf_path.is_file() else None
    if engine.get("verify") == "house":
        problem = _house_format_problem(data)
        if problem:
            logger.warning("skill %s: %s", skill.id, problem)
            return None, None
    if pdf is None:
        logger.info("skill %s: no .pdf produced (LibreOffice missing?)", skill.id)
    return data, pdf


# The Stemline deliverable must be the branded house alert — never flat prose, never
# an empty frame. Only ONE of the three Stemline builders enforces that itself
# (build_newsflash.py's _verify_output); the Earnings fork DELETED that check, and
# build_boxed_alert.py will happily exit 0 having rendered a banner, two bars and no
# content at all — which is exactly what a spec of the wrong shape produces there. So
# the runtime re-checks the bytes it is about to store and hand to a client.
#
# Applied per-engine (``verify: house``), not globally: the MASH engine patches a
# pre-branded .docx template whose shape is the template's business, and holding it to
# the Stemline container rules would reject perfectly good alerts.
_MIN_RENDERED_CHARS = 300     # banner + Index + Program + Detailed News bar alone is well under this
_WT_RE = re.compile(rb"<w:t[^>]*>([^<]*)</w:t>")


def _house_format_problem(data: bytes | None) -> str | None:
    """``None`` if the .docx is a real branded alert with content, else why it is not."""
    if not data or data[:2] != b"PK":
        return "builder produced no .docx"
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            names = zf.namelist()
            if "word/document.xml" not in names:
                return "not a valid .docx (no word/document.xml)"
            body = zf.read("word/document.xml")
    except (zipfile.BadZipFile, KeyError, OSError) as exc:
        return f"unreadable .docx ({exc})"
    if not any(n.startswith("word/media/") for n in names):
        return "house-format check FAILED: the branded banner image is missing"
    if b"<w:tbl>" not in body:
        return "house-format check FAILED: flat prose, not the bordered house container"
    rendered = sum(len(m) for m in _WT_RE.findall(body))
    if rendered < _MIN_RENDERED_CHARS:
        return (
            f"house-format check FAILED: the alert is an empty frame ({rendered} chars of text) — "
            "the spec almost certainly did not match this skill's engine"
        )
    return None
