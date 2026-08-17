# `_incoming` — packs under review, NOT live config

A pack in here has been compiled from a client workbook but has **not** been applied. It is staged
so the diff against the live feed can be reviewed by a person before anything is written.

`packs/<FEED>/` at the top level is different: that is an EXPORT of what the feed currently is, and
it doubles as the rollback target. Never overwrite it with an incoming pack — that would destroy
the very thing you would roll back to.

The flow:

```bash
# 1. what would change?
python scripts/apply_indication_pack.py packs/_incoming/<batch>/AML --diff

# 2. rollback point (refresh the export FIRST, so it reflects reality right now)
python scripts/export_indication_pack.py AML --out packs/AML

# 3. apply, then re-verify
python scripts/apply_indication_pack.py packs/_incoming/<batch>/AML --apply
python scripts/verify_indication.py AML
```

## remix-2026-08-17

AML / ACC / MYB compiled from `AML_ACC_MYB_Production_Rules_Applied.xlsx`
(sha256 `8169c281…`), sheet `01_Client_Original` — the client's IMMUTABLE input, not the generated
compatibility rows.

461 executable client rows in; 459 rules out. Priority integrity is exact against the workbook's
own declared counts — **High 123, Low 98** — with Medium 238 rather than 240 because three ACC rows
(49/51/53) are byte-identical: same trial `NCT06145308`, same company, same band, so they correctly
collapse into one rule. **Zero priority mutation.**

Row 2 of each client sheet is reference-only (an indication with no priority) and is excluded by
the declared `require_priority`, so it can never become a condition on every rule.
