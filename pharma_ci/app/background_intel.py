"""Auto-match article text against the 37 pharma company background-intel profiles.

Mirrors the logic in src/services/docsLibrary.ts so the News section's
Trigger Alert button enriches the LLM prompt the same way the Summarize
section does when the user pastes text manually.

The DOCS directory is mounted read-only into the container:
  ../DOCS/files:/app/docs:ro   (see docker-compose.yml)

Environment override: set DOCS_DIR to a different path for local dev.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

# ------------------------------------------------------------------
# Configuration
# ------------------------------------------------------------------

_DEFAULT_DOCS_DIR = "/app/docs"
DOCS_DIR = Path(os.environ.get("DOCS_DIR", _DEFAULT_DOCS_DIR))

_PHARMA_SUFFIXES = (
    "Pharmaceuticals", "Therapeutics", "Biosciences", "Bioscience",
    "Biologics", "Pharma", "Laboratories", "Research", "Sciences", "Health",
)

# Same regex as parseDrugNames() in docsLibrary.ts
_DRUG_BOLD_RE = re.compile(r"\*\*([^*]{1,60})\*\*\s*[—\-]")
_PAREN_RE = re.compile(r"^(.+?)\s*\((.+?)\)$")


# ------------------------------------------------------------------
# Data model
# ------------------------------------------------------------------

@dataclass
class CompanyDoc:
    company_name: str
    short_name: str
    drug_names: list[str]
    full_content: str


# ------------------------------------------------------------------
# Parsing helpers
# ------------------------------------------------------------------

def _build_names(stem: str) -> tuple[str, str]:
    """Derive company_name and short_name from a filename stem."""
    company_name = stem.replace("_", " ")
    short_name = company_name
    for suffix in _PHARMA_SUFFIXES:
        if short_name.endswith(suffix):
            short_name = short_name[: -len(suffix)].strip()
            break
    return company_name, short_name


def _parse_drug_names(content: str) -> list[str]:
    names: list[str] = []
    for m in _DRUG_BOLD_RE.finditer(content):
        raw = m.group(1).strip()
        paren = _PAREN_RE.match(raw)
        if paren:
            names.append(paren.group(1).strip())
            names.append(paren.group(2).strip())
        else:
            names.append(raw)
    # Deduplicate while preserving order
    seen: set[str] = set()
    deduped: list[str] = []
    for n in names:
        if n not in seen:
            seen.add(n)
            deduped.append(n)
    return deduped


# ------------------------------------------------------------------
# Library — loaded once at import time
# ------------------------------------------------------------------

def _load_docs(docs_dir: Path) -> list[CompanyDoc]:
    docs: list[CompanyDoc] = []
    if not docs_dir.is_dir():
        return docs
    for path in sorted(docs_dir.glob("*.md")):
        if path.stem.lower().startswith("readme"):
            continue
        content = path.read_text(encoding="utf-8", errors="replace")
        company_name, short_name = _build_names(path.stem)
        drug_names = _parse_drug_names(content)
        docs.append(CompanyDoc(
            company_name=company_name,
            short_name=short_name,
            drug_names=drug_names,
            full_content=content,
        ))
    return docs


_company_docs: list[CompanyDoc] = _load_docs(DOCS_DIR)


# ------------------------------------------------------------------
# Public API
# ------------------------------------------------------------------

def find_matching_company(text: str) -> tuple[str, str] | None:
    """Return ``(company_name, full_content)`` for the first matching profile.

    Matching order (mirrors docsLibrary.ts findMatchingDoc):
      1. Company name (full, case-insensitive)
      2. Drug / product names (length > 2, case-insensitive)
      3. Short name (length ≥ 5, differs from full name, case-insensitive)

    Returns ``None`` when no profile matches.
    """
    lower = text.lower()
    for doc in _company_docs:
        if doc.company_name.lower() in lower:
            return doc.company_name, doc.full_content
        if any(
            len(d) > 2 and d.lower() in lower
            for d in doc.drug_names
        ):
            return doc.company_name, doc.full_content
        if (
            len(doc.short_name) >= 5
            and doc.short_name.lower() != doc.company_name.lower()
            and doc.short_name.lower() in lower
        ):
            return doc.company_name, doc.full_content
    return None
