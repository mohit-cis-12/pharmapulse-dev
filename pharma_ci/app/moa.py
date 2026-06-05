"""Mechanism-of-action classifier for the competitive landscape model.

A landscape "by mechanism" view is only credible if the MoA mapping is right, so
this is a CURATED map of the real MASH / AUD / ALD competitive set — keyed on the
asset's generic name, brand name AND development code — rather than an LLM guess.
Anything unmatched falls to "Other / undisclosed" instead of being mislabelled.

Match is substring-based on a normalized (lowercased, punctuation-stripped) asset
string, longest-key-first so "tirzepatide" wins over a bare "..tide" pattern.
"""
from __future__ import annotations

import re

# Canonical MoA class labels (used for the Phase × Mechanism matrix grouping).
MOA_INCRETIN = "Incretin agonist (GLP-1 / GIP / glucagon)"
MOA_THR = "THR-β agonist"
MOA_FGF21 = "FGF21 analog"
MOA_PPAR = "PPAR agonist"
MOA_FXR = "FXR agonist"
MOA_LIPOGENESIS = "De-novo lipogenesis (FASN / DGAT2 / SCD1 / ACC)"
MOA_GENETIC = "Genetic medicine (siRNA / ASO)"
MOA_FIBROSIS = "Anti-fibrotic / inflammation"
MOA_METABOLIC = "Metabolic / mitochondrial"
MOA_ALCOHOL = "Alcohol-use / CNS"
MOA_EPIGENETIC = "Epigenetic / cell-stress modulator"
MOA_OTHER = "Other / undisclosed"

# asset keyword (normalized substring)  ->  MoA class.
# Order doesn't matter here; lookup sorts keys by length, longest first.
_ASSET_MOA: dict[str, str] = {
    # ── Incretins (GLP-1 / GIP / glucagon mono-, dual-, tri-agonists) ──
    "semaglutide": MOA_INCRETIN, "wegovy": MOA_INCRETIN, "ozempic": MOA_INCRETIN,
    "rybelsus": MOA_INCRETIN, "nn9931": MOA_INCRETIN,
    "tirzepatide": MOA_INCRETIN, "mounjaro": MOA_INCRETIN, "zepbound": MOA_INCRETIN,
    "retatrutide": MOA_INCRETIN, "ly3437943": MOA_INCRETIN,
    "survodutide": MOA_INCRETIN, "bi 456906": MOA_INCRETIN, "bi456906": MOA_INCRETIN,
    "pemvidutide": MOA_INCRETIN, "alt-801": MOA_INCRETIN,
    "efinopegdutide": MOA_INCRETIN, "mk-6024": MOA_INCRETIN,
    "dd01": MOA_INCRETIN, "cotadutide": MOA_INCRETIN, "mazdutide": MOA_INCRETIN,
    "ecnoglutide": MOA_INCRETIN, "liraglutide": MOA_INCRETIN, "glp-1": MOA_INCRETIN,
    "dr10624": MOA_INCRETIN,
    # ── THR-β agonists ──
    "resmetirom": MOA_THR, "mgl-3196": MOA_THR, "rezdiffra": MOA_THR,
    "vk2809": MOA_THR, "vk-2809": MOA_THR, "tg68": MOA_THR,
    # ── FGF21 analogs ──
    "efruxifermin": MOA_FGF21, "efx": MOA_FGF21, "akr-001": MOA_FGF21,
    "pegozafermin": MOA_FGF21, "bio89-100": MOA_FGF21, "pegbelfermin": MOA_FGF21,
    "bms-986036": MOA_FGF21, "tgm-312": MOA_FGF21, "tqa2225": MOA_FGF21,
    # ── PPAR agonists (pan / dual) ──
    "lanifibranor": MOA_PPAR, "iva337": MOA_PPAR, "iva-337": MOA_PPAR,
    "saroglitazar": MOA_PPAR, "chiglitazar": MOA_PPAR, "pioglitazone": MOA_PPAR,
    "elafibranor": MOA_PPAR,
    # ── FXR agonists ──
    "obeticholic": MOA_FXR, "ocaliva": MOA_FXR, "cilofexor": MOA_FXR,
    "tropifexor": MOA_FXR, "vonafexor": MOA_FXR, "edp-305": MOA_FXR,
    "tern-101": MOA_FXR,
    # ── De-novo lipogenesis (FASN / DGAT2 / SCD1 / ACC) ──
    "denifanstat": MOA_LIPOGENESIS, "tvb-2640": MOA_LIPOGENESIS,
    "aramchol": MOA_LIPOGENESIS, "ion224": MOA_LIPOGENESIS, "ervogastat": MOA_LIPOGENESIS,
    "pf-06865571": MOA_LIPOGENESIS, "firsocostat": MOA_LIPOGENESIS,
    "clesacostat": MOA_LIPOGENESIS, "icosabutate": MOA_LIPOGENESIS,
    # ── Genetic medicines (siRNA / ASO) ──
    "fb-7033": MOA_GENETIC, "aro-inhbe": MOA_GENETIC, "aro-": MOA_GENETIC,
    "arrowhead": MOA_GENETIC, "aln-": MOA_GENETIC, "sirna": MOA_GENETIC,
    "antisense": MOA_GENETIC, "vsa006": MOA_GENETIC,
    # ── Metabolic / mitochondrial ──
    "hu6": MOA_METABOLIC, "hu-6": MOA_METABOLIC, "metavia": MOA_METABOLIC,
    "vitamin e": MOA_METABOLIC, "tocotrienol": MOA_METABOLIC,
    # ── Epigenetic / cell-stress (ALD / alcoholic hepatitis) ──
    "larsucosterol": MOA_EPIGENETIC, "dur-928": MOA_EPIGENETIC, "dur928": MOA_EPIGENETIC,
    "selonsertib": MOA_FIBROSIS, "belapectin": MOA_FIBROSIS, "gr-md-02": MOA_FIBROSIS,
    # ── Alcohol-use / CNS (AUD) ──
    "naltrexone": MOA_ALCOHOL, "acamprosate": MOA_ALCOHOL, "nalmefene": MOA_ALCOHOL,
    "baclofen": MOA_ALCOHOL, "gabapentin": MOA_ALCOHOL, "topiramate": MOA_ALCOHOL,
    "disulfiram": MOA_ALCOHOL, "psilocybin": MOA_ALCOHOL, "get 73": MOA_ALCOHOL,
}


def _norm(text: str) -> str:
    """Lowercase + collapse punctuation/space for tolerant substring matching."""
    return re.sub(r"[\s_]+", " ", re.sub(r"[^a-z0-9 /-]", "", (text or "").lower())).strip()


# Code name / brand  ->  canonical generic display name. Collapses the same asset
# appearing under several identifiers (resmetirom == MGL-3196 == Rezdiffra) so the
# landscape doesn't list one drug as several competitors.
_ASSET_CANON: dict[str, str] = {
    "mgl-3196": "Resmetirom", "mgl3196": "Resmetirom", "rezdiffra": "Resmetirom",
    "bio89-100": "Pegozafermin", "bio89100": "Pegozafermin",
    "akr-001": "Efruxifermin", "akr001": "Efruxifermin", "efx": "Efruxifermin",
    "iva337": "Lanifibranor", "iva-337": "Lanifibranor",
    "tvb-2640": "Denifanstat", "tvb2640": "Denifanstat",
    "bms-986036": "Pegbelfermin",
    "ly3437943": "Retatrutide", "ly-3437943": "Retatrutide",
    "bi456906": "Survodutide", "bi 456906": "Survodutide", "bi-456906": "Survodutide",
    "mk-6024": "Efinopegdutide", "mk6024": "Efinopegdutide",
    "alt-801": "Pemvidutide", "alt801": "Pemvidutide",
    "ibi362": "Mazdutide", "ibi-362": "Mazdutide",
    "wegovy": "Semaglutide", "ozempic": "Semaglutide", "rybelsus": "Semaglutide",
    "nn9931": "Semaglutide",
    "mounjaro": "Tirzepatide", "zepbound": "Tirzepatide",
    "ocaliva": "Obeticholic acid",
}
_CANON_KEYS = sorted(_ASSET_CANON.keys(), key=len, reverse=True)


def canonical_asset(raw: str | None) -> str:
    """Map an asset identifier to its canonical generic name, else clean passthrough."""
    hay = _norm(raw or "")
    if not hay:
        return (raw or "").strip()
    for key in _CANON_KEYS:
        if key in hay:
            return _ASSET_CANON[key]
    return (raw or "").strip()


# Pre-sort keys longest-first so specific names beat generic fragments.
_KEYS_BY_LEN = sorted(_ASSET_MOA.keys(), key=len, reverse=True)


def classify_moa(asset: str | None, *, extra: str | None = None) -> str:
    """Return the MoA class for an asset name (optionally aided by ``extra`` text).

    ``extra`` lets the caller pass the trial title / molecules so a code name in
    the title still classifies even when the asset field is a brand name.
    """
    hay = _norm(asset or "")
    if extra:
        hay = f"{hay} {_norm(extra)}"
    if not hay:
        return MOA_OTHER
    for key in _KEYS_BY_LEN:
        if key in hay:
            return _ASSET_MOA[key]
    return MOA_OTHER


# Stable ordering for the matrix columns / legend.
MOA_ORDER = [
    MOA_INCRETIN, MOA_THR, MOA_FGF21, MOA_PPAR, MOA_FXR,
    MOA_LIPOGENESIS, MOA_GENETIC, MOA_FIBROSIS, MOA_METABOLIC,
    MOA_EPIGENETIC, MOA_ALCOHOL, MOA_OTHER,
]
