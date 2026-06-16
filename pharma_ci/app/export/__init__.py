"""Export engine (P092-S001) — normalized content model + pluggable renderers.

ONE format-agnostic document shape (``content.Document``) feeds every renderer
(``xlsx.render_xlsx``, ``pptx.render_pptx``). Features build Documents and never
touch a format library directly — that is the whole abstraction. Renderers are
NOT re-exported here so importing the content model never drags in openpyxl /
python-pptx.
"""
from app.export.content import Document, Section, heading, prose, table

__all__ = ["Document", "Section", "heading", "prose", "table"]
