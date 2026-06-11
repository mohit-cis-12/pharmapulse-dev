"""Normalized export content model (P092-S001).

The renderer contract: a ``Document`` is a title, a "data as of" stamp and an
ordered list of ``Section``s (heading / prose / table). Every exportable
surface emits this shape; every format renderer consumes it — so adding a
format never touches a feature, and adding a feature never touches a format.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class Section:
    """One ordered content block; ``kind`` decides which fields are meaningful.

    * ``heading`` — ``text``. Also titles whatever follows it (the next table's
      worksheet in xlsx, the next table/prose slide in pptx).
    * ``prose``   — ``text``. Free paragraphs; renderers may split on newlines.
    * ``table``   — ``columns`` + ``rows``. Cells are plain scalars (or None);
      renderers must tolerate an empty ``rows`` list.
    """

    kind: str  # 'heading' | 'prose' | 'table'
    text: str | None = None
    columns: list[str] | None = None
    rows: list[list[Any]] | None = None


@dataclass
class Document:
    """A renderable deliverable: title + freshness stamp + ordered sections."""

    title: str
    as_of: str  # ISO-8601 — when the underlying data was current ("data as of")
    sections: list[Section] = field(default_factory=list)


# ── Tiny builders so call sites read like the document they produce ──────────
def heading(text: str) -> Section:
    return Section(kind="heading", text=text)


def prose(text: str) -> Section:
    return Section(kind="prose", text=text)


def table(columns: list[str], rows: list[list[Any]]) -> Section:
    return Section(kind="table", columns=list(columns), rows=[list(r) for r in rows])
