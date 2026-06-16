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
import json
import logging
import os
import re
import subprocess
import sys
import tempfile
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

    @property
    def build_script(self) -> Path:
        return self.dir / "scripts" / "build_alert.py"

    @property
    def template_docx(self) -> Path:
        t = self.dir / "templates"
        cands = sorted(t.glob("*.docx")) if t.is_dir() else []
        return cands[0] if cands else (t / "ci-alert-template.docx")

    @property
    def companies_dir(self) -> Path:
        return self.dir / "references" / "companies"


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
    return Skill(
        id=name,
        label=_display_label(name),
        description=description,
        instructions=body.strip(),
        dir=skill_dir,
        triggers=_trigger_vocab(meta, description),
        indications=_skill_indications(meta, f"{name} {description}"),
    )


def load_skills(force: bool = False) -> dict[str, Skill]:
    """Scan the skills directory once; return ``{skill_id: Skill}``."""
    if _SKILLS and not force:
        return _SKILLS
    _SKILLS.clear()
    if not _SKILLS_DIR.is_dir():
        logger.warning("skills_runtime: dir %s missing", _SKILLS_DIR)
        return _SKILLS
    for child in sorted(_SKILLS_DIR.iterdir()):
        if not child.is_dir() or child.name.startswith((".", "_")):
            continue
        sk = _parse_skill(child)
        if sk is not None:
            _SKILLS[sk.id] = sk
    logger.info("skills_runtime: loaded %d skill(s) from %s", len(_SKILLS), _SKILLS_DIR)
    return _SKILLS


def get_skill(skill_id: str) -> Skill | None:
    return load_skills().get(skill_id)


def list_skills() -> list[Skill]:
    return list(load_skills().values())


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

    Scores each loaded skill as ``3 (if it owns the article's event_type) + 1
    per distinctive keyword hit`` using the curated table in
    :mod:`app.skill_routing`; a skill without a table entry falls back to its
    fuzzier description-mined triggers. Indication-scoped, and returns ``None``
    below the confidence floor so a weak guess never mis-frames an auto-alert.
    """
    from app.skill_routing import ROUTING

    low = (text or "").lower()
    et = (event_type or "").lower()
    arts_ind = {i.upper() for i in (indications or [])}
    # best = (score, event_type_matched, skill) — ties prefer the event owner.
    best: tuple[int, bool, Skill] | None = None
    for sk in load_skills().values():
        if sk.indications and arts_ind and not (set(sk.indications) & arts_ind):
            continue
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
def _index_aliases(skill: Skill) -> list[tuple[str, str, list[str]]]:
    """Parse ``_index.md`` → list of (company_name, filename, [aliases])."""
    # A generic / live-graph skill (P5-A) has no frozen corpus → no companies_dir.
    if getattr(skill, "companies_dir", None) is None:
        return []
    idx = skill.companies_dir / "_index.md"
    if not idx.is_file():
        return []
    out: list[tuple[str, str, list[str]]] = []
    for name, fname, aliases in _INDEX_ROW_RE.findall(idx.read_text(encoding="utf-8")):
        alias_list = [a.strip().lower() for a in aliases.split(",") if a.strip()]
        out.append((name.strip(), fname.strip(), alias_list))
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
    """Call the alert LLM to produce the build_alert JSON spec.

    Routes through the shared ``llm._chat`` path so it honours the configured
    alert profile for every provider (OpenAI / Ollama / Anthropic / Gemini /
    DeepSeek) and never sends a ``temperature`` the model rejects: GPT-5 /
    o-series reasoning models only accept the default temperature and
    previously 400'd the skill here ("'temperature' does not support 0.2 with
    this model").
    """
    from app.llm import _chat_json

    prof = resolve_profile("alert")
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


@dataclass
class SkillResult:
    ok: bool
    skill_id: str
    headline: str = ""
    text: str = ""
    spec: dict | None = None
    docx_bytes: bytes | None = None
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
        background, rule_header, company_name, preliminary = _build_background(
            skill, title, body, companies, extra_background, db, indication
        )
        prelim_note = ("\n\nLIMITED-CONTEXT MODE: verified background is thin — be conservative and "
                       "flag missing facts with [[NEEDS SOURCE: …]].") if preliminary else ""
        system_prompt = (
            f"{skill.instructions}\n\n"
            f"=== {rule_header} ===\n"
            + background + prelim_note
            + "\n\n=== OUTPUT CONTRACT ===\n" + _SPEC_SCHEMA
        )
        user_text = f"TRIGGERING NEWS:\nTitle: {title}\n\n{body[:12000]}"

        raw_spec = _llm_spec(system_prompt, user_text)
        spec = normalize_spec(raw_spec)
        if spec is None:
            return SkillResult(False, skill.id, error="LLM did not return a valid spec")

        docx_bytes = _render_docx(skill, spec)
        return SkillResult(
            ok=docx_bytes is not None,
            skill_id=skill.id,
            headline=str(spec.get("headline") or title),
            text=spec_to_text(spec),
            spec=spec,
            docx_bytes=docx_bytes,
            company=company_name,
            error=None if docx_bytes is not None else "docx render failed",
            preliminary=preliminary,
        )
    except Exception as exc:  # noqa: BLE001
        logger.exception("run_skill failed for %s", skill.id)
        return SkillResult(False, skill.id, error=str(exc))


def _render_docx(skill: Skill, spec: dict) -> bytes | None:
    """Run the skill's own build_alert.py with the spec → branded .docx bytes."""
    script = skill.build_script
    template = skill.template_docx
    if not script.is_file():
        logger.warning("skill %s has no build_alert.py", skill.id)
        return None
    with tempfile.TemporaryDirectory() as tmp:
        spec_path = Path(tmp) / "spec.json"
        out_path = Path(tmp) / "alert.docx"
        spec_path.write_text(json.dumps(spec), encoding="utf-8")
        try:
            proc = subprocess.run(
                [sys.executable, str(script), str(spec_path), str(out_path), str(template)],
                capture_output=True, text=True, timeout=60,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("build_alert.py failed to launch: %s", exc)
            return None
        if proc.returncode != 0 or not out_path.is_file():
            logger.warning("build_alert.py error (%s): %s", proc.returncode, proc.stderr[:500])
            return None
        return out_path.read_bytes()
