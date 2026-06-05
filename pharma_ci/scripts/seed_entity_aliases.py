"""Seed the ``entity_aliases`` table — company + drug-brand normalization.

Maps common aliases / tickers / brand names onto a canonical entity name so
"Lilly" == "Eli Lilly and Company" == "LLY", and brand names collapse onto
their INN molecule ("Wegovy" -> "semaglutide").

Idempotent: ``INSERT ... ON CONFLICT (alias, entity_type) DO NOTHING``.

Run with:  python scripts/seed_entity_aliases.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy.dialects.postgresql import insert as pg_insert  # noqa: E402

from app.database import SessionLocal  # noqa: E402
from app.models.user import EntityAlias  # noqa: E402

# canonical company name -> alias variants (tickers, short forms, legal names).
COMPANY_ALIASES: dict[str, list[str]] = {
    "Eli Lilly and Company": ["Lilly", "Eli Lilly", "Eli Lilly & Co", "LLY"],
    "Novo Nordisk": ["Novo", "Novo Nordisk A/S", "NVO"],
    "Bristol-Myers Squibb": [
        "BMS", "Bristol Myers", "Bristol-Myers", "Bristol Myers Squibb", "BMY",
    ],
    "AstraZeneca": ["AZ", "AZN", "Astra Zeneca"],
    "Sanofi": ["Sanofi-Aventis", "SNY"],
    "Pfizer": ["PFE"],
    "Merck & Co": ["Merck", "MSD", "MRK"],
    "GSK": ["GlaxoSmithKline", "Glaxo Smith Kline", "Glaxo"],
    "Roche": ["Hoffmann-La Roche", "Roche Holding"],
    "Boehringer Ingelheim": ["Boehringer"],
    "Gilead Sciences": ["Gilead", "GILD"],
    "Madrigal Pharmaceuticals": ["Madrigal", "MDGL"],
    "Novartis": ["NVS"],
    "Amgen": ["AMGN"],
    "Johnson & Johnson": ["J&J", "JNJ", "Janssen"],
    "Galmed Pharmaceuticals": ["Galmed"],
    "Akero Therapeutics": ["Akero", "AKRO"],
    "89bio": ["89Bio", "ETNB"],
    "Viking Therapeutics": ["Viking", "VKTX"],
    "Intercept Pharmaceuticals": ["Intercept"],
    # MASH / metabolic
    "Inventiva": ["Inventiva Pharma", "IVA"],
    "Sagimet Biosciences": ["Sagimet", "SGMT"],
    "Altimmune": ["ALT"],
    "Terns Pharmaceuticals": ["Terns", "TERN"],
    "Structure Therapeutics": ["Structure", "GPCR"],
    "Corcept Therapeutics": ["Corcept", "CORT"],
    "Eccogene": [],
    "Zealand Pharma": ["Zealand", "ZEAL"],
    "Hepion Pharmaceuticals": ["Hepion", "HEPA"],
    "GENFIT": ["Genfit", "GNFT"],
    "NGM Biopharmaceuticals": ["NGM Bio", "NGM Biopharma", "NGM"],
    "Arrowhead Pharmaceuticals": ["Arrowhead", "ARWR"],
    "Ionis Pharmaceuticals": ["Ionis", "IONS"],
    "Regeneron": ["Regeneron Pharmaceuticals", "REGN"],
    "CymaBay Therapeutics": ["CymaBay"],
    "Hanmi Pharmaceutical": ["Hanmi"],
    "Sun Pharmaceutical": ["Sun Pharma", "Sun Pharmaceutical Industries"],
    "Boston Pharmaceuticals": ["Boston Pharma"],
    # ALD / AUD
    "Durect Corporation": ["Durect", "DRRX"],
    "GRI Bio": ["GRI Bio Inc"],
    "Indivior": ["INDV"],
    "Alkermes": ["ALKS"],
    "H. Lundbeck": ["Lundbeck"],
    "Otsuka Pharmaceutical": ["Otsuka"],
    "Adial Pharmaceuticals": ["Adial", "ADIL"],
}

# canonical INN molecule -> brand-name aliases (registered as 'product').
DRUG_ALIASES: dict[str, list[str]] = {
    "semaglutide": ["Wegovy", "Ozempic", "Rybelsus"],
    "tirzepatide": ["Mounjaro", "Zepbound"],
    "resmetirom": ["Rezdiffra"],
    "obeticholic acid": ["Ocaliva", "OCA"],
    "dulaglutide": ["Trulicity"],
    "liraglutide": ["Saxenda", "Victoza"],
    "survodutide": ["BI 456906"],
    "pegozafermin": ["BIO89-100"],
    "retatrutide": ["LY3437943"],
    # MASH assets
    "lanifibranor": ["IVA337"],
    "denifanstat": ["TVB-2640", "ASC40"],
    "efruxifermin": ["EFX", "AKR-001", "AKR001"],
    "pemvidutide": ["ALT-801", "ALT801"],
    "aldafermin": ["NGM282", "NGM-282"],
    "efinopegdutide": ["MK-6024", "JNJ-64565111"],
    "miricorilant": ["CORT118335"],
    # Obesity / T2D
    "orforglipron": ["LY3502970"],
    "cagrilintide": ["AM833", "CagriSema"],
    # ALD
    "larsucosterol": ["DUR-928", "DUR928"],
    # AUD
    "naltrexone": ["Vivitrol", "Revia"],
    "nalmefene": ["Selincro"],
    "acamprosate": ["Campral"],
    "disulfiram": ["Antabuse"],
    "buprenorphine": ["Sublocade", "Subutex"],
    "ondansetron": ["AD04", "Zofran"],
}


def seed() -> None:
    """Insert every alias, skipping any (alias, entity_type) that exists."""
    rows: list[dict] = []
    for canonical, aliases in COMPANY_ALIASES.items():
        for alias in aliases:
            rows.append(
                {"canonical_name": canonical, "alias": alias, "entity_type": "company"}
            )
    for inn, brands in DRUG_ALIASES.items():
        for brand in brands:
            rows.append(
                {"canonical_name": inn, "alias": brand, "entity_type": "product"}
            )

    with SessionLocal() as db:
        stmt = pg_insert(EntityAlias).values(rows)
        stmt = stmt.on_conflict_do_nothing(
            index_elements=["alias", "entity_type"]
        )
        result = db.execute(stmt)
        db.commit()
        inserted = result.rowcount if result.rowcount is not None else 0
    print(
        f"seed_entity_aliases: {len(rows)} aliases prepared, "
        f"{inserted} inserted (rest skipped)."
    )


if __name__ == "__main__":
    seed()
